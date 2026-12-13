"""Public sender pool - community shared Free Fire tokens.

Free Fire only counts a profile like when the sender account is level 8+
(community reports 21+).  Newly generated guest accounts are level 2, so they
are useless for counted likes.  This module pulls public token feeds that
contain ready-made high level accounts and uses them as a free sender pool.

Notes / limits:
  * tokens belong to other people and expire fast (~6h)
  * each token can send 1 like per target per day, and only in its own region
  * feeds are refreshed automatically, expired/dead tokens are dropped
"""
import base64
import json
import os
import threading
import time

import aiohttp

REFRESH_SECS = 30 * 60          # re-download feeds every 30 min
_FEED_BASE = ("https://raw.githubusercontent.com/TSun-FreeFire/"
              "TSun-FreeFire-Storage/main/Spam-api/")

FEEDS = {
    "IND": _FEED_BASE + "token_ind.json",
    "BD": _FEED_BASE + "token_bd.json",
    "PK": _FEED_BASE + "token_pk.json",
    "ME": _FEED_BASE + "token_me.json",
    "NA": _FEED_BASE + "token_na.json",
}

# Extra token feeds per region - all merged together on refresh. The main IND
# feed only carries level-2 guest tokens (FF doesn't count their likes), this
# one has level 8+ IND senders.
EXTRA_FEEDS = {
    "IND": [
        "https://raw.githubusercontent.com/sunilkumarshakya26/"
        "FF-LIKES-TOOL/main/token_ind.json",
    ],
}

# client BP host per region (from the live login response)
SERVERS = {
    "IND": "https://clientbp.freefireind.in",
    "BD": "https://clientbp.ppmainecoonghj.com",
    "PK": "https://clientbp.ppmainecoonghj.com",
    "ME": "https://clientbp.ppmainecoonghj.com",
    "NA": "https://clientbp.ppmainecoonghj.com",
}

# public uid+password lists (accounts that can be re-logged in)
# NOTE: the r-hn file is named token_ind but its accounts are level 20+ BD
# accounts (login returns the global/BD server) - verified 13 Dec 2026.
CRED_FEEDS = {
    "BD": "https://raw.githubusercontent.com/r-hn/ff-likes-api/main/token_ind.json",
}


def jwt_info(token):
    try:
        p = str(token).split(".")[1]
        p += "=" * (-len(p) % 4)
        return json.loads(base64.urlsafe_b64decode(p))
    except Exception:
        return {}


def _atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


class PublicPool:
    def __init__(self, base_dir):
        self.path = os.path.join(base_dir, "public_tokens.json")
        self.creds_path = os.path.join(base_dir, "public_creds.json")
        self.lock = threading.RLock()
        self.data = {}
        self.creds = {}
        self._load()

    # ---------------------------------------------------------------- store
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f) or {}
        except Exception:
            self.data = {}
        try:
            with open(self.creds_path, encoding="utf-8") as f:
                self.creds = json.load(f) or {}
        except Exception:
            self.creds = {}

    def _save(self):
        with self.lock:
            _atomic(self.path, self.data)

    def save(self):
        with self.lock:
            _atomic(self.path, self.data)
            _atomic(self.creds_path, self.creds)

    # -------------------------------------------------------------- refresh
    async def refresh(self, region, force=False):
        region = str(region).upper()
        urls = [u for u in ([FEEDS.get(region)] + EXTRA_FEEDS.get(region, []))
                if u]
        if not urls:
            return 0
        cur = self.data.get(region) or {}
        if (not force) and time.time() - float(cur.get("fetched") or 0) < REFRESH_SECS:
            return len(self.alive(region))
        rows = []
        got_any = False
        timeout = aiohttp.ClientTimeout(total=45)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            for url in urls:
                try:
                    async with s.get(url) as r:
                        raw = await r.text()
                    part = json.loads(raw)
                    got_any = True
                except Exception:
                    continue
                if isinstance(part, dict):
                    part = part.get("tokens") or part.get("accounts") or []
                if isinstance(part, list):
                    rows.extend(part)
        if not got_any:
            return len(self.alive(region))
        now = time.time()
        tokens = []
        seen = set()
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            tok = row.get("token") or row.get("jwt") or row.get("access_token")
            if not tok:
                continue
            info = jwt_info(tok)
            exp = float(info.get("exp") or 0)
            if exp <= now:
                continue
            aid = str(info.get("account_id") or "")
            if not aid or aid in seen:
                continue
            seen.add(aid)
            tokens.append({
                "public": True,
                "uid": "p:" + aid,
                "account_id": aid,
                "jwt_token": tok,
                "server_url": SERVERS[region],
                "region": region,
                "level": int(row.get("level") or 0),
                "exp": int(exp),
                "token_time": now,
                "dead": False,
            })
        with self.lock:
            self.data[region] = {"fetched": now, "tokens": tokens,
                                 "level_ok": cur.get("level_ok")}
            self._save()
        return len(tokens)

    async def ensure(self, region):
        region = str(region).upper()
        if region not in FEEDS:
            return 0
        cur = self.data.get(region) or {}
        if not (cur.get("tokens")):
            return await self.refresh(region)
        if time.time() - float(cur.get("fetched") or 0) > REFRESH_SECS:
            return await self.refresh(region)
        return len(self.alive(region))

    # ---------------------------------------------------------- credentials
    async def ensure_creds(self, region):
        """Fetch public uid+password list (accounts that can re-login)."""
        region = str(region).upper()
        url = CRED_FEEDS.get(region)
        if not url:
            return 0
        cur = self.creds.get(region) or {}
        if cur.get("accounts") and time.time() - float(cur.get("fetched") or 0) < 6 * 3600:
            return len(cur["accounts"])
        try:
            timeout = aiohttp.ClientTimeout(total=45)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get(url) as r:
                    rows = json.loads(await r.text())
        except Exception:
            return len(cur.get("accounts") or [])
        if isinstance(rows, dict):
            rows = rows.get("accounts") or rows.get("tokens") or []
        old = {str(a.get("uid")): a for a in cur.get("accounts") or []}
        accounts = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            uid = str(row.get("uid") or "")
            pw = row.get("password") or ""
            if not uid or not pw:
                continue
            prev = old.get(uid)
            if prev:
                accounts.append(prev)
                continue
            accounts.append({
                "public": True, "cred": True,
                "uid": uid, "password": pw,
                "account_id": "", "region": region,
                "jwt_token": "", "server_url": "", "level": 0,
                "token_time": 0, "dead": False,
            })
        with self.lock:
            self.creds[region] = {"fetched": time.time(), "accounts": accounts}
            self.save()
        return len(accounts)

    def cred_accounts(self, region, used):
        used = set(str(u) for u in (used or ()))
        return [a for a in (self.creds.get(str(region).upper()) or {}).get("accounts") or []
                if not a.get("dead") and str(a.get("uid")) not in used]

    # ---------------------------------------------------------------- query
    def alive(self, region):
        region = str(region).upper()
        now = time.time()
        out = []
        for t in (self.data.get(region) or {}).get("tokens") or []:
            if t.get("dead"):
                continue
            if float(t.get("exp") or 0) <= now:
                continue
            out.append(t)
        return out

    def available(self, region, used):
        used = set(str(u) for u in (used or ()))
        return [t for t in self.alive(region) if str(t.get("uid")) not in used]

    def usable(self, region, used):
        """Available tokens; known low-level senders are dropped."""
        if self.level_ok(region) is False:
            return []
        out = []
        for t in self.available(region, used):
            lv = int(t.get("level") or 0)
            if lv and lv < 8:
                continue
            out.append(t)
        return out

    def mark_dead(self, account):
        aid = str(account.get("account_id") or "")
        region = str(account.get("region") or "").upper()
        with self.lock:
            for t in (self.data.get(region) or {}).get("tokens") or []:
                if str(t.get("account_id")) == aid:
                    t["dead"] = True
            self._save()

    def level_ok(self, region):
        return (self.data.get(str(region).upper()) or {}).get("level_ok")

    def level_stale(self, region):
        d = self.data.get(str(region).upper()) or {}
        return time.time() - float(d.get("level_checked") or 0) > REFRESH_SECS

    def set_level_ok(self, region, ok):
        region = str(region).upper()
        with self.lock:
            d = self.data.setdefault(region, {})
            d["level_ok"] = ok
            d["level_checked"] = time.time()
            self._save()

    def stats(self):
        by = {}
        for region in FEEDS:
            n = len(self.alive(region))
            if n:
                by[region] = n
        creds = {}
        for region in CRED_FEEDS:
            n = len(self.cred_accounts(region, set()))
            if n:
                creds[region] = n
        return {"tokens": by, "accounts": creds}
