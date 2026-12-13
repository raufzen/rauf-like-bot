# RAUFZEN LIKE BOT (Telegram)

Free Fire profile-like bot. UID do → bot **level-8+ sender pool** se real (counted)
likes bhejta hai. Ek account ek target ko **din me 1 like** deta hai; agle din wahi
pool dobara use hota hai.

> ✅ **Live test (13 Dec 2026):** BD region par public level-30 token pool se likes
> **31 → 34** aur **34 → 37** count hui. Pipeline confirmed.
>
> ⚠️ **Zaroori FF rule (test se confirmed):** Garena sirf **level 8+** (21+ safest)
> sender accounts ke likes count karta hai. **Level 2 (naye guest) accounts ka like
> count nahi hota** — request 200 OK aati hai lekin target ke likes nahi badhte.
>
> 🌍 **Region reality:** public free feeds me sirf **BD** ke level-30 tokens milte hain.
> IND/PK/ME/NA feeds level-2 spam accounts hain, isliye bot unhe auto-detect karke
> disable kar deta hai (waste likes nahi hoti). IND ke liye apna level-8+ account
> `/add` karna padega. Bot `/check UID` se target ka region bhi bata deta hai.
>
> **Auto-leveling note:** fake match client level 2 → 8 nahi kar sakta (128+ match
> joins ke baad bhi exp 48). Garena EXP sirf real match end par deta hai.

> 🚀 **Free server deploy (Render):** dekhein [`DEPLOY.md`](DEPLOY.md) —
> Dockerfile + `render.yaml` + health endpoint + keepalive workflow ready hain.

---

## Features

- Telegram bot — koi app/panel nahi, sirf chat se control.
- UID → region → likes (max **200**) → confirm → job.
- **Dual engine:** local LIKE API (uid+password accounts) + built-in token pool dono.
- **Public level-8+ pool:** BD ke ready-made level-30 accounts auto-fetch + rotate.
- Level-2 feeds auto-blocked (feed ka level sample check hota hai).
- Per-account per-target per-day tracking (`usage.json` + `public_tokens.json`).
- **Credits system:** 10 free likes/day, uske baad 1 like = 1 credit (admin unlimited).
- Live progress + cancel.
- `/add` se apne high-level accounts import karein (kisi bhi region).
- `/check` se target ka nickname / level / likes / region dekhein.
- Multi-region: IND, PK, BD, ME, ID, TH, VN, SG, US, GB.

## Credits system (free + paid)

Har user ko **roz 10 free likes** milte hain. Uske baad **1 like = 1 credit**.
Admin (owner) ko unlimited likes hain aur wo kisi bhi chat ID ko credits de sakta hai.

| Cheez | Value |
|---|---|
| Free daily likes | **10** (`free_daily`) |
| Paid rate | **1 like = 1 credit** |
| Credits rates | 100 = ₹40 · 500 = ₹180 · 1000 = ₹320 (`credit_rates`) |
| Buy contact | **@Rauf02** (`admin_contact` / `admin_link`) |
| Admin | chat ID **8964474291** (`admin_ids`) — unlimited |

Commands:

- `/credits` — free quota + credit balance + rates
- `/buy` — rates + admin ka username/link
- `/credit CHAT_ID AMOUNT` — **sirf admin**; kisi bhi chat ID ko credits
- `/credit` (bina args) — format + recent credits
- `/credit CHAT_ID` — kisi ka bhi balance dekhein

Likes sirf **delivered** count par charge hoti hain (job fail/cancel par kuch
nahi katta). Free quota pehle use hota hai, phir credits. Balance
`credits.json` me save hota hai.

Bot jab kisi user ka quota khatam ho jaye to use rates screen + admin link
dikhata hai.

## Dual engine (bot + LIKE API)

Bot do engine ek saath use karta hai:

1. **LIKE API** (`../RAUF_LIKE_API`, port 5069) — 100 level-20+ uid+password
   accounts. Before/after khud verify karta hai.
2. **Built-in token pool** — 90 level-30 tokens + saved high-level accounts.

BD job me pehle API chalti hai (API ke accounts use hote hain), phir bachi
likes built-in tokens se jati hain — is liye same account dobara use nahi hota.

Live combined test: API **+87** + bot **+33** = **+120 counted likes** ek job me.

`config.json`:

```json
"like_api": {
  "enabled": true,
  "url": "http://127.0.0.1:5069",
  "key": "RAUFZEN",
  "regions": ["BD"],
  "timeout": 180
}
```

Bot start hote waqt API band ho to khud `RAUF_LIKE_API/start.sh` se start kar deta hai.
API down ho to bot chup-chaap apne built-in pool se likes bhej deta hai.

## Install (Termux / Linux)

```bash
pkg install python -y        # Termux
pip install -r requirements.txt
cp config.example.json config.json
```

`config.json` me token daalein:

```json
{
  "token": "123456:ABC...",
  "admin_ids": [8964474291],
  "default_region": "BD",
  "max_likes": 200,
  "free_daily": 10,
  "credit_rates": [[100, 40], [500, 180], [1000, 320]],
  "admin_contact": "@Rauf02",
  "admin_link": "https://t.me/Rauf02",
  "concurrency": 6,
  "gen_workers": 3
}
```

Token [@BotFather](https://t.me/BotFather) se `/newbot` karke milega.
`admin_ids` me owner ki Telegram numeric ID hoti hai — admin ko unlimited likes
milte hain aur wo `/credit CHAT_ID AMOUNT` se kisi ko bhi credits de sakta hai.

## Run

```bash
python like_bot.py
# ya token direct:
python like_bot.py 123456:ABC...
# ya:
TG_BOT_TOKEN=123456:ABC... python like_bot.py
```

## Commands

| Command | Kaam |
|---|---|
| `/credits` | Free quota + credits + rates |
| `/buy` | Credits kharidne ka tareeqa (@Rauf02) |
| `/credit ID AMT` | Credits add (sirf admin) |
| `/credit ID` | Us user ka balance (sirf admin) |

Har user ko `/credits` screen par apna **chat ID** dikhta hai — wahi ID
admin ko bhejni hoti hai.
| `/start` | Main menu |
| `/like` | Naya like job (UID → region → count) |
| `/like 1234567890` | UID ke saath direct |
| `/accounts` | Saved pool + public level-8+ tokens (region-wise) |
| `/add UID PASSWORD [REGION]` | Apna high-level account add |
| `/remove UID` | Account remove |
| `/check UID` | Target profile + likes + region |
| `/status` | Running job |
| `/cancel` | Job cancel |
| `/gen 50 [REGION]` | Accounts pre-generate (admin, level 2 — sirf testing) |
| `/help` | Help |

## Like job flow

1. `/like` → target UID bhejein.
2. Region choose karein.
3. Count choose karein (50/100/150/200/custom).
4. Confirm → bot:
   - pool me available accounts dekhta hai,
   - kam ho to naye accounts generate karta hai (RAUFZEN prefix),
   - har account se 1 like bhejta hai,
   - accounts + usage save karta hai.
5. Agle din wahi accounts dobara like kar sakte hain (naye generate nahi honge).

## Files

| File | Kaam |
|---|---|
| `like_bot.py` | Telegram interface + job queue |
| `like_engine.py` | Account pool, daily usage, login, LikeProfile |
| `guest_generator.py` | Guest account generator (GOP fallback fixed) |
| `auto_deps.py` | Missing module fallback |
| `accounts.json` | Saved accounts (auto) |
| `usage.json` | Daily per-target usage (auto) |
| `config.json` | Token + settings |

## Notes

- Ek account ek target ko 24h me sirf 1 like de sakta hai (bot isi ko enforce karta hai).
- `LikeProfile` HTTP 200 + **khali body** = Garena ne like ignore kiya (level low /
  limit / already liked). Success par body me like-count protobuf aata hai.
- Max likes per target per 24h: ~100–200 (level/region par depend karta hai).
- Token leak na karein; `config.json` private rakhein.
- Free Fire ke terms follow karna user ki zimmedari hai.

---

👑 **CREATE BY RAUFZEN** · [t.me/buildwithrauf](https://t.me/buildwithrauf)
