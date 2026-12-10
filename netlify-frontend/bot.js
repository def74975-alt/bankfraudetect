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

// Wire input listeners for typing state
function initBotTypingListeners() {
  const receiverInput = document.getElementById('receiver');
  const amountInput = document.getElementById('amount');

  [receiverInput, amountInput].forEach((input) => {
    if (!input) return;
    input.addEventListener('input', () => {
      sfx.typingBlip();
      setBotState('typing', 'READING INPUT...', 'Analyzing recipient & amount details...');
      clearTimeout(typingTimeout);
      typingTimeout = setTimeout(() => {
        setBotState('idle', 'AI GUARD ACTIVE', 'Ready to verify transaction.');
      }, 900);
    });
  });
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
    initBotTypingListeners();
    initSoundToggle();
  });
} else {
  initBotTypingListeners();
  initSoundToggle();
}
