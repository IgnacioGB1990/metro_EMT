const { AUTH, send } = require('./_emt');
module.exports = (req, res) => send(res, 200, { ok: true, auth: AUTH });
