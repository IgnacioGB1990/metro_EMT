// Shared by /api/ping and /api/arrivals (Vercel serverless functions, Node 18+).
// Same job as proxy.py at home: the EMT MobilityLabs credentials stay here, as environment variables
// set in Vercel (Settings → Environment Variables), never in the page:
//   EMT_CLIENT_ID + EMT_PASS_KEY   (or EMT_EMAIL + EMT_PASSWORD)
const API = 'https://openapi.emtmadrid.es';
const env = process.env;
const AUTH = env.EMT_CLIENT_ID && env.EMT_PASS_KEY ? 'clientid' : env.EMT_EMAIL && env.EMT_PASSWORD ? 'email' : null;

let tok = { value: null, until: 0 };              // kept while the function instance stays warm
const cache = new Map();                          // stop -> [time, answer]; 15 s
const CACHE_MS = 15000;

async function http(method, url, headers, body, ms = 20000) {
  const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), ms);
  try {
    const r = await fetch(url, { method, signal: ctl.signal,
      headers: { ...headers, 'Content-Type': 'application/json', Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined });
    let d = {}; try { d = await r.json(); } catch { /* empty */ }
    return [r.status, d];
  } finally { clearTimeout(t); }
}

async function token(force = false) {
  if (!force && tok.value && Date.now() < tok.until) return tok.value;
  if (!AUTH) throw new Error('Faltan las credenciales de la EMT en Vercel');
  const h = AUTH === 'clientid' ? { 'X-ClientId': env.EMT_CLIENT_ID, passKey: env.EMT_PASS_KEY }
                                : { email: env.EMT_EMAIL, password: env.EMT_PASSWORD };
  let last;
  for (let i = 0; i < 2; i++) {
    try { last = await http('GET', `${API}/v1/mobilitylabs/user/login/`, h, null, 25000); break; }
    catch (e) { last = [0, { description: String(e) }]; }
  }
  const [status, d] = last, data = (d.data || [{}])[0] || {};
  if (!data.accessToken) throw new Error(`Login rechazado (HTTP ${status}, code ${d.code}: ${d.description || ''})`);
  const life = +data.tokenSecExpiration || 3600;
  tok = { value: data.accessToken, until: Date.now() + Math.max(60, life - 120) * 1000 };
  return tok.value;
}

async function arrivesRaw(stop) {
  const today = new Date().toISOString().slice(0, 10).replace(/-/g, '');
  const body = { cultureInfo: 'ES', Text_StopRequired_YN: 'Y', Text_EstimationsRequired_YN: 'Y',
                 Text_IncidencesRequired_YN: 'N', DateTime_Referenced_Incidencies_YYYYMMDD: today };
  let last = [0, {}];
  for (let attempt = 0; attempt < 2; attempt++) {
    const t = await token(attempt === 1);
    let expired = false;
    for (const url of [`${API}/v3/transport/busemtmad/stops/${stop}/arrives/all/`, `${API}/v2/transport/busemtmad/stops/${stop}/arrives/`]) {
      last = await http('POST', url, { accessToken: t }, body);
      const [status, d] = last;
      if (status === 401 || ['80', '81', '83'].includes(String(d.code))) { expired = true; break; }
      if (status === 200 && d.data) return d;
    }
    if (!expired) break;
  }
  const [status, d] = last;
  throw new Error(`La API respondió HTTP ${status}, code ${d.code}: ${d.description || ''}`);
}

function findArriveList(d) {                      // data[0].Arrive in v2/v3; look anywhere to be safe
  if (Array.isArray(d)) { for (const v of d) { const r = findArriveList(v); if (r.length) return r; } return []; }
  if (d && typeof d === 'object') {
    for (const [k, v] of Object.entries(d)) if (k.toLowerCase() === 'arrive' && Array.isArray(v)) return v;
    for (const v of Object.values(d)) { const r = findArriveList(v); if (r.length) return r; }
  }
  return [];
}
const SMALL = new Set(['de', 'del', 'la', 'las', 'los', 'el', 'y', 'a', 'en']);
const nice = s => s.trim().toLowerCase().split(/\s+/).map((w, k) => k && SMALL.has(w) ? w : w.charAt(0).toUpperCase() + w.slice(1)).join(' ');

function simplify(d, stop, at) {
  const out = findArriveList(d).map(a => {
    const g = (a.geometry || {}).coordinates || [null, null], s = a.estimateArrive;
    return { line: String(a.line ?? '').trim(), dest: nice(String(a.destination ?? '')),
             secs: Number.isFinite(+s) && s !== null && s !== '' ? Math.round(+s) : null,
             dist: a.DistanceBus ?? null, bus: a.bus ?? null, lon: g[0], lat: g[1] };
  });
  out.sort((a, b) => (a.secs === null) - (b.secs === null) || (a.secs || 0) - (b.secs || 0));
  return { ok: true, stop, at: at / 1000, arrivals: out };
}

async function arrivals(stop, raw) {
  const now = Date.now();
  let hit = cache.get(stop);
  if (!hit || now - hit[0] > CACHE_MS) { hit = [now, await arrivesRaw(stop)]; cache.set(stop, hit); }
  return raw ? hit[1] : simplify(hit[1], stop, hit[0]);
}

function send(res, code, obj, cacheS = 0) {
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', cacheS ? `public, s-maxage=${cacheS}, stale-while-revalidate=${cacheS}` : 'no-store');
  res.status(code).send(JSON.stringify(obj));
}

module.exports = { AUTH, arrivals, send };
