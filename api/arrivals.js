// GET /api/arrivals?stop=72  -> next buses at EMT stop 72 (line, destination, seconds, metres, bus, lon/lat)
const { arrivals, send } = require('./_emt');
module.exports = async (req, res) => {
  const stop = String((req.query || {}).stop || '');
  if (!/^\d{1,6}$/.test(stop)) return send(res, 400, { ok: false, error: 'stop debe ser el número de parada EMT' });
  try {
    send(res, 200, await arrivals(stop, 'raw' in (req.query || {})), 15);   // the CDN shares each stop for 15 s
  } catch (e) {
    send(res, /abort/i.test(String(e)) ? 504 : 502, { ok: false, error: String(e.message || e) });
  }
};
