// ── FraudGuard AI Bot Controller ──
// Manages animated bot states, expressions, and sound effects
// States: idle, typing, thinking, safe, blocked

// --- Web Audio Synthesizer ---
class BotSoundEngine {
  constructor() {
    this.ctx = null;
    this.muted = false;
  }

  init() {
    if (!this.ctx) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    }
  }

  playTone(freq, type, duration, vol = 0.08, delay = 0) {
    if (this.muted) return;
    this.init();
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, this.ctx.currentTime + delay);

    gain.gain.setValueAtTime(vol, this.ctx.currentTime + delay);
    gain.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + delay + duration);

    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.start(this.ctx.currentTime + delay);
    osc.stop(this.ctx.currentTime + delay + duration);
  }

  typingBlip() {
    this.playTone(620 + Math.random() * 180, 'sine', 0.04, 0.03);
  }

  thinkingPulse() {
    this.playTone(440, 'triangle', 0.12, 0.05, 0);
    this.playTone(580, 'triangle', 0.12, 0.05, 0.14);
  }

  safeChime() {
    this.playTone(523.25, 'sine', 0.18, 0.1, 0);     // C5
    this.playTone(659.25, 'sine', 0.18, 0.1, 0.1);   // E5
    this.playTone(783.99, 'sine', 0.3, 0.12, 0.2);   // G5
  }

  blockedAlarm() {
    this.playTone(180, 'sawtooth', 0.22, 0.12, 0);
    this.playTone(135, 'sawtooth', 0.35, 0.14, 0.18);
  }
}

const sfx = new BotSoundEngine();

// --- Bot State Controller ---
const botCard = document.getElementById('botCard');
const botBadge = document.getElementById('botBadge');
const botSpeech = document.getElementById('botSpeech');
let typingTimeout = null;
let resetTimeout = null;

function setBotState(state, badgeText, message) {
  if (!botCard) return;
  clearTimeout(resetTimeout);
  botCard.className = `bot-card ${state}`;
  if (botBadge) botBadge.textContent = badgeText;
  if (botSpeech) botSpeech.textContent = message;
}

function resetBotToIdle(delay = 4500) {
  if (!botCard) return;
  clearTimeout(resetTimeout);
  resetTimeout = setTimeout(() => {
    setBotState('idle', 'AI GUARD ACTIVE', 'Ready. Monitoring transaction patterns in real time.');
  }, delay);
}

// Bot states synced with AI overlay stages
function botThinking() {
  setBotState('thinking', 'ANALYZING...', 'Evaluating fraud rules against live ledger…');
  sfx.thinkingPulse();
}

function botTyping() {
  setBotState('typing', 'WRITING REPORT...', 'Generating forensic analysis…');
  sfx.typingBlip();
}

function botSafe() {
  setBotState('safe', 'TRANSACTION SAFE', 'Payment verified — funds settled securely.');
  sfx.safeChime();
}

function botBlocked() {
  setBotState('blocked', 'FRAUD DETECTED', 'High risk detected — transaction blocked.');
  sfx.blockedAlarm();
}

// ── Local Forensic Report Engine (browser-side, zero API cost) ──
// Generates bank-grade investigation reports from transaction features.
// Deterministic but context-aware — picks templates by severity & rules.
function localForensicReport(res, rules, f, blocked) {
  const inr = n => `₹${(+n || 0).toLocaleString('en-IN')}`;
  const score = res.risk_score || 0;
  const triggered = (rules || []).filter(r => r.triggered).map(r => r.code);
  const clear = (rules || []).filter(r => !r.triggered).map(r => r.code);
  const sev = score >= 70 ? 'CRITICAL' : score >= 55 ? 'HIGH' : score >= 41 ? 'ELEVATED' : 'LOW';

  const narratives = {
    SUSPICIOUS_RECEIVER: 'receiver matches a known fraud-network UPI pattern — likely a mule or scam drop account',
    VALUE_SPIKE: `amount is ${f.amount >= 50000 ? 'a large multiple' : 'significantly above'} the account's typical spend profile (avg ${inr(f.avg_spend)})`,
    NETWORK_LAYERING: 'payment routes through layered intermediary accounts consistent with money-mule layering',
    RECEIVER_REPUTATION: 'counterparty shows prior fraud involvement or is a freshly-created high-risk account',
    FIRST_TIME_RECEIVER: 'payee has no prior transaction history with this account — classic first-contact fraud setup',
    HIGH_VALUE_NEW_ACCOUNT: 'large payment routed to a brand-new counterparty — highest-risk combination in UPI fraud (new account + big amount)',
    BALANCE_EXPOSURE: `transaction consumes ${Math.round((f.amount / Math.max(f.balance, 1)) * 100)}% of available balance — maximum-exposure drain attempt`,
    ROUND_AMOUNT: 'round-figure amount typical of scripted/fixed scam demands rather than organic spending',
    NIGHT_WINDOW: 'initiated during 00:00–05:00 IST — off-hours window with elevated fraud incidence',
    VELOCITY_ANOMALY: 'burst of recent transactions suggests account-takeover or coordinated draining',
  };

  const topReasons = triggered.slice(0, 3).map(c => narratives[c] || c.replace(/_/g, ' ').toLowerCase());

  if (blocked) {
    return `FORENSIC CASE FILE — ${res.masked_id}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SEVERITY: ${sev}  |  RISK SCORE: ${score}/100  |  VERDICT: BLOCKED
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TRANSACTION: ${inr(f.amount)} → ${res.receiver_upi || 'unregistered UPI'}
ACCOUNT: balance ${inr(f.balance)} · avg spend ${inr(f.avg_spend)} · ${f.tx_count ?? '—'} lifetime txns · flags ${f.account_flags ?? 0}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TRIGGERED (${triggered.length}/${rules.length}):
${triggered.map(c => `  ✗ ${c} — ${narratives[c] || 'anomalous signal'}`).join('\n')}
CLEARED (${clear.length}): ${clear.join(', ') || 'none'}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ANALYST NOTE: ${topReasons.join('; ') || 'risk threshold exceeded'}. Pattern consistent with ${score >= 70 ? 'organized fraud operation' : 'opportunistic scam attempt'}. Settlement withheld; sender balance preserved; incident committed to audit ledger and counterparty reputation updated.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FraudGuard AI · on-device forensic engine · zero external API cost`;
  }

  return `VERIFICATION REPORT — ${res.masked_id}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SEVERITY: ${sev}  |  RISK SCORE: ${score}/100  |  VERDICT: APPROVED
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TRANSACTION: ${inr(f.amount)} → ${res.receiver_upi || 'unregistered UPI'}
ACCOUNT: balance ${inr(f.balance)} · avg spend ${inr(f.avg_spend)} · healthy history
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ALL ${rules.length} RULES EVALUATED — ${triggered.length ? triggered.length + ' minor signal(s): ' + triggered.join(', ') : 'no anomalies detected'}
Signals within tolerance: amount profile, counterparty reputation, timing, velocity.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
ANALYST NOTE: Transaction exhibits normal behavioral fingerprint. Funds settled atomically; rolling spend baseline updated. AI forensic escalation bypassed per score-gate policy (≤40).
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FraudGuard AI · on-device forensic engine · zero external API cost`;
}

// Sound mute toggle
function initSoundToggle() {
  const soundToggle = document.getElementById('soundToggle');
  if (!soundToggle) return;
  soundToggle.addEventListener('click', (e) => {
    sfx.muted = !sfx.muted;
    e.target.textContent = sfx.muted ? '🔇' : '🔊';
  });
}

// Initialize bot on DOM ready
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => {
    initSoundToggle();
  });
} else {
  initSoundToggle();
}
