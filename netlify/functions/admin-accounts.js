const L = require('./_lib');

// Admin Control endpoint — password-gated.
// Without the password only the UID pool is returned (the login UID picker
// needs it). Accounts, totals and the live transaction feed require auth.
const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD || 'FRD001';

exports.handler = async (event) => {
  if (event.httpMethod === 'OPTIONS') return L.json(204, {});
  let body = {};
  try { body = JSON.parse(event.body || '{}'); } catch (e) { /* GET / empty body */ }
  L.setPbUrl && L.setPbUrl(body.pb_url);
  const authed = body.password === ADMIN_PASSWORD;
  try {
    const data = await L.adminAccounts();
    // Report the store that ACTUALLY resolved (health-checked), not just env hints
    const resolved = (await L.getStore())?.mode || 'memory-fallback';
    const modeLabel = resolved === 'pocketbase' ? 'pocketbase' : resolved === 'memory-fallback' || !resolved ? 'memory-fallback' : 'firestore';
    if (!authed) {
      return L.json(200, {
        ok: true, authed: false,
        pool: data.pool, pool_stats: data.pool_stats,
        sync_backend: modeLabel,
      });
    }
    return L.json(200, {
      ok: true, authed: true,
      sync_backend: modeLabel, firebase_project: (process.env.FIREBASE_PROJECT_ID || '').trim() || null,
      store_debug: L.storeDebug(), ...data,
    });
  } catch (e) {
    return L.json(500, { ok: false, error: e.message });
  }
};
