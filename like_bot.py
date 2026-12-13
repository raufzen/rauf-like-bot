"""RAUFZEN LIKE BOT - Telegram interface.

Free Fire profile-like bot:
  /like  -> UID -> region -> likes (max 200) -> confirm
  accounts generate on demand, save in accounts.json, reuse next day.

Token:  env TG_BOT_TOKEN=...   ya  config.json  ->  {"token": "..."}
        ya  python like_bot.py 123456:ABC...
"""
import asyncio
import html
import json
import os
import sys
import time

import aiohttp

from like_engine import LikeEngine, fetch_profile, login_existing
from credits import Credits

CODE_DIR = os.path.dirname(os.path.abspath(__file__))
# DATA_DIR lets Docker/PaaS keep state (credits, usage, tokens) on a volume.
BASE = os.environ.get("DATA_DIR") or CODE_DIR
try:
    os.makedirs(BASE, exist_ok=True)
except Exception:
    pass
CFG_PATH = os.path.join(BASE, "config.json")
DEFAULT_CFG = {
    "token": "",
    "admin_ids": [8964474291],
    "default_region": "BD",
    "max_likes": 200,
    "free_daily": 10,
    "credit_rates": [[100, 40], [500, 180], [1000, 320]],
    "admin_contact": "@Rauf02",
    "admin_link": "https://t.me/Rauf02",
    "concurrency": 6,
    "gen_workers": 3,
    "like_api": {
        "enabled": True,
        "url": "http://127.0.0.1:5069",
        "key": "RAUFZEN",
        "regions": ["BD"],
        "timeout": 180,
    },
}

REGIONS = ["IND", "PK", "BD", "ME", "ID", "TH", "VN", "SG", "US", "GB"]
REGION_NAMES = {
    "IND": "India", "PK": "Pakistan", "BD": "Bangladesh", "ME": "Middle East",
    "ID": "Indonesia", "TH": "Thailand", "VN": "Vietnam", "SG": "Singapore",
    "US": "USA", "GB": "UK",
}


def _env_int(name, default):
    try:
        return int(str(os.environ.get(name) or "").strip())
    except Exception:
        return default


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f) or {})
    except Exception:
        pass

    # ---- environment overrides (PaaS / Docker deployments) ----
    env = os.environ
    if env.get("TG_BOT_TOKEN"):
        cfg["token"] = env["TG_BOT_TOKEN"].strip()
    if env.get("ADMIN_IDS"):
        ids = []
        for x in env["ADMIN_IDS"].replace(";", ",").split(","):
            x = x.strip()
            if x.isdigit():
                ids.append(int(x))
        if ids:
            cfg["admin_ids"] = ids
    if env.get("DEFAULT_REGION"):
        cfg["default_region"] = env["DEFAULT_REGION"].strip().upper()
    if env.get("MAX_LIKES"):
        cfg["max_likes"] = _env_int("MAX_LIKES", cfg.get("max_likes", 200))
    if env.get("FREE_DAILY"):
        cfg["free_daily"] = _env_int("FREE_DAILY", cfg.get("free_daily", 10))
    if env.get("CONCURRENCY"):
        cfg["concurrency"] = _env_int("CONCURRENCY", cfg.get("concurrency", 6))
    if env.get("ADMIN_CONTACT"):
        cfg["admin_contact"] = env["ADMIN_CONTACT"].strip()
    if env.get("ADMIN_LINK"):
        cfg["admin_link"] = env["ADMIN_LINK"].strip()
    api = dict(cfg.get("like_api") or {})
    if env.get("LIKE_API_ENABLED"):
        api["enabled"] = env["LIKE_API_ENABLED"].strip().lower() in (
            "1", "true", "yes", "on")
    if env.get("LIKE_API_URL"):
        api["url"] = env["LIKE_API_URL"].strip()
    if env.get("LIKE_API_KEY"):
        api["key"] = env["LIKE_API_KEY"].strip()
    if env.get("LIKE_API_REGIONS"):
        api["regions"] = [x.strip().upper()
                          for x in env["LIKE_API_REGIONS"].split(",")
                          if x.strip()]
    cfg["like_api"] = api
    return cfg


def save_cfg(cfg):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


def esc(s):
    return html.escape(str(s if s is not None else ""))


def kb(rows):
    return {"inline_keyboard": rows}


def btn(text, data):
    return {"text": text, "callback_data": data}


LINE = "━━━━━━━━━━━━━━━"
REGION_FLAGS = {"IND": "🇮🇳", "PK": "🇵🇰", "BD": "🇧🇩", "ME": "🌍", "ID": "🇮🇩",
                "TH": "🇹🇭", "VN": "🇻🇳", "SG": "🇸🇬", "US": "🇺🇸", "GB": "🇬🇧"}


def brand():
    return ("🔥 <b>RAUFZEN LIKE BOT</b> 🔥\n"
            "<i>Free Fire profile likes · powered by RaufZen</i>")


# ------------------------------------------------------------------ telegram
class TG:
    def __init__(self, token):
        self.token = token
        self.base = "https://api.telegram.org/bot" + token + "/"
        self.session = None

    async def start(self):
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=70))

    async def close(self):
        if self.session:
            await self.session.close()

    async def call(self, method, **params):
        for _ in range(3):
            try:
                async with self.session.post(self.base + method, json=params) as r:
                    data = await r.json(content_type=None)
                if data.get("ok"):
                    return data.get("result")
                desc = str(data.get("description") or "").lower()
                if data.get("error_code") == 400 and "not modified" in desc:
                    return {"not_modified": True}
                print("[TG-ERR] %s %s %s" % (
                    method, data.get("error_code"),
                    str(data.get("description") or "")[:160]), flush=True)
                if data.get("error_code") == 429:
                    await asyncio.sleep(int((data.get("parameters") or {}).get("retry_after", 2)))
                    continue
                return None
            except Exception:
                await asyncio.sleep(2)
        return None

    async def send(self, chat, text, markup=None, preview=False):
        return await self.call("sendMessage", chat_id=chat, text=text,
                               parse_mode="HTML", reply_markup=markup,
                               disable_web_page_preview=not preview)

    async def edit(self, chat, msg_id, text, markup=None):
        return await self.call("editMessageText", chat_id=chat,
                               message_id=msg_id, text=text,
                               parse_mode="HTML", reply_markup=markup,
                               disable_web_page_preview=True)

    async def answer_cb(self, cb_id, text=None):
        params = {"callback_query_id": cb_id}
        if text:
            params["text"] = text
        await self.call("answerCallbackQuery", **params)


# ------------------------------------------------------------------ state
CFG = load_cfg()
ENGINE = LikeEngine(BASE, concurrency=CFG.get("concurrency", 6),
                    gen_workers=CFG.get("gen_workers", 3),
                    like_api=CFG.get("like_api"),
                    min_sender_level=_env_int("MIN_SENDER_LEVEL", 8))
CRED = Credits(BASE, free_daily=CFG.get("free_daily", 10),
               admin_ids=CFG.get("admin_ids"))
TG_BOT = None
STATE = {}          # chat_id -> wizard state
QUEUE = asyncio.Queue()
RUNNING = {"active": False, "cancel": False, "chat": None,
           "kind": None, "target": None, "region": None,
           "count": 0, "started": 0}

# ------------------------------------------------------------ anti-spam / rate limit
# Har user: RL_MAX messages per RL_WINDOW seconds. Limit cross -> warning,
# bar-bar cross -> RL_MUTE seconds ka temporary block. Admin exempt.
RL_MAX = max(3, _env_int("RATE_LIMIT", 8))
RL_WINDOW = 10.0
RL_WARN_COOLDOWN = 45.0
RL_MUTE = 60.0
RL_MUTE_STRIKES = 3
RL = {}             # chat_id -> {"hits": [...], "warn_at": float,
                    #              "mute_until": float, "strikes": int}


def rl_check(chat):
    """Rate limit ek chat ke liye. Returns (allowed, notice_or_None)."""
    if CRED.is_admin(chat):
        return True, None
    now = time.time()
    r = RL.get(chat)
    if r is None:
        r = {"hits": [], "warn_at": 0.0, "mute_until": 0.0, "strikes": 0}
        RL[chat] = r
    if r["mute_until"] > now:
        return False, None
    if r["mute_until"]:
        r["mute_until"] = 0.0
        r["hits"] = []
        r["strikes"] = 0
    r["hits"] = [t for t in r["hits"] if now - t < RL_WINDOW]
    r["hits"].append(now)
    if len(r["hits"]) <= RL_MAX:
        return True, None
    r["strikes"] += 1
    if r["strikes"] >= RL_MUTE_STRIKES:
        r["mute_until"] = now + RL_MUTE
        r["hits"] = []
        r["strikes"] = 0
        print("[RATE] %s muted %ds" % (chat, int(RL_MUTE)), flush=True)
        return False, ("🚫 <b>Temporary block — %d second</b>\n"
                       "Aap bar-bar messages bhej rahe hain. "
                       "%d sec baad phir try karein."
                       % (int(RL_MUTE), int(RL_MUTE)))
    if now - r["warn_at"] >= RL_WARN_COOLDOWN:
        r["warn_at"] = now
        print("[RATE] %s warned (strike %d)" % (chat, r["strikes"]),
              flush=True)
        return False, ("⚠️ <b>Ziyada messages!</b>\n"
                       "Aap bahut tez bhej rahe hain. "
                       "%d sec me max <b>%d</b> messages allowed hain — "
                       "thora sabr karein. 😌"
                       % (int(RL_WINDOW), RL_MAX))
    return False, None


# ------------------------------------------------------------------ helpers
def main_menu():
    return kb([
        [btn("❤️ LIKE PROFILE", "m:like")],
        [btn("👥 ACCOUNTS", "m:acc"), btn("📊 STATUS", "m:status")],
        [btn("💳 CREDITS", "m:credits"), btn("❓ HELP", "m:help")],
    ])


def region_kb():
    rows = []
    labels = []
    for r in REGIONS:
        ok = ENGINE.public.level_ok(r)
        label = REGION_FLAGS.get(r, "") + " " + r
        if ok is True and ENGINE.public.alive(r):
            label += " ✅"
        elif ok is False:
            label += " ⚠️"
        labels.append(label)
    for i in range(0, len(labels), 2):
        rows.append([btn(labels[i], "reg:" + REGIONS[i]),
                     btn(labels[i + 1], "reg:" + REGIONS[i + 1])])
    rows.append([btn("⬅️ Menu", "m:menu")])
    return kb(rows)


def count_kb():
    return kb([
        [btn("25", "cnt:25"), btn("50", "cnt:50")],
        [btn("100", "cnt:100"), btn("150", "cnt:150")],
        [btn("200", "cnt:200"), btn("✍️ Custom", "cnt:custom")],
        [btn("⬅️ Back", "m:like")],
    ])


async def start_like_flow(chat, uid=None):
    if uid:
        STATE[chat] = {"step": "region", "uid": str(uid),
                       "region": CFG.get("default_region", "IND")}
        await TG_BOT.send(
            chat,
            "🎯 UID: <code>%s</code>\n"
            "━━━━━━━━━━━━━━━\n"
            "🌍 <b>Server region choose karein</b>\n"
            "<i>✅ = senders ready · ⚠️ = level-8+ account chahiye</i>"
            % esc(uid), region_kb())
        return
    STATE[chat] = {"step": "uid"}
    await TG_BOT.send(
        chat,
        "❤️ <b>LIKE PROFILE</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "👤 Jis player ko like chahiye uska <b>Free Fire UID</b> bhejein.\n"
        "<i>sirf numbers · e.g.</i> <code>8558363454</code>\n\n"
        "🎯 Max <b>200</b> likes / din",
        kb([[btn("⬅️ Menu", "m:menu")]]))


async def ask_region(chat):
    st = STATE.get(chat, {})
    await TG_BOT.send(
        chat,
        "🎯 UID: <code>%s</code>\n"
        "━━━━━━━━━━━━━━━\n"
        "🌍 <b>Server region choose karein</b>"
        % esc(st.get("uid")), region_kb())


async def ask_count(chat):
    st = STATE.get(chat, {})
    region = st.get("region")
    target = st.get("uid")
    avail = len(ENGINE.pool.senders(region, target))
    try:
        await ENGINE.public.ensure(region)
    except Exception:
        pass
    used = ENGINE.pool.used_today(target)
    pub = len(ENGINE.public.usable(region, used))
    cred = len(ENGINE.public.cred_accounts(region, used))
    await TG_BOT.send(
        chat,
        "🎯 UID: <code>%s</code>\n"
        "🌍 Region: <b>%s %s</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🧠 Saved: <b>%d</b> · 🌐 Tokens: <b>%d</b> · 🔑 Creds: <b>%d</b>\n"
        "%s\n"
        "━━━━━━━━━━━━━━━\n"
        "❤️ <b>Kitne likes?</b> (max %d)"
        % (esc(target), REGION_FLAGS.get(region, ""), esc(region),
           avail, pub, cred,
           quota_line(chat), int(CFG.get("max_likes", 200))),
        count_kb())


def confirm_text(st, chat=0):
    target = st.get("uid")
    region = st.get("region")
    count = int(st.get("count") or 0)
    allowed = CRED.allowed(chat)
    eff = min(count, allowed)
    avail = len(ENGINE.pool.senders(region, target))
    used = ENGINE.pool.used_today(target)
    pub = len(ENGINE.public.usable(region, used))
    cred = len(ENGINE.public.cred_accounts(region, used))
    ready = avail + pub + cred
    high = sum(1 for a in ENGINE.pool.live_accounts()
               if int(a.get("level") or 0) >= 8)
    shortage = max(0, count - ready)
    return (
        "❤️ <b>LIKE CONFIRM</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🎯 UID: <code>%s</code>\n"
        "🌍 Region: <b>%s %s</b>\n"
        "❤️ Likes: <b>%d</b>%s\n"
        "━━━━━━━━━━━━━━━\n"
        "🧠 Saved: <b>%d</b> · 🌐 Tokens: <b>%d</b> · 🔑 Creds: <b>%d</b>\n"
        "🔝 Level 8+ saved: <b>%d</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "%s\n"
        "━━━━━━━━━━━━━━━\n"
        "%s"
        % (esc(target), REGION_FLAGS.get(region, ""), esc(REGION_NAMES.get(region, region)),
           eff,
           (" <i>(quota: %d)</i>" % eff) if eff < count else "",
           avail, pub, cred, high, quota_line(chat),
           ("⚠️ Sirf <b>%d</b> sender available — %d likes max bhej sakte hain."
            % (ready, ready)) if shortage else
           ("⚠️ Quota khatam — credits lein." if allowed <= 0
            else "✅ Senders ready, foran like shuru honge."))
    )


# ------------------------------------------------------------------ job runner
async def status_edit(chat, msg_id, text, markup=None):
    r = await TG_BOT.edit(chat, msg_id, text, markup)
    if r is None and msg_id:
        # message too old / not editable -> send a fresh one
        await TG_BOT.send(chat, text, markup)


async def run_like_job(job):
    chat = job["chat"]
    target = job["target"]
    region = job["region"]
    count = job["count"]
    RUNNING.update(active=True, cancel=False, chat=chat, kind="like",
                   target=target, region=region, count=count,
                   started=time.time())
    msg = await TG_BOT.send(
        chat,
        "⏳ <b>LIKE JOB START</b>\n"
        "🎯 UID: <code>%s</code>\n🌍 %s\n❤️ %d likes"
        % (esc(target), esc(region), count),
        kb([[btn("🛑 CANCEL", "cancel")]]))
    msg_id = (msg or {}).get("message_id")
    last = {"t": 0.0}

    async def progress(stage, done, total, extra):
        now = time.time()
        if now - last["t"] < 4 and done < total:
            return
        last["t"] = now
        if stage == "api":
            text = ("🔌 <b>LIKE API SE LIKES</b>\n"
                    "🎯 <code>%s</code>\n"
                    "⏳ Level-8+ accounts se likes bhej raha hai..."
                    % esc(target))
        elif stage == "gen_start":
            text = ("🧬 <b>ACCOUNTS GENERATING</b>\n"
                    "🎯 <code>%s</code>\n❤️ %d likes ke liye accounts ban rahe hain..."
                    % (esc(target), count))
        elif stage == "gen":
            text = ("🧬 <b>ACCOUNTS GENERATING</b>\n"
                    "📦 %d / %d\n"
                    "⏳ Please wait...\n\n"
                    "<i>Accounts save ho rahe hain — dobara nahi banenge.</i>"
                    % (done, total))
        else:
            text = ("❤️ <b>LIKES SENDING</b>\n"
                    "📤 %d / %d\n"
                    "✅ Success ke baad accounts save hote hain."
                    % (done, total))
        if msg_id:
            await status_edit(chat, msg_id, text, kb([[btn("🛑 CANCEL", "cancel")]]))

    try:
        res = await ENGINE.like_target(
            target, region, count, progress=progress,
            cancelled=lambda: RUNNING.get("cancel", False))
    except Exception as e:
        if msg_id:
            await status_edit(chat, msg_id, "❌ <b>ERROR</b>\n<code>%s</code>" % esc(e),
                              main_menu())
        return
    finally:
        RUNNING.update(active=False, chat=None, kind=None)

    if res.get("ok"):
        # charge only what Garena really counted (profile before -> after).
        # Some likes are accepted by the API but FF ignores them (low level /
        # duplicate) — user should not pay for those.
        sent_total = int(res.get("api_given") or 0) + int(res.get("sent") or 0)
        delivered = min(sent_total, int(res.get("requested") or count))
        before = res.get("before_likes")
        after = res.get("after_likes")
        verified = None
        if isinstance(before, int) and isinstance(after, int):
            verified = max(0, after - before)
            delivered = min(verified, int(res.get("requested") or count))
        free_used = cred_used = 0
        if delivered and not CRED.is_admin(chat):
            free_used, cred_used = CRED.charge(chat, delivered)
        charge_line = ""
        if delivered:
            if CRED.is_admin(chat):
                charge_line = "👑 Admin — charge nahi laga"
            else:
                charge_line = "💳 Charge: <b>%d</b> likes" % delivered
                charge_line += ("\n🎁 Free used: <b>%d</b> · 💳 Credits: <b>%d</b>"
                                "\n💳 Balance: <b>%d</b>"
                                "\n🎁 Free left: <b>%d/%d</b>"
                                % (free_used, cred_used, CRED.balance(chat),
                                   CRED.free_left(chat),
                                   int(CFG.get("free_daily", 10))))
        if verified is not None and sent_total > verified:
            charge_line += ("\nℹ️ <b>%d</b> likes FF ne count nahi kiye — "
                            "unka charge nahi laga." % (sent_total - verified))
        gain = ""
        if isinstance(before, int) and isinstance(after, int):
            gain = "\n📈 Profile likes: <b>%d</b> → <b>%d</b> (+%d)" % (
                before, after, max(0, after - before))
        text = (
            "✅ <b>LIKE JOB DONE</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "🎯 UID: <code>%s</code>\n"
            "👤 %s\n"
            "🌍 Region: <b>%s</b>\n"
            "❤️ Sent: <b>%d</b> / %d\n"
            "⚠️ Failed: <b>%d</b>%s\n"
            "🔌 API likes: <b>%d</b>\n"
            "🌐 Public senders: <b>%d</b>\n"
            "🧠 Pool: <b>%d</b> accounts saved\n"
            "%s"
            "⏱ %s\n"
            "%s\n"
            "━━━━━━━━━━━━━━━\n"
            "📅 <i>Kal inhi pool accounts se dobara like ho sakta hai.</i>"
            % (esc(target), esc(res.get("nickname") or "-"), esc(region),
               res.get("sent", 0), res.get("requested", count),
               res.get("failed", 0), gain,
               res.get("api_given", 0),
               res.get("public_sent", 0),
               (res.get("pool") or {}).get("total", 0),
               (("⚠️ <b>%d low-level accounts</b> — FF inke likes count nahi karega.\n"
                 % int(res.get("low_level") or 0))
                if int(res.get("low_level") or 0) else ""),
               fmt_secs(res.get("seconds", 0)), charge_line)
        )
    else:
        errs = res.get("errors") or {}
        err_txt = "\n".join("• %s × %d" % (esc(k), v) for k, v in list(errs.items())[:4])
        text = (
            "❌ <b>LIKE JOB FAILED</b>\n"
            "🎯 UID: <code>%s</code>\n🌍 %s\n"
            "✅ Sent: %d\n⚠️ Failed: %d\n%s\n\n%s"
            % (esc(target), esc(region), res.get("sent", 0),
               res.get("failed", 0),
               ("<code>%s</code>" % esc(res.get("error"))) if res.get("error") else "",
               ("<b>Reasons:</b>\n" + err_txt) if err_txt else "")
        )
    if msg_id:
        await status_edit(chat, msg_id, text, main_menu())
    else:
        await TG_BOT.send(chat, text, main_menu())


async def run_gen_job(job):
    chat = job["chat"]
    region = job["region"]
    count = job["count"]
    RUNNING.update(active=True, cancel=False, chat=chat, kind="gen",
                   target=None, region=region, count=count,
                   started=time.time())
    msg = await TG_BOT.send(
        chat, "🧬 <b>GENERATING ACCOUNTS</b>\n🌍 %s\n📦 0 / %d"
             % (esc(region), count), kb([[btn("🛑 CANCEL", "cancel")]]))
    msg_id = (msg or {}).get("message_id")
    last = {"t": 0.0}

    async def progress(stage, done, total, extra):
        now = time.time()
        if now - last["t"] < 4 and done < total:
            return
        last["t"] = now
        if msg_id:
            await status_edit(chat, msg_id,
                              "🧬 <b>GENERATING ACCOUNTS</b>\n🌍 %s\n📦 %d / %d"
                              % (esc(region), done, total),
                              kb([[btn("🛑 CANCEL", "cancel")]]))

    try:
        created = await ENGINE.generate(
            region, count, progress=progress,
            cancelled=lambda: RUNNING.get("cancel", False))
    except Exception as e:
        created = []
        await TG_BOT.send(chat, "❌ <code>%s</code>" % esc(e))
    finally:
        RUNNING.update(active=False, chat=None, kind=None)

    st = ENGINE.pool.stats()
    text = ("✅ <b>ACCOUNTS GENERATED</b>\n"
            "📦 New: <b>%d</b> / %d\n"
            "🧠 Pool total: <b>%d</b>\n"
            "📍 %s\n\n<i>Ye accounts save hain, likes me use honge.</i>"
            % (len(created), count, st["total"],
               ", ".join("%s: %d" % (k, v) for k, v in st["by_region"].items()) or "-"))
    if msg_id:
        await status_edit(chat, msg_id, text, main_menu())
    else:
        await TG_BOT.send(chat, text, main_menu())


async def worker():
    while True:
        job = await QUEUE.get()
        try:
            if job["type"] == "like":
                await run_like_job(job)
            else:
                await run_gen_job(job)
        except Exception as e:
            try:
                await TG_BOT.send(job["chat"], "❌ <code>%s</code>" % esc(e))
            except Exception:
                pass
        finally:
            QUEUE.task_done()


def fmt_secs(s):
    try:
        s = int(s)
    except Exception:
        return "-"
    if s < 60:
        return "%ds" % s
    return "%dm %ds" % (s // 60, s % 60)


def quota_line(chat):
    if CRED.is_admin(chat):
        return "👑 Admin: <b>unlimited</b> likes"
    return ("🎁 Free baaki: <b>%d/%d</b>\n💳 Credits: <b>%d</b>"
            % (CRED.free_left(chat), int(CFG.get("free_daily", 10)),
               CRED.balance(chat)))


def rates_text():
    lines = []
    for pair in (CFG.get("credit_rates") or []):
        try:
            amt, price = int(pair[0]), int(pair[1])
        except Exception:
            continue
        lines.append("• <b>%d</b> credits = ₹%d" % (amt, price))
    return "\n".join(lines) or "• Admin se rates poochein"


def buy_text(chat=None):
    contact = str(CFG.get("admin_contact") or "admin")
    link = str(CFG.get("admin_link") or "")
    buy_line = ('<a href="%s">%s</a>' % (esc(link), esc(contact))
                if link else esc(contact))
    if chat is not None and CRED.is_admin(chat):
        head = ("🆔 Aapka chat ID: <code>%s</code>\n"
                "👑 Admin — <b>unlimited likes</b>\n"
                "💳 Credits: <b>%d</b>\n\n"
                % (esc(chat), CRED.balance(chat)))
    elif chat is not None:
        head = ("🆔 Aapka chat ID: <code>%s</code>\n"
                "🎁 Free baaki: <b>%d/%d</b>\n💳 Credits: <b>%d</b>\n\n"
                % (esc(chat), CRED.free_left(chat),
                   int(CFG.get("free_daily", 10)),
                   CRED.balance(chat)))
    else:
        head = ""
    return (
        "💳 <b>CREDITS / LIKES</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "%s"
        "🎁 Free: <b>%d likes / din</b>\n"
        "💳 Uske baad: <b>1 like = 1 credit</b>\n\n"
        "📦 <b>Rates</b>\n%s\n\n"
        "🛒 Buy: %s\n"
        "Apna <b>chat ID</b> admin ko bhejein — credits add ho jayenge."
        % (head, int(CFG.get("free_daily", 10)), rates_text(), buy_line)
    )


def is_admin(chat):
    admins = CFG.get("admin_ids") or []
    return (not admins) or (chat in admins)


async def add_account(chat, parts):
    if not is_admin(chat):
        await TG_BOT.send(chat, "🔒 Sirf admin account add kar sakta hai.")
        return
    if len(parts) < 3:
        await TG_BOT.send(
            chat,
            "➕ <b>ACCOUNT ADD</b>\n"
            "Format:\n<code>/add UID PASSWORD [REGION]</code>\n"
            "Example:\n<code>/add 1234567890 ABC123 IND</code>")
        return
    uid, password = parts[1].strip(), parts[2].strip()
    region = (parts[3].strip().upper() if len(parts) > 3
              else CFG.get("default_region", "IND"))
    if not uid.isdigit():
        await TG_BOT.send(chat, "❌ UID sirf numbers me ho.")
        return
    if region not in REGIONS:
        await TG_BOT.send(chat, "❌ Region: " + ", ".join(REGIONS))
        return
    item = ENGINE.pool.add({
        "uid": uid, "password": password, "region": region,
        "name": "RAUFZEN_" + uid[-4:], "level": 21,
    })
    if not item:
        await TG_BOT.send(chat, "❌ Account add nahi hua.")
        return
    await TG_BOT.send(
        chat,
        "✅ <b>ACCOUNT ADDED</b>\n"
        "🆔 <code>%s</code>\n🌍 %s\n"
        "🧠 Pool: %d accounts"
        % (esc(uid), esc(region), ENGINE.pool.stats()["total"]),
        main_menu())


async def remove_account(chat, parts):
    if not is_admin(chat):
        await TG_BOT.send(chat, "🔒 Sirf admin account remove kar sakta hai.")
        return
    if len(parts) < 2 or not parts[1].isdigit():
        await TG_BOT.send(chat, "Format: <code>/remove UID</code>")
        return
    n = ENGINE.pool.remove(parts[1])
    await TG_BOT.send(chat, ("✅ 1 account removed." if n
                             else "❌ Ye UID pool me nahi hai."),
                      main_menu())


async def check_target(chat, parts):
    if len(parts) < 2 or not parts[1].isdigit():
        await TG_BOT.send(chat, "Format: <code>/check UID</code>")
        return
    uid = parts[1]
    session = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(ssl=False),
        timeout=aiohttp.ClientTimeout(total=50))
    info = None
    found_region = None
    try:
        # 1) saved accounts
        for acc in ENGINE.pool.live_accounts()[:4]:
            info = await fetch_profile(session, acc, uid,
                                       acc.get("region") or "IND",
                                       ENGINE.pool)
            if info:
                found_region = acc.get("region") or "IND"
                break
        # 2) public tokens (also detects the target's region)
        if not info:
            for region in ("IND", "BD", "PK", "ME", "NA"):
                try:
                    await ENGINE.public.ensure(region)
                except Exception:
                    continue
                for tok in ENGINE.public.available(region, set()):
                    info = await fetch_profile(session, tok, uid, region,
                                               ENGINE.pool)
                    if info:
                        found_region = region
                        break
                if info:
                    break
    finally:
        await session.close()
    if not info:
        await TG_BOT.send(chat, "❌ Profile nahi mili (UID check karein).",
                          main_menu())
        return
    lv = int(info.get("level") or 0)
    await TG_BOT.send(
        chat,
        "👤 <b>PLAYER PROFILE</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🆔 <code>%s</code>\n"
        "🏷 %s\n"
        "🌍 Region: <b>%s</b>\n"
        "⭐ Level: <b>%s</b>\n"
        "❤️ Likes: <b>%s</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "%s"
        % (esc(uid), esc(info.get("nickname") or "-"),
           esc(found_region or "-"),
           esc(info.get("level") or "-"), esc(info.get("likes") or 0),
           ("✅ Is region ka free level-8+ pool ready hai — /like karein."
            if ENGINE.public.level_ok(found_region) is True and
            ENGINE.public.alive(found_region) else
            "⚠️ Is region ke liye free level-8+ sender nahi mile. "
            "IND ke liye level 8+ account <code>/add</code> karein.")),
        main_menu())


# ------------------------------------------------------------------ commands
async def show_accounts(chat):
    st = ENGINE.pool.stats()
    pub = ENGINE.public.stats()
    rows = "\n".join("• %s: <b>%d</b>" % (esc(k), v)
                     for k, v in sorted(st["by_region"].items())) or "• -"
    pubrows = "\n".join("• %s: <b>%d</b> tokens" % (esc(k), v)
                        for k, v in sorted((pub.get("tokens") or {}).items())) or "• -"
    credrows = "\n".join("• %s: <b>%d</b> accounts" % (esc(k), v)
                         for k, v in sorted((pub.get("accounts") or {}).items())) or "• -"
    high = sum(1 for a in ENGINE.pool.live_accounts()
               if int(a.get("level") or 0) >= 8)
    _api = CFG.get("like_api") or {}
    api_line = ("🔌 Like API: <b>%s</b> (enabled)"
                % ", ".join(_api.get("regions") or [])) if _api.get("enabled") \
               else "🔌 Like API: off"
    await TG_BOT.send(
        chat,
        "👥 <b>LIKE POOL</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🧠 Saved total: <b>%d</b>\n"
        "🔝 Saved level 8+: <b>%d</b>\n"
        "%s\n"
        "🌐 <b>Public level-8+ tokens</b>\n%s\n"
        "🔑 <b>Public level-8+ accounts</b>\n%s\n"
        "📅 Aaj used: <b>%d</b>\n"
        "💀 Dead: <b>%d</b>\n"
        "%s\n"
        "━━━━━━━━━━━━━━━\n"
        "<i>Ek account ek target ko din me 1 like deta hai.</i>"
        % (st["total"], high, rows, pubrows, credrows,
           st["used_today"], st["dead"], api_line),
        main_menu())


def parse_accounts_text(text):
    """Return [(uid, password, region), ...] from JSON or lines."""
    out = []
    text = (text or "").strip()
    if not text:
        return out
    data = None
    try:
        data = json.loads(text)
    except Exception:
        data = None
    if data is not None:
        rows = []
        if isinstance(data, dict):
            rows = data.get("accounts") or data.get("guests") or []
        elif isinstance(data, list):
            rows = data
        if isinstance(rows, list):
            for r in rows:
                if not isinstance(r, dict):
                    continue
                uid = str(r.get("uid") or r.get("account_id") or "").strip()
                pw = str(r.get("password") or r.get("pass") or "").strip()
                reg = str(r.get("region") or "IND").strip().upper()
                if uid.isdigit() and pw:
                    out.append((uid, pw, reg))
        return out
    # plain text: uid|password|region  /  uid password region  /  uid,password,region
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p for p in line.replace(",", "|").replace(" ", "|").split("|") if p]
        if len(parts) < 2:
            continue
        uid, pw = parts[0].strip(), parts[1].strip()
        reg = (parts[2].strip().upper() if len(parts) > 2 else "IND")
        if uid.isdigit() and pw:
            out.append((uid, pw, reg))
    return out


async def import_document(chat, doc):
    if not is_admin(chat):
        await TG_BOT.send(chat, "🔒 Sirf admin accounts import kar sakta hai.")
        return
    name = str(doc.get("file_name") or "accounts")
    if not name.lower().endswith((".json", ".txt", ".csv")):
        await TG_BOT.send(chat, "❌ Sirf .json / .txt / .csv file bhejein.")
        return
    if int(doc.get("file_size") or 0) > 5 * 1024 * 1024:
        await TG_BOT.send(chat, "❌ File 5MB se choti honi chahiye.")
        return
    fi = await TG_BOT.call("getFile", file_id=doc.get("file_id"))
    path = (fi or {}).get("file_path")
    if not path:
        await TG_BOT.send(chat, "❌ File download nahi hui.")
        return
    url = "https://api.telegram.org/file/bot%s/%s" % (TG_BOT.token, path)
    try:
        async with TG_BOT.session.get(url) as r:
            raw = await r.read()
    except Exception as e:
        await TG_BOT.send(chat, "❌ Download error: <code>%s</code>" % esc(e))
        return
    rows = parse_accounts_text(raw.decode("utf-8", "ignore"))
    added = 0
    regions = {}
    for uid, pw, reg in rows:
        if reg not in REGIONS:
            reg = "IND"
        item = ENGINE.pool.add({
            "uid": uid, "password": pw, "region": reg,
            "name": "RAUFZEN_" + uid[-4:], "level": 21,
        })
        if item:
            added += 1
            regions[reg] = regions.get(reg, 0) + 1
    await TG_BOT.send(
        chat,
        "📥 <b>ACCOUNTS IMPORT</b>\n"
        "✅ Added: <b>%d</b>\n"
        "📄 Rows: %d\n"
        "%s\n"
        "🧠 Pool: <b>%d</b>"
        % (added, len(rows),
           ", ".join("%s: %d" % (k, v) for k, v in sorted(regions.items())) or "-",
           ENGINE.pool.stats()["total"]),
        main_menu())


async def show_status(chat):
    if not RUNNING["active"]:
        q = QUEUE.qsize()
        await TG_BOT.send(
            chat,
            "📊 <b>STATUS</b>\n\n✅ Koi job nahi chal rahi.\n"
            "🕐 Queue: %d\n🧠 Pool: %d accounts"
            % (q, ENGINE.pool.stats()["total"]), main_menu())
        return
    elapsed = fmt_secs(time.time() - RUNNING["started"])
    await TG_BOT.send(
        chat,
        "📊 <b>JOB RUNNING</b>\n"
        "🔧 Type: <b>%s</b>\n"
        "🎯 %s\n🌍 %s\n❤️ %d\n⏱ %s"
        % (esc(RUNNING["kind"]), esc(RUNNING["target"] or "-"),
           esc(RUNNING["region"] or "-"), RUNNING["count"], elapsed),
        kb([[btn("🛑 CANCEL", "cancel")]]))


async def show_help(chat):
    await TG_BOT.send(
        chat,
        "❓ <b>HELP</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "❤️ <b>/like</b> — naya like job\n"
        "👥 <b>/accounts</b> — saved accounts\n"
        "➕ <b>/add</b> — account add (UID password region)\n"
        "📥 <b>File bhejein</b> — bulk import (.json/.txt/.csv)\n"
        "➖ <b>/remove</b> — account remove (UID)\n"
        "🔍 <b>/check</b> — profile + likes dekhein (UID)\n"
        "📊 <b>/status</b> — job status\n"
        "🛑 <b>/cancel</b> — job cancel\n"
        "💳 <b>/credits</b> — balance + rates\n"
        "🛒 <b>/buy</b> — credits kharidne ka tareeqa\n"
        "👑 <b>/credit CHAT_ID AMOUNT</b> — credits add (admin)\n"
        "🧬 <b>/gen 50</b> — accounts pre-generate (admin)\n"
        "🔄 <b>/refresh</b> — JWT tokens refresh (admin)\n"
        "🚦 Spam protection: 8 msg / 10 sec (warn → 60s block)\n"
        "━━━━━━━━━━━━━━━\n"
        "📌 <b>Kaise kaam karta hai:</b>\n"
        "1. UID + region + likes (max 200) dein\n"
        "2. Bot level-8+ sender pool se likes bhejta hai\n"
        "3. Har account 1 like deta hai (1 target / din)\n"
        "4. Pool accounts save ho jate hain, kal dobara use honge\n"
        "━━━━━━━━━━━━━━━\n"
        "🌍 <b>BD</b> — free public pool available (real counted likes)\n"
        "🇮🇳 <b>IND</b> — level 8+ account chahiye (<code>/add</code>)\n"
        "━━━━━━━━━━━━━━━\n"
        "👑 <b>CREATE BY RAUFZEN</b>\n"
        "📩 t.me/buildwithrauf",
        main_menu())


async def handle_message(msg):
    chat = msg["chat"]["id"]
    ok, notice = rl_check(chat)
    if not ok:
        if notice:
            await TG_BOT.send(chat, notice)
        return
    who = (msg.get("from") or {})
    print("[CHAT] %s @%s %s" % (chat, who.get("username") or "",
                               (who.get("first_name") or "")), flush=True)
    if msg.get("document"):
        await import_document(chat, msg["document"])
        return
    text = (msg.get("text") or "").strip()
    if not text:
        return
    st = STATE.get(chat, {})
    parts = text.split()
    cmd = parts[0].lower().split("@")[0]

    if cmd == "/start":
        await TG_BOT.send(
            chat,
            brand() + "\n"
            "━━━━━━━━━━━━━━━\n"
            "🎯 <b>UID dein</b> → likes choose karein → baqi bot karega\n"
            "🧠 Level-8+ sender pool auto manage hota hai\n"
            "━━━━━━━━━━━━━━━\n"
            "🎁 <b>Free: 10 likes / din</b>\n"
            "💳 Uske baad: <b>1 like = 1 credit</b>\n"
            "🛒 Credits buy: <b>@Rauf02</b> · t.me/Rauf02\n"
            "━━━━━━━━━━━━━━━\n"
            "🌍 <b>IND · BD · PK · ME · ID · TH · VN · SG · US · GB</b>\n"
            "⚠️ <i>FF sirf level-8+ senders ki likes count karta hai.</i>\n"
            "━━━━━━━━━━━━━━━\n"
            "👑 <b>CREATE BY RAUFZEN</b> · t.me/buildwithrauf",
            main_menu())
        return

    if cmd == "/like":
        uid = parts[1] if len(parts) > 1 else None
        if uid and not uid.isdigit():
            await TG_BOT.send(chat, "❌ UID sirf numbers me ho.")
            return
        await start_like_flow(chat, uid)
        return

    if cmd == "/accounts":
        await show_accounts(chat)
        return

    if cmd == "/add":
        await add_account(chat, parts)
        return

    if cmd == "/remove":
        await remove_account(chat, parts)
        return

    if cmd == "/check":
        await check_target(chat, parts)
        return

    if cmd == "/status":
        await show_status(chat)
        return

    if cmd == "/cancel":
        if RUNNING["active"]:
            RUNNING["cancel"] = True
            await TG_BOT.send(chat, "🛑 Cancel request bhej di. Current likes finish hone ke baad rukega.")
        else:
            await TG_BOT.send(chat, "✅ Koi job nahi chal rahi.")
        return

    if cmd == "/refresh":
        admins = CFG.get("admin_ids") or []
        if admins and chat not in admins:
            await TG_BOT.send(chat, "🔒 Sirf admin /refresh use kar sakta hai.")
            return
        accs = [a for a in ENGINE.pool.live_accounts()][:30]
        if not accs:
            await TG_BOT.send(chat, "ℹ️ Koi saved account nahi hai refresh ke liye.")
            return
        note = await TG_BOT.send(
            chat, "🔄 <b>JWT REFRESH</b>\n%d accounts ke naye token le raha hoon..."
            % len(accs))
        loop = asyncio.get_running_loop()
        ok = fail = 0
        for a in accs:
            rec = await loop.run_in_executor(
                None, login_existing, str(a["uid"]),
                a.get("password"), a.get("region") or "IND")
            if rec and rec.get("jwt_token"):
                a.update(rec)
                a["fails"] = 0
                ok += 1
            else:
                fail += 1
                a["fails"] = int(a.get("fails") or 0) + 1
                if a["fails"] >= 3:
                    a["dead"] = True
        ENGINE.pool.save_accounts()
        # public cred accounts: next use par khud naya token le lega
        cleared = 0
        for d in (ENGINE.public.creds or {}).values():
            for c in d.get("accounts") or []:
                if c.get("jwt_token"):
                    c["jwt_token"] = ""
                    c["server_url"] = ""
                    c["token_time"] = 0
                    cleared += 1
        try:
            ENGINE.public.save()
        except Exception:
            pass
        text = ("✅ <b>REFRESH DONE</b>\n"
                "━━━━━━━━━━━━━━━\n"
                "🔁 Refreshed: <b>%d</b>\n"
                "⚠️ Failed: <b>%d</b>\n"
                "🔑 Cred tokens reset: <b>%d</b>\n"
                "<i>Fail wale accounts agli baar dobara try honge.</i>"
                % (ok, fail, cleared))
        mid = (note or {}).get("message_id")
        if mid:
            await status_edit(chat, mid, text, main_menu())
        else:
            await TG_BOT.send(chat, text, main_menu())
        return

    if cmd == "/gen":
        admins = CFG.get("admin_ids") or []
        if admins and chat not in admins:
            await TG_BOT.send(chat, "🔒 Sirf admin /gen use kar sakta hai.")
            return
        n = 20
        region = CFG.get("default_region", "IND")
        if len(parts) > 1 and parts[1].isdigit():
            n = max(1, min(100, int(parts[1])))
        if len(parts) > 2 and parts[2].upper() in REGIONS:
            region = parts[2].upper()
        await QUEUE.put({"type": "gen", "chat": chat, "region": region, "count": n})
        await TG_BOT.send(chat, "🧬 Queue me: <b>%d</b> accounts (%s)" % (n, esc(region)))
        return

    if cmd in ("/credits", "/balance", "/buy", "/credit", "/addcredit"):
        buyish = cmd in ("/credits", "/balance", "/buy")
        if not CRED.is_admin(chat):
            if buyish:
                await TG_BOT.send(chat, buy_text(chat), main_menu())
            else:
                await TG_BOT.send(chat, "🔒 Sirf admin credits de sakta hai.")
            return
        if len(parts) == 2 and parts[1].isdigit():
            tid = parts[1]
            await TG_BOT.send(
                chat,
                "👤 Chat ID: <code>%s</code>\n"
                "💳 Balance: <b>%d</b> credits\n"
                "🎁 Free baaki: <b>%d/%d</b>"
                % (esc(tid), CRED.balance(tid), CRED.free_left(tid),
                   int(CFG.get("free_daily", 10))))
            return
        if len(parts) < 3:
            if buyish:
                await TG_BOT.send(chat, buy_text(chat), main_menu())
                return
            hist = (CRED.data.get("history") or [])[-5:]
            hrows = "\n".join(
                "• <code>%s</code> → %+d" % (esc(h.get("chat")), int(h.get("amount") or 0))
                for h in reversed(hist)) or "• abhi koi nahi"
            await TG_BOT.send(
                chat,
                "👑 Aap admin hain — <b>unlimited</b> likes\n\n"
                "Credit dene ka format:\n<code>/credit CHAT_ID AMOUNT</code>\n"
                "e.g. <code>/credit 123456789 100</code>\n\n"
                "🔍 Balance check: <code>/credit CHAT_ID</code>\n\n"
                "🕘 <b>Recent credits</b>\n%s"
                % hrows)
            return
        tid, amt = parts[1], parts[2]
        if not tid.isdigit() or not amt.lstrip("-").isdigit():
            await TG_BOT.send(chat, "❌ Format: <code>/credit 123456789 100</code>")
            return
        new = CRED.add(tid, int(amt))
        await TG_BOT.send(
            chat,
            "✅ <code>%s</code> → <b>%+d</b> credits\n💳 New balance: <b>%d</b>"
            % (esc(tid), int(amt), new))
        try:
            await TG_BOT.send(
                int(tid),
                "🎉 Aapko <b>%+d</b> credits mile!\n💳 Balance: <b>%d</b>\n"
                "❤️ Ab /like se aur likes le sakte hain."
                % (int(amt), new))
        except Exception:
            pass
        return

    if cmd == "/help":
        await show_help(chat)
        return

    # wizard text input
    if st.get("step") == "uid":
        if not text.isdigit() or len(text) < 4:
            await TG_BOT.send(chat, "❌ Sahi UID bhejein (sirf numbers).")
            return
        st.update(step="region", uid=text)
        STATE[chat] = st
        await ask_region(chat)
        return

    if st.get("step") == "count_custom":
        if not text.isdigit():
            await TG_BOT.send(chat, "❌ Number bhejein (1 - 200).")
            return
        n = max(1, min(int(CFG.get("max_likes", 200)), int(text)))
        st.update(step="confirm", count=n)
        STATE[chat] = st
        await TG_BOT.send(chat, confirm_text(st, chat),
                          kb([[btn("🚀 START LIKES", "go")],
                              [btn("✏️ Count badlein", "cnt:custom"),
                               btn("⬅️ Cancel", "m:menu")]]))
        return

    await TG_BOT.send(chat, "🤖 /start dabayein ya menu use karein.", main_menu())


async def handle_callback(cb):
    chat = cb["message"]["chat"]["id"]
    msg_id = cb["message"]["message_id"]
    data = cb.get("data") or ""
    # toast = turant feedback ki button dab gaya
    toast = {"m:menu": "🏠 Menu", "m:like": "❤️ Like profile",
             "m:acc": "👥 Accounts", "m:status": "📊 Status",
             "m:credits": "💳 Credits", "m:help": "❓ Help",
             "go": "🚀 Starting...", "cancel": "🛑 Cancel"}.get(data)
    if not toast and data.startswith("reg:"):
        toast = "🌍 " + data.split(":", 1)[1]
    elif not toast and data.startswith("cnt:"):
        toast = "❤️ " + data.split(":", 1)[1]
    await TG_BOT.answer_cb(cb["id"], toast)
    ok, notice = rl_check(chat)
    if not ok:
        if notice:
            await TG_BOT.send(chat, notice)
        return
    print("[CB] %s %s" % (chat, data), flush=True)
    try:
        await _handle_cb(chat, msg_id, data)
    except Exception as e:
        print("[CB-ERR] %s %s: %r" % (chat, data, e), flush=True)
        STATE.pop(chat, None)
        await TG_BOT.send(
            chat,
            "⚠️ <b>Kuch masla hua</b> — purana button tha shayad.\n"
            "Dobara /start dabayein aur naye buttons use karein.",
            main_menu())


async def _handle_cb(chat, msg_id, data):
    st = STATE.get(chat, {})

    if data == "m:menu":
        STATE.pop(chat, None)
        await status_edit(
            chat, msg_id,
            brand() + "\n"
            "━━━━━━━━━━━━━━━\n"
            "🏠 <b>MAIN MENU</b> — kya karna hai? 👇",
            main_menu())
        return

    if data == "m:like":
        await status_edit(
            chat, msg_id,
            "❤️ <b>LIKE PROFILE</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "👤 Player UID bhejein <i>(sirf numbers)</i>:")
        STATE[chat] = {"step": "uid"}
        return

    if data == "m:acc":
        await show_accounts(chat)
        return

    if data == "m:status":
        await show_status(chat)
        return

    if data == "m:credits":
        await status_edit(chat, msg_id, buy_text(chat), main_menu())
        return

    if data == "m:help":
        await show_help(chat)
        return

    if data.startswith("reg:"):
        region = data.split(":", 1)[1]
        if region not in REGIONS:
            return
        if not st.get("uid"):
            await TG_BOT.send(
                chat, "❌ Ye purana button hai. Pehle <b>/like</b> se UID dein.",
                kb([[btn("❤️ New Like", "m:like")]]))
            return
        st.update(step="count", region=region)
        STATE[chat] = st
        await status_edit(chat, msg_id, "🎯 UID: <code>%s</code>\n🌍 %s selected."
                          % (esc(st.get("uid")), esc(region)))
        await ask_count(chat)
        return

    if data.startswith("cnt:"):
        val = data.split(":", 1)[1]
        if not st.get("uid") or not st.get("region"):
            await TG_BOT.send(
                chat, "❌ Ye purana button hai. Pehle <b>/like</b> se shuru karein.",
                kb([[btn("❤️ New Like", "m:like")]]))
            return
        if val == "custom":
            st["step"] = "count_custom"
            STATE[chat] = st
            await status_edit(chat, msg_id,
                              "✍️ Kitne likes? (1 - %d) number bhejein."
                              % int(CFG.get("max_likes", 200)))
            return
        n = max(1, min(int(CFG.get("max_likes", 200)), int(val)))
        st.update(step="confirm", count=n)
        STATE[chat] = st
        await status_edit(chat, msg_id, confirm_text(st, chat),
                          kb([[btn("🚀 START LIKES", "go")],
                              [btn("✏️ Count badlein", "cnt:custom"),
                               btn("⬅️ Cancel", "m:menu")]]))
        return

    if data == "go":
        if st.get("step") != "confirm" or not st.get("uid") \
                or not st.get("region") or not st.get("count"):
            STATE.pop(chat, None)
            await TG_BOT.send(
                chat, "❌ Session purana ho gaya. Dobara <b>/like</b> se shuru karein.",
                kb([[btn("❤️ New Like", "m:like")]]))
            return
        req = int(st["count"])
        allowed = CRED.allowed(chat)
        if allowed <= 0:
            STATE.pop(chat, None)
            await status_edit(chat, msg_id, buy_text(chat),
                              kb([[btn("💳 RATES / BUY", "m:credits")],
                                  [btn("⬅️ Menu", "m:menu")]]))
            return
        count = min(req, allowed)
        job = {"type": "like", "chat": chat, "target": st["uid"],
               "region": st["region"], "count": count}
        STATE.pop(chat, None)
        await QUEUE.put(job)
        note = ""
        if count < req:
            note = ("\n⚠️ Aapke quota me sirf <b>%d</b> likes the — utne hi bheje "
                    "jayenge.\n💳 Aur likes ke liye credits lein." % count)
        await status_edit(
            chat, msg_id,
            "🚀 <b>JOB QUEUE ME LAG GAYI</b>\n"
            "🎯 UID: <code>%s</code>\n🌍 %s\n❤️ %d likes\n"
            "🕐 Queue: %d%s"
            % (esc(job["target"]), esc(job["region"]), job["count"],
               QUEUE.qsize(), note),
            kb([[btn("📊 STATUS", "m:status")]]))
        return

    if data == "cancel":
        if RUNNING["active"]:
            RUNNING["cancel"] = True
            await TG_BOT.send(chat, "🛑 Cancel request bhej di.")
        else:
            await TG_BOT.send(chat, "✅ Koi job nahi chal rahi.")
        return


# ------------------------------------------------------------------ mainloop
async def poll_loop():
    offset = None
    while True:
        try:
            params = {"timeout": 40, "allowed_updates": ["message", "callback_query"]}
            if offset is not None:
                params["offset"] = offset
            updates = await TG_BOT.call("getUpdates", **params)
            if updates is None:
                await asyncio.sleep(2)
                continue
            for u in updates:
                offset = u["update_id"] + 1
                try:
                    if "message" in u:
                        asyncio.create_task(handle_message(u["message"]))
                    elif "callback_query" in u:
                        asyncio.create_task(handle_callback(u["callback_query"]))
                except Exception:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception:
            await asyncio.sleep(3)


async def ensure_like_api():
    """Check the local LIKE API; start it if it's down."""
    cfg = CFG.get("like_api") or {}
    if not cfg.get("enabled"):
        return
    url = str(cfg.get("url") or "").rstrip("/")
    if not url:
        return
    try:
        async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=5)) as s:
            async with s.get(url + "/") as r:
                if r.status == 200:
                    print("   Like API: online (%s)" % url)
                    return
    except Exception:
        pass
    script = os.path.join(os.path.dirname(BASE), "RAUF_LIKE_API", "start.sh")
    if os.path.exists(script):
        try:
            import subprocess
            subprocess.run(["sh", script], check=False, timeout=40,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print("   Like API: started via %s" % script)
        except Exception as e:
            print("   Like API: start failed (%s)" % e)
    else:
        print("   Like API: offline (start.sh not found)")


async def amain(token):
    global TG_BOT
    TG_BOT = TG(token)
    await TG_BOT.start()
    me = await TG_BOT.call("getMe")
    if not me:
        print("❌ Telegram token invalid / network error. Token check karein.")
        await TG_BOT.close()
        return
    print("🤖 @%s online." % me.get("username"))
    try:
        await TG_BOT.call("setMyCommands", commands=[
            {"command": "like", "description": "Profile like karein"},
            {"command": "accounts", "description": "Saved accounts"},
            {"command": "check", "description": "Profile check"},
            {"command": "credits", "description": "Free quota + credit balance"},
            {"command": "buy", "description": "Credit rates / buy"},
            {"command": "status", "description": "Job status"},
            {"command": "help", "description": "Help"},
        ])
    except Exception:
        pass
    asyncio.create_task(worker())
    print("   Pool:", ENGINE.pool.stats())
    try:
        from health import start_health
        await start_health()
    except Exception as e:
        print("   Health server: skipped (%s)" % e)
    await ensure_like_api()
    try:
        for _r in ("IND", "BD", "PK", "ME", "NA"):
            await ENGINE.public.ensure(_r)
            try:
                await ENGINE.public.ensure_creds(_r)
            except Exception:
                pass
    except Exception:
        pass
    print("   Public pool:", ENGINE.public.stats())
    await poll_loop()


def resolve_token():
    if len(sys.argv) > 1 and ":" in sys.argv[1]:
        return sys.argv[1].strip()
    tok = os.environ.get("TG_BOT_TOKEN", "").strip()
    if tok:
        return tok
    tok = str(CFG.get("token") or "").strip()
    if tok:
        return tok
    return ""


def main():
    token = resolve_token()
    if not token:
        print("=" * 60)
        print(" RAUFZEN LIKE BOT — Telegram token missing")
        print("=" * 60)
        print(" 1) config.json khol kar 'token' me token paste karein")
        print("    OR")
        print(" 2) TG_BOT_TOKEN=123456:ABC python like_bot.py")
        print("    OR")
        print(" 3) python like_bot.py 123456:ABC")
        print("=" * 60)
        return
    if not str(CFG.get("token") or "").strip():
        CFG["token"] = token
        save_cfg(CFG)
    try:
        asyncio.run(amain(token))
    except KeyboardInterrupt:
        print("\nBye.")


if __name__ == "__main__":
    main()
