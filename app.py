"""FraudGuard AI — Flask middleware: account init, deterministic rule engine,
masked transaction scanning, and live Gemini thinking-stream reports.

Privacy invariant: /stream-ai-report accepts ONLY masked_id, risk_score and
triggered rule flags. No Gmail, UPI ID, or account number ever reaches Gemini.
"""

import json
import os
import re
import secrets
import time

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, stream_with_context

import db
import firebase_sync

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

app = Flask(__name__)

GEMINI_MODEL = "gemini-2.5-flash"
# Ordered model candidates per provider — best first; the streamer tries each
# until one accepts the request ("best available" auto-selection).
NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"  # free credits: build.nvidia.com
NVIDIA_MODELS = [
    "moonshotai/kimi-k3.1-pro",
    "z-ai/glm-5.3-flash",
    "mistralai/mistral-large-4-1t-a52b",
    "google/gemma-3-12b-it",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
]
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"  # free tier: console.groq.com
GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "llama-3.1-8b-instant",
]
GEMINI_MODELS = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash-lite"]  # AI Studio free tier
# Failover cascade order (user-specified): NVIDIA → Groq → Gemini → offline.
PROVIDER_CHAIN = ["nvidia", "groq", "gemini"]
DECISION_THRESHOLD = 40


def _env_key(name: str) -> str:
    v = os.environ.get(name, "").strip()
    return "" if v.startswith("your_") else v


def _provider_configured(name: str) -> bool:
    key_name = {"nvidia": "NVIDIA_API_KEY", "groq": "GROQ_API_KEY", "gemini": "GEMINI_API_KEY"}[name]
    return bool(_env_key(key_name))


def ai_chain() -> list:
    """Configured providers in failover order (nvidia → groq → gemini)."""
    return [p for p in PROVIDER_CHAIN if _provider_configured(p)]


def ai_provider() -> str:
    """First configured provider in the cascade, or 'offline'."""
    chain = ai_chain()
    return chain[0] if chain else "offline"

# Suspicious accounts — pre-seeded bad actors for demo
SUSPICIOUS_UPIS = {
    'scam.claim@ybl', 'fraud.doubler@wzrd', 'kyc.update@micros',
    'prize.winner@paytm', 'crypto.doubler@wzrd', 'lottery.claim@upi',
}

# Deterministic rule-based scorer — every feature is computed live from the
# ledger (rolling avg_spend, real account age, live blocked counts, receiver
# history, hourly velocity, balance exposure). Weights are fixed and explainable.
# Scaled for ₹40k budget — transaction history is the center point.
# First 3 txns = learning period (VALUE_SPIKE suppressed) to establish baseline.
# After that, high amounts relative to avg_spend block, small amounts pass.
RULE_DEFS = [
    ("SUSPICIOUS_RECEIVER", "receiver UPI is a known scam/fraud account", 40,
     lambda f: (f.get("receiver_upi") or "").lower() in SUSPICIOUS_UPIS),
    ("VALUE_SPIKE", "amount >= 20x avg_spend OR >= ₹50,000 (after 3 txns)", 35,
     lambda f: f.get("tx_count", 0) >= 3 and f["amount"] >= max(20 * f["avg_spend"], 50000)),
    ("NETWORK_LAYERING", "downstream_hops >= 3", 35,
     lambda f: f["downstream_hops"] >= 3),
    ("RECEIVER_REPUTATION", "receiver age < 14d OR receiver has blocked txns OR account >=5 prior blocks", 30,
     lambda f: f["receiver_age_days"] < 14 or f["receiver_flags"] > 0 or f["account_flags"] >= 5),
    ("FIRST_TIME_RECEIVER", "receiver UPI has zero prior transactions", 10,
     lambda f: f["receiver_txns"] == 0),
    ("HIGH_VALUE_NEW_ACCOUNT", "amount >= ₹20,000 to a receiver with zero prior txns", 35,
     lambda f: f["receiver_txns"] == 0 and f["amount"] >= 20000),
    ("BALANCE_EXPOSURE", "amount > 60% of live balance", 15,
     lambda f: f["balance"] > 0 and f["amount"] > 0.6 * f["balance"]),
    ("ROUND_AMOUNT", "round amount >= ₹50,000 (multiple of 1000)", 10,
     lambda f: f["amount"] >= 50000 and f["amount"] % 1000 == 0),
    ("NIGHT_WINDOW", "transaction initiated 00:00–05:00 IST", 10,
     lambda f: 0 <= f["txn_hour"] < 5),
    ("VELOCITY_ANOMALY", ">=2 transactions in the last hour", 10,
     lambda f: f["txns_last_hour"] >= 2),
]


def evaluate_rules(f: dict):
    """Deterministic 0-100 scoring over live-computed features.
    Returns (score, triggered_flag_codes, rules_meta)."""
    score = 0
    flags = []
    rules_meta = []
    for code, desc, pts, test in RULE_DEFS:
        hit = bool(test(f))
        if hit:
            score += pts
            flags.append(code)
        rules_meta.append({"code": code, "desc": desc, "points": pts, "triggered": hit})
    return min(score, 100), flags, rules_meta


def _gen_masked_id() -> str:
    return "TX_" + secrets.token_hex(2).upper()


def _account_payload(account: dict, backend: str = None) -> dict:
    return {
        "gmail": account["gmail"],
        "uid": account["fake_account_no"],
        "fake_account_no": account["fake_account_no"],
        "sim_upi": account["sim_upi"],
        "balance": round(account["balance"], 2),
        "avg_spend": round(account["avg_spend"], 2),
        "downstream_hops": account["downstream_hops"],
        "account_age_days": account["account_age_days"],
        "past_flags": account["past_flags"],
        "risk_status": "FLAGGED" if account["past_flags"] >= 5 else "ACTIVE",
        "sync_backend": backend or firebase_sync.backend_status(),
    }


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def api_status():
    chain = ai_chain()
    preferred = {"nvidia": NVIDIA_MODELS[0], "groq": GROQ_MODELS[0], "gemini": GEMINI_MODELS[0]}
    return jsonify({
        "ok": True,
        "ai_provider": chain[0] if chain else "offline",
        "ai_chain": chain,
        "ai_model": preferred.get(chain[0]) if chain else None,
        "firebase_backend": firebase_sync.backend_status(),
    })


@app.post("/account/init")
def account_init():
    data = request.get_json(force=True, silent=True) or {}
    gmail = data.get("gmail", "")
    preferred_uid = data.get("uid") or data.get("preferred_uid") or None
    try:
        account = db.get_or_create_account(gmail, preferred_uid)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    # Brand-new account → seed a deterministic UPI transaction history so all
    # risk features (avg_spend, past_flags, receiver reputation) are live data.
    seeded = 0
    if db.txn_count(account["id"]) == 0:
        seeded = db.seed_history(account["id"], account["gmail"], account["fake_account_no"])
    sync = firebase_sync.sync_account(account)
    fresh = db.get_account(account["id"])  # reload post-seed/sync
    return jsonify({
        "ok": True,
        "seeded_transactions": seeded,
        "account": _account_payload(fresh, sync["backend"]),
        "recent_transactions": db.get_recent_transactions(fresh["id"]),
    })


@app.post("/scan-transaction")
def scan_transaction():
    t0 = time.time()
    data = request.get_json(force=True, silent=True) or {}

    sender = data.get("sender_gmail") or data.get("fake_account_no") or ""
    account = db.find_account(sender)
    if not account:
        return jsonify({"ok": False, "error": "account_not_found — init an account first"}), 404

    try:
        amount = float(data.get("amount", 0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_amount"}), 400
    if amount <= 0:
        return jsonify({"ok": False, "error": "amount_must_be_positive"}), 400

    receiver_upi = (data.get("receiver_upi") or "").strip()

    # ── Live feature computation (nothing hardcoded) ──
    # avg_spend & balance: rolling values maintained atomically by the ledger.
    # account_age_days: real age from created_at. past_flags: live BLOCKED count.
    # receiver reputation: derived from actual prior transactions to this UPI;
    # unseen receivers get a deterministic pseudo-age (stable per receiver).
    account_age_days = max(0, int((time.time() - account["created_at"]) / 86400))
    account_flags = db.blocked_count(account["id"])
    txns_last_hour = db.txns_since(account["id"], time.time() - 3600)
    recv = db.receiver_stats(receiver_upi) if receiver_upi else None
    if recv:
        receiver_age_days = max(0, int((time.time() - recv["first_seen"]) / 86400))
        receiver_flags = recv["blocked"]
        receiver_txns = recv["txn_count"]
    else:
        receiver_age_days = db.pseudo_receiver_age_days(receiver_upi) if receiver_upi else 365
        receiver_flags = 0
        receiver_txns = 0

    # Simulation drawer values may override profile defaults, but live ledger
    # signals (flags, age, velocity) always win — they can't be spoofed away.
    avg_spend = float(data.get("avg_spend", account["avg_spend"]))
    hops = int(data.get("downstream_hops", account["downstream_hops"]))
    past_flags = max(int(data.get("past_flags", 0)), account_flags)
    if "receiver_age_days" in data:
        receiver_age_days = int(data["receiver_age_days"])

    features = {
        "amount": amount,
        "avg_spend": round(avg_spend, 2),
        "balance": round(account["balance"], 2),
        "downstream_hops": hops,
        "account_age_days": account_age_days,
        "account_flags": account_flags,
        "past_flags": past_flags,
        "receiver_age_days": receiver_age_days,
        "receiver_flags": receiver_flags,
        "receiver_txns": receiver_txns,
        "txns_last_hour": txns_last_hour,
        "txn_hour": int(time.gmtime(time.time() + 19800).tm_hour),  # IST hour
        "tx_count": account.get("tx_count", 0),  # For learning period
        "receiver_upi": receiver_upi,  # For suspicious receiver check
    }

    risk_score, flags, rules_meta = evaluate_rules(features)
    status = "APPROVED" if risk_score <= DECISION_THRESHOLD else "BLOCKED"
    masked_id = _gen_masked_id()

    db.record_transaction(
        account_id=account["id"],
        masked_id=masked_id,
        sender_account_no=account["fake_account_no"],
        receiver_identifier=receiver_upi,
        amount=amount,
        risk_score=risk_score,
        status=status,
        triggered_rules=flags,
    )

    if status == "APPROVED":
        firebase_sync.sync_account(db.get_account(account["id"]))

    # If the payee is a registered account, return its REAL post-settlement
    # balance so the UI can show a true "money received" confirmation.
    receiver_account = None
    if status == "APPROVED" and receiver_upi:
        recv = db.find_account(receiver_upi)
        if recv and recv["id"] != account["id"]:
            receiver_account = {
                "uid": recv["fake_account_no"],
                "sim_upi": recv["sim_upi"],
                "balance": round(db.get_account(recv["id"])["balance"], 2),
            }

    fresh = db.get_account(account["id"])
    return jsonify({
        "ok": True,
        "masked_id": masked_id,
        "status": status,
        "risk_score": risk_score,
        "flags": flags,
        "rules": rules_meta,
        "features": features,
        "ai_bypassed": status == "APPROVED",
        "sender": {
            "gmail": account["gmail"],
            "fake_account_no": account["fake_account_no"],
            "sim_upi": account["sim_upi"],
        },
        "receiver_upi": receiver_upi,
        "amount": amount,
        "receiver_account": receiver_account,
        "eval_time_ms": round((time.time() - t0) * 1000, 2),
        "account": _account_payload(fresh),
        "recent_transactions": db.get_recent_transactions(account["id"], limit=8),
        "sync_backend": firebase_sync.backend_status(),
    })


def _sse(payload: dict) -> str:
    return "data: " + json.dumps(payload) + "\n\n"


def _build_prompt(masked_id: str, risk_score: int, flags: list) -> str:
    return (
        "You are an autonomous bank cyber-analyst for FraudGuard AI middleware.\n"
        f"A transaction {masked_id} scored {risk_score}/100 risk and triggered rules: {', '.join(flags) if flags else 'none'}.\n"
        "Write a concise forensic report with EXACTLY two sections:\n"
        "FORENSIC DEDUCTION: one sharp sentence connecting the triggered flags.\n"
        "RECOMMENDED ACTION: two concise sentences recommending account freeze and compliance escalation.\n"
        "Do not include any personal data — you only know the masked ID and score."
    )


def _fallback_text(masked_id: str, risk_score: int, flags: list, reason: str = "") -> str:
    return (
        f"FORENSIC DEDUCTION: Transaction {masked_id} scored {risk_score}/100 with flags "
        f"{', '.join(flags) if flags else 'none'}{(' — ' + reason) if reason else ''} indicating "
        "coordinated mule-account behavior.\n\n"
        "RECOMMENDED ACTION: Freeze the sender account immediately and preserve transaction logs. "
        "Escalate to the financial crime compliance team for SAR filing within 24 hours."
    )


def _fallback_stream(text: str, provider: str = "offline"):
    """Word-by-word SSE stream used when no AI provider is reachable."""
    yield _sse({"type": "thought", "text": f"[{provider}-analyst] AI provider unavailable — running deterministic fallback analysis."})
    for w in text.split(" "):
        yield _sse({"type": "answer", "text": w + " "})
        time.sleep(0.03)
    yield _sse({"type": "done"})


def _openai_stream(masked_id: str, risk_score: int, flags: list,
                   url: str, models: list, api_key: str, provider: str):
    """OpenAI-compatible SSE streamer with per-provider model failover.

    Tries each candidate model in order; the first that streams an answer wins.
    Returns True (via generator return) when an answer was delivered — the
    caller then stops the cascade. Returns False to trigger the next provider.
    """
    import requests

    prompt = _build_prompt(masked_id, risk_score, flags)
    answer_started = False
    full_answer = []
    for model in models:
        try:
            yield _sse({"type": "thought", "text": f"[{provider}-analyst] trying {model} for masked txn {masked_id} (score {risk_score})…"})
            resp = requests.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.2,
                    "stream": True,
                    "messages": [{"role": "user", "content": prompt}],
                },
                stream=True, timeout=45,
            )
            resp.raise_for_status()
            for line in resp.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    delta = json.loads(payload)["choices"][0]["delta"].get("content") or ""
                except Exception:
                    continue
                if delta:
                    answer_started = True
                    full_answer.append(delta)
                    yield _sse({"type": "answer", "text": delta})
            resp.close()
            if answer_started:
                break
        except Exception as e:
            yield _sse({"type": "thought", "text": f"[{provider}-analyst] {model} failed ({type(e).__name__}) — trying next option."})
    if answer_started:
        try:
            db.set_ai_summary(masked_id, "".join(full_answer)[:2000])
        except Exception:
            pass
        yield _sse({"type": "done"})
        return True
    return False


def _gemini_stream(masked_id: str, risk_score: int, flags: list):
    """Gemini stream with model failover. Returns True if an answer was delivered."""
    try:
        from google import genai
        from google.genai import types
    except Exception:
        return False
    client = genai.Client(api_key=_env_key("GEMINI_API_KEY"))
    prompt = _build_prompt(masked_id, risk_score, flags)
    for model in GEMINI_MODELS:
        answer_started = False
        full_answer = []
        try:
            yield _sse({"type": "thought", "text": f"[gemini-analyst] trying {model} for masked txn {masked_id} (score {risk_score})…"})
            config = types.GenerateContentConfig(
                thinking_config=types.ThinkingConfig(include_thoughts=True, thinking_budget=512),
                temperature=0.2,
            )
            for chunk in client.models.generate_content_stream(
                model=model, contents=prompt, config=config
            ):
                candidates = getattr(chunk, "candidates", None) or []
                if not candidates:
                    continue
                content = getattr(candidates[0], "content", None)
                for part in getattr(content, "parts", None) or []:
                    text = getattr(part, "text", "") or ""
                    if not text:
                        continue
                    if getattr(part, "thought", False):
                        yield _sse({"type": "thought", "text": text})
                    else:
                        answer_started = True
                        full_answer.append(text)
                        yield _sse({"type": "answer", "text": text})
            if answer_started:
                try:
                    db.set_ai_summary(masked_id, "".join(full_answer)[:2000])
                except Exception:
                    pass
                yield _sse({"type": "done"})
                return True
            yield _sse({"type": "thought", "text": f"[gemini-analyst] {model} produced no answer — trying next option."})
        except Exception as e:
            yield _sse({"type": "thought", "text": f"[gemini-analyst] {model} failed ({type(e).__name__}) — trying next option."})
    return False


_NVIDIA_NONCHAT = re.compile(
    r"embed|guard|safety|detect|translate|ising|retriever|nvclip|starcoder|gliner|"
    r"laguna|decider|pplx|ai-synthetic|cosmos|riva|nano-omni|content-safety", re.I)
_NVIDIA_MODELS_CACHE = None


def _nvidia_models() -> list:
    """Ask NVIDIA's live /models catalog which chat models exist right now —
    the catalog rotates, so hardcoded ids go EOL. Cached per process."""
    global _NVIDIA_MODELS_CACHE
    if _NVIDIA_MODELS_CACHE:
        return _NVIDIA_MODELS_CACHE
    try:
        import requests
        r = requests.get("https://integrate.api.nvidia.com/v1/models", timeout=8)
        ids = [m["id"] for m in r.json().get("data", [])]
        chat = [i for i in ids if i and not _NVIDIA_NONCHAT.search(i)]
        if chat:
            _NVIDIA_MODELS_CACHE = chat[:6]
            return _NVIDIA_MODELS_CACHE
    except Exception:
        pass
    _NVIDIA_MODELS_CACHE = NVIDIA_MODELS
    return _NVIDIA_MODELS_CACHE


def _provider_stream(name: str, masked_id: str, risk_score: int, flags: list):
    """Dispatch to a provider's streaming generator (returns bool via yield-from)."""
    if name == "nvidia":
        return (yield from _openai_stream(masked_id, risk_score, flags,
                                          NVIDIA_URL, _nvidia_models(), _env_key("NVIDIA_API_KEY"), "nvidia"))
    if name == "groq":
        return (yield from _openai_stream(masked_id, risk_score, flags,
                                          GROQ_URL, GROQ_MODELS, _env_key("GROQ_API_KEY"), "groq"))
    if name == "gemini":
        return (yield from _gemini_stream(masked_id, risk_score, flags))
    return False


def _ai_stream(masked_id: str, risk_score: int, flags: list):
    """Failover cascade: NVIDIA → Groq → Gemini → deterministic offline fallback."""
    for provider in ai_chain():
        ok = yield from _provider_stream(provider, masked_id, risk_score, flags)
        if ok:
            return
        yield _sse({"type": "thought", "text": f"[middleware] {provider} exhausted — failing over to next provider."})
    yield from _fallback_stream(_fallback_text(masked_id, risk_score, flags, "all AI providers unreachable"))


@app.post("/stream-ai-report")
def stream_ai_report():
    """SSE endpoint. Accepts ONLY masked_id, risk_score, flags — zero PII."""
    data = request.get_json(force=True, silent=True) or {}
    masked_id = (data.get("masked_id") or "").strip()
    try:
        risk_score = int(data.get("risk_score", 0))
    except (TypeError, ValueError):
        risk_score = 0
    flags = data.get("flags") or []
    if not masked_id:
        return jsonify({"ok": False, "error": "masked_id_required"}), 400

    tx = db.get_transaction_by_masked(masked_id)
    if tx and tx["status"] == "APPROVED":
        return jsonify({"ok": False, "error": "transaction_not_blocked"}), 400

    return Response(
        stream_with_context(_ai_stream(masked_id, risk_score, flags)),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/admin/accounts", methods=["GET", "POST"])
def admin_accounts():
    """Admin Control view: UID pool claim status + every account + totals.
    Password-gated — without it only the public UID pool is returned."""
    data = request.get_json(silent=True) or {}
    authed = (data.get("password") or "") == os.environ.get("ADMIN_PASSWORD", "FRD001")
    payload = db.admin_accounts()
    if not authed:
        return jsonify({"ok": True, "authed": False,
                        "pool": payload["pool"], "pool_stats": payload["pool_stats"]})
    return jsonify({"ok": True, "authed": True, **payload})


@app.get("/admin/backup")
def admin_backup():
    """Download a portable .sql dump (accounts + transactions + uid_pool)."""
    return Response(
        db.export_sql(),
        mimetype="application/sql",
        headers={"Content-Disposition": "attachment; filename=fraudguard-backup.sql"},
    )


@app.post("/transaction-history")
def transaction_history():
    """Full ledger for the Transaction History tab (live data only)."""
    data = request.get_json(force=True, silent=True) or {}
    sender = data.get("sender_gmail") or data.get("uid") or data.get("fake_account_no") or ""
    account = db.find_account(sender)
    if not account:
        return jsonify({"ok": False, "error": "account_not_found"}), 404
    
    # Get all transactions for this account (sent)
    sent_txs = db.get_all_transactions(account["id"])
    
    # Get transactions where this account is the receiver (received)
    # For P2P: receiver_identifier matches sim_upi
    received_txs = db.get_transactions_by_receiver(account["sim_upi"])
    
    # Combine and deduplicate by masked_id
    all_txs = {t["masked_id"]: t for t in sent_txs + received_txs}
    combined = list(all_txs.values())
    combined.sort(key=lambda x: x["created_at"], reverse=True)
    
    return jsonify({
        "ok": True,
        "account": _account_payload(account),
        "transactions": combined,
    })


@app.post("/override-transaction")
def override_transaction():
    data = request.get_json(force=True, silent=True) or {}
    masked_id = (data.get("masked_id") or "").strip()
    result = db.override_transaction(masked_id)
    if not result.get("ok"):
        return jsonify(result), 400
    # re-sync account balance to Firebase mirror
    tx = db.get_transaction_by_masked(masked_id)
    if tx:
        acct = db.get_account(tx["account_id"])
        if acct:
            firebase_sync.sync_account(acct)
    return jsonify({**result, "ok": True})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
