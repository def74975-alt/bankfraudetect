// FraudGuard AI — PocketBase schema bootstrap.
// Creates the 3 collections (accounts, transactions, uid_pool) with all fields
// the Netlify functions write, and sets public API rules (demo — no auth).
//
// Usage:
//   POCKETBASE_URL=https://xxx.pockethost.io \
//   PB_ADMIN_EMAIL=admin@x.com PB_ADMIN_PASS=secret \
//   node scripts/pocketbase-setup.mjs
//
// PocketBase itself: download pocketbase.exe (or `pocketbase serve` on Colab),
// create a superuser in the admin UI (_/), then run this once.

const PB = (process.env.POCKETBASE_URL || '').replace(/\/+$/, '');
const EMAIL = process.env.PB_ADMIN_EMAIL || '';
const PASS = process.env.PB_ADMIN_PASS || '';

if (!PB || !EMAIL || !PASS) {
  console.error('Set POCKETBASE_URL, PB_ADMIN_EMAIL, PB_ADMIN_PASS');
  process.exit(1);
}

const txt = (name, required = false) => ({ name, type: 'text', required });
const num = (name) => ({ name, type: 'number', required: false });
const js = (name) => ({ name, type: 'json', required: false });

const COLLECTIONS = {
  accounts: [
    txt('fid'), txt('gmail'), txt('gmail_hash'), txt('uid'), txt('sim_upi'),
    num('balance'), num('avg_spend'), num('downstream_hops'), num('account_age_days'),
    num('past_flags'), num('tx_count'), num('created_at'), num('updated_at'),
    txt('risk_status'),
  ],
  transactions: [
    txt('fid'), txt('masked_id'), txt('uid'), txt('account_id'),
    txt('sender_account_no'), txt('receiver_upi'), txt('receiver_identifier'),
    num('amount'), num('risk_score'), txt('status'), js('flags'), js('triggered_rules'),
    num('avg_spend_used'), num('hops_used'), num('receiver_age_days'),
    num('receiver_flags'), num('account_flags'), num('txns_last_hour'),
    txt('ai_summary'), num('created_at'),
  ],
  uid_pool: [
    txt('fid'), txt('uid'), txt('gmail'), num('claimed_at'), num('seq'),
  ],
};

async function req(path, opts = {}, token) {
  const r = await fetch(`${PB}${path}`, {
    method: opts.method || 'GET',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: token } : {}),
    },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!r.ok) throw new Error(`${opts.method || 'GET'} ${path} → ${r.status}: ${String(text).slice(0, 300)}`);
  return data;
}

const auth = await req('/api/collections/_superusers/auth-with-password', {
  method: 'POST',
  body: { identity: EMAIL, password: PASS },
});
const token = auth.token;
console.log('✓ superuser auth ok');

for (const [name, fields] of Object.entries(COLLECTIONS)) {
  const existing = await req(`/api/collections/${name}`, {}, token).catch(() => null);
  if (existing) {
    console.log(`• ${name} already exists — skipping`);
    continue;
  }
  await req('/api/collections', {
    method: 'POST',
    body: {
      name, type: 'base', fields,
      // empty rules = public access (demo). Lock these down for real use.
      listRule: '', viewRule: '', createRule: '', updateRule: '', deleteRule: '',
    },
  }, token);
  console.log(`✓ created collection: ${name} (${fields.length} fields)`);
}

console.log('\nDone. Set Netlify env: POCKETBASE_URL=' + PB);
console.log('Firebase vars can stay — they are now the automatic fallback.');
