# 🚀 Free server par deploy (Render)

Bot long-polling use karta hai, is liye koi domain/webhook zaroori nahi —
bas process chalna chahiye. Render ka **free web service** iske liye kaafi hai
(GitHub login, card ki zaroorat nahi).

> **Important:** Render free service **15 min inactivity** ke baad sleep hoti
> hai. Is repo me `keepalive` GitHub Action hai jo har 10 min `/health` ping
> karta hai — usse bot jagta rehta hai.

---

## Option 1 — Render Blueprint (recommended, 2 minutes)

1. Render account banayein → <https://dashboard.render.com/register>
   (GitHub se sign in karein, card nahi chahiye).
2. **New +** → **Blueprint** → is GitHub repo ko select karein.
3. Render `render.yaml` khud padh lega. Bas **`TG_BOT_TOKEN`** daalein:
   ```
   9290226411:AAF...aapka-token
   ```
4. **Apply** dabayein. Build ~2–3 min lega.
5. Service URL milega (`https://raufzen-like-bot.onrender.com`) — browser me
   khol kar check karein: `{"status":"ok", ...}`.
6. GitHub repo → **Settings → Secrets and variables → Actions → Variables** →
   naya variable `BOT_URL` = aapka Render URL (bina trailing `/`).
   Isse keepalive workflow bot ko sota nahi.

Deploy ke baad Telegram par `/start` karein — bot online hoga.

## Option 2 — Render manual (agar Blueprint na chale)

- **New +** → **Web Service** → repo select karein
- Runtime: **Docker**
- Plan: **Free**
- Health check path: `/health`
- Env vars:

| Key | Value |
|---|---|
| `TG_BOT_TOKEN` | aapka bot token |
| `ADMIN_IDS` | `8964474291` |
| `DEFAULT_REGION` | `BD` |
| `FREE_DAILY` | `10` |
| `LIKE_API_ENABLED` | `0` |
| `ADMIN_CONTACT` | `@Rauf02` |
| `ADMIN_LINK` | `https://t.me/Rauf02` |

## Option 3 — Koyeb (free, card nahi)

<https://app.koyeb.com> → GitHub se sign in → **Create Service** →
**GitHub** → repo → **Dockerfile** → port `8080`, health `/health` →
same env vars. Koyeb free instance bhi idle hone par sleep karti hai, is liye
keepalive workflow yahan bhi kaam karega.

---

## ⚠️ Free hosting ki 3 sachchaiyan

1. **Sleep:** free web services idle hone par soti hain. Keepalive pinger laga
   diya hai, lekin GitHub cron kabhi 5–15 min late ho sakta hai — us waqt bot
   offline rahega. Telegram messages queue me rehte hain, baad me process ho
   jate hain (24h tak).
2. **Data reset:** Render free me persistent disk nahi hoti. Restart/redeploy
   par `credits.json`, `usage.json`, `like_accounts.json` reset ho jate hain.
   Matlab **users ke credits ud sakte hain**. Agar credits business serious
   hai to:
   - Render paid disk ($1–7/month), ya
   - chhota VPS (Oracle/Google free tier — card chahiye), ya
   - abhi ke phone/Termux setup ko hi 24/7 chalayein (data safe rehta hai).
3. **LIKE API:** `RAUF_LIKE_API` (port 5069) Render par saath nahi chalegi.
   Free deploy me bot sirf apne built-in token pool (90 level-30 tokens) use
   karega — BD par ~90 likes/target/day. API chahiye to usse alag VPS par
   chalayein aur `LIKE_API_ENABLED=1`, `LIKE_API_URL=<api-url>` set karein.

---

## Docker se khud chalana (VPS / PC)

```bash
docker build -t raufzen-like-bot .
docker run -d --name like-bot \
  -e TG_BOT_TOKEN="9290226411:AAF..." \
  -e ADMIN_IDS="8964474291" \
  -e DEFAULT_REGION="BD" \
  -e FREE_DAILY="10" \
  -p 8080:8080 \
  --restart unless-stopped \
  raufzen-like-bot
```

Data persist karne ke liye volume + `DATA_DIR` lagayein:

```bash
docker run -d --name like-bot \
  -e TG_BOT_TOKEN="9290226411:AAF..." \
  -e ADMIN_IDS="8964474291" \
  -e DATA_DIR="/data" \
  -v /opt/like-bot-data:/data \
  -p 8080:8080 \
  --restart unless-stopped \
  raufzen-like-bot
```

`DATA_DIR` set karne se `credits.json`, `usage.json`, `like_accounts.json`,
`public_tokens.json` sab usi folder me rehte hain — restart par safe.

---

## Env variables

| Key | Default | Kaam |
|---|---|---|
| `TG_BOT_TOKEN` | — | BotFather token (zaroori) |
| `ADMIN_IDS` | — | comma-separated Telegram IDs, unlimited likes |
| `DEFAULT_REGION` | `BD` | region button default |
| `FREE_DAILY` | `10` | free likes per user per day |
| `MAX_LIKES` | `200` | per job max |
| `CONCURRENCY` | `6` | parallel senders |
| `ADMIN_CONTACT` | `@Rauf02` | buy screen par username |
| `ADMIN_LINK` | `https://t.me/Rauf02` | buy button link |
| `LIKE_API_ENABLED` | `0` | local LIKE API use karein? |
| `LIKE_API_URL` | `http://127.0.0.1:5069` | API base URL |
| `LIKE_API_KEY` | `RAUFZEN` | API key |
| `PORT` | `8080` | health server port |
| `DATA_DIR` | bot folder | state/credits folder (volume) |

---

## Deploy ke baad checklist

- [ ] `https://<service>.onrender.com/health` → `200 {"status":"ok"}`
- [ ] Telegram `/start` → bot reply kare
- [ ] `/credits` → aapka chat ID + admin unlimited dikhe
- [ ] `/credit <id> 10` → user ko notification jaye
- [ ] `BOT_URL` repo variable set ho (keepalive ke liye)
- [ ] `/like` se ek chhota BD test (10 likes)

👑 CREATE BY RAUFZEN · t.me/buildwithrauf
