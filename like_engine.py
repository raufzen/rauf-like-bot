"""RAUFZEN LIKE BOT - core engine.

Free Fire profile likes:
  * accounts (guest) are generated on demand with RAUFZEN branding
  * accounts are saved in accounts.json and reused (1 like per account per target
    per day -> next day wahi accounts dobara like kar sakte hain)
  * LikeProfile request: AES-CBC(protobuf{uid,region}) -> POST <server>/LikeProfile

No Telegram code here - see like_bot.py.
"""
import asyncio
import functools
import json
import os
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import aiohttp
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from guest_generator import (
    AccountGenerator, Config, DEVICES, GarenaClient, REGIONAL_IPS,
    build_login_and_data_payloads, fetch_version_config,
)
from public_pool import PublicPool

# Garena like crypto constants
MAIN_KEY = b"Yg&tc%DEuh6%Zc^8"
MAIN_IV = b"6oyZDr22E3ychjM%"
DEFAULT_RELEASE = "OB55"

UA = ("Dalvik/2.1.0 (Linux; U; Android 13; Redmi Note 12 Pro "
      "Build/TP1A.220624.014)")


# ----------------------------------------------------------------- protobuf
def _varint(n):
    out = bytearray()
    n = int(n)
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _f_varint(field, value):
    return _varint((field << 3) | 0) + _varint(value)


def _f_str(field, value):
    data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    return _varint((field << 3) | 2) + _varint(len(data)) + data


def _encrypt(plain):
    return AES.new(MAIN_KEY, AES.MODE_CBC, MAIN_IV).encrypt(pad(plain, 16))


def make_like_payload(uid, region):
    return _encrypt(_f_varint(1, int(uid)) + _f_str(2, str(region).upper()))


def make_show_payload(uid):
    # uid_generator { saturn_ = 1; garena = 2 }
    return _encrypt(_f_varint(1, int(uid)) + _f_varint(2, 1))


def _read_varint(buf, i):
    shift = 0
    val = 0
    while i < len(buf):
        c = buf[i]
        i += 1
        val |= (c & 0x7F) << shift
        if not (c & 0x80):
            return val, i
        shift += 7
        if shift > 63:
            break
    return None, i


def _fields(buf):
    i = 0
    while i < len(buf):
        tag, i = _read_varint(buf, i)
        if tag is None:
            return
        fn, wt = tag >> 3, tag & 7
        if wt == 0:
            val, i = _read_varint(buf, i)
            if val is None:
                return
            yield fn, wt, val
        elif wt == 2:
            ln, i = _read_varint(buf, i)
            if ln is None or i + ln > len(buf):
                return
            yield fn, wt, buf[i:i + ln]
            i += ln
        elif wt == 1:
            yield fn, wt, buf[i:i + 8]
            i += 8
        elif wt == 5:
            yield fn, wt, buf[i:i + 4]
            i += 4
        else:
            return


def parse_profile(resp):
    """Best-effort GetPlayerPersonalShow parser.

    AccountPersonalShowInfo.basic_info (1) = AccountInfoBasic:
      account_id (1), nickname (3), level (6), exp (7), liked (21)
    """
    info = {"uid": None, "nickname": None, "level": None, "exp": None,
            "likes": None}
    for fn, wt, val in _fields(resp):
        if fn == 1 and wt == 2:
            for f2, w2, v2 in _fields(val):
                if f2 == 1 and w2 == 0 and info["uid"] is None:
                    info["uid"] = v2
                elif f2 == 3 and w2 == 2 and info["nickname"] is None:
                    info["nickname"] = v2.decode("utf-8", "replace")
                elif f2 == 6 and w2 == 0 and info["level"] is None:
                    info["level"] = v2
                elif f2 == 7 and w2 == 0 and info["exp"] is None:
                    info["exp"] = v2
                elif f2 == 21 and w2 == 0 and info["likes"] is None:
                    info["likes"] = v2
    if info["likes"] is None:
        for fn, wt, val in _fields(resp):
            if fn == 21 and wt == 0:
                info["likes"] = val
                break
    return info


# ----------------------------------------------------------------- headers
def like_headers(jwt):
    return {
        "User-Agent": UA,
        "Connection": "Keep-Alive",
        "Accept-Encoding": "gzip",
        "Content-Type": "application/octet-stream",
        "Expect": "100-continue",
        "Authorization": "Bearer " + str(jwt),
        "X-Unity-Version": "2018.4.11f1",
        "X-GA": "v1 1",
        "ReleaseVersion": DEFAULT_RELEASE,
    }


def _gd(rj, key):
    if not rj:
        return None
    v = rj.get(str(key))
    if isinstance(v, dict) and "data" in v:
        return v["data"]
    if key in rj and not isinstance(rj[key], dict):
        return rj[key]
    if isinstance(v, dict):
        return v.get("data")
    return None


# ----------------------------------------------------------------- re-login
def login_existing(uid, password, region):
    """Fresh JWT + server_url for a saved guest account."""
    try:
        region = str(region or "IND").upper()
        api = GarenaClient()
        release_v, game_version, login_url, gop_url, app_version = \
            fetch_version_config(region, api.session)
        tok = api.grant_token(int(uid), str(password), gop_url, app_version)
        if not tok:
            return None
        open_id = tok["open_id"]
        access_token = tok["access_token"]
        platform = tok.get("platform", 4)
        lang = Config.REGION_LANG.get(region, "en")
        client_ip = random.choice(REGIONAL_IPS.get(region, REGIONAL_IPS["BD"]))
        device_id = "Google|" + str(uuid.uuid4())
        dev = random.choice(DEVICES)
        dev_prof = {"model": dev[0], "system_software": dev[1],
                    "gpu_renderer": dev[2], "gpu_version": dev[3]}
        mp, _lp = build_login_and_data_payloads(
            access_token, open_id, platform, game_version, lang, region,
            client_ip, device_id=device_id, device_profile=dev_prof)
        rj = None
        for _ in range(3):
            rj = api.major_login(mp, login_url, release_v)
            if rj and (("8" in rj) or (8 in rj)) and (("10" in rj) or (10 in rj)):
                break
            # region not locked yet -> lock it, then login again
            jwt_try = _gd(rj, 8) if rj else None
            if jwt_try and not _gd(rj, 10):
                api.choose_region(region, jwt_try, login_url, release_v)
            time.sleep(0.3)
        if not rj:
            return None
        jwt = _gd(rj, 8)
        server = _gd(rj, 10)
        if not jwt or not server:
            return None
        return {
            "jwt_token": jwt,
            "server_url": server,
            "account_id": str(_gd(rj, 1) or ""),
            "token_time": time.time(),
        }
    except Exception:
        return None


# ----------------------------------------------------------------- pool
def _atomic_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


class LikePool:
    """Saved guest accounts + daily like usage."""

    def __init__(self, base_dir):
        self.base = base_dir
        os.makedirs(base_dir, exist_ok=True)
        self.accounts_path = os.path.join(base_dir, "like_accounts.json")
        self.usage_path = os.path.join(base_dir, "usage.json")
        self.lock = threading.RLock()
        self.accounts = []
        self.usage = {}
        self._load()
        self.seed_env()

    def _load(self):
        try:
            with open(self.accounts_path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data = data.get("accounts", [])
            self.accounts = [a for a in (data or []) if a.get("uid") and a.get("password")]
        except Exception:
            self.accounts = []
            # first run: import accounts saved by guest_generator (accounts.json)
            legacy = os.path.join(self.base, "accounts.json")
            try:
                with open(legacy, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    data = data.get("accounts", [])
                for a in (data or []):
                    item = self.add(a)
                    if item:
                        pass
            except Exception:
                pass
        try:
            with open(self.usage_path, encoding="utf-8") as f:
                self.usage = json.load(f) or {}
        except Exception:
            self.usage = {}
        self._prune()

    def _prune(self):
        keep = set()
        now = datetime.now()
        for i in range(10):
            keep.add(datetime.fromtimestamp(now.timestamp() - i * 86400).strftime("%Y-%m-%d"))
        self.usage = {k: v for k, v in self.usage.items() if k in keep}

    def save_accounts(self):
        with self.lock:
            _atomic_json(self.accounts_path, self.accounts)

    def seed_env(self):
        """Add accounts from the SEED_ACCOUNTS env var (PaaS / Docker).

        Value: JSON list like
          [{"uid": "...", "password": "...", "region": "IND", "level": 18}]
        Kept in the host's env (not in the repo) so it survives redeploys.
        """
        raw = (os.environ.get("SEED_ACCOUNTS") or "").strip()
        if not raw:
            return
        try:
            rows = json.loads(raw)
        except Exception:
            print("   Seed accounts: invalid SEED_ACCOUNTS json", flush=True)
            return
        if isinstance(rows, dict):
            rows = rows.get("accounts") or []
        n = 0
        for r in rows or []:
            if isinstance(r, dict) and r.get("uid") and r.get("password"):
                if self.add(r):
                    n += 1
        if n:
            print("   Seed accounts: %d added from env" % n, flush=True)

    def save_usage(self):
        with self.lock:
            _atomic_json(self.usage_path, self.usage)

    def add(self, rec):
        if not rec or not rec.get("uid") or not rec.get("password"):
            return None
        item = {
            "uid": str(rec["uid"]),
            "password": str(rec["password"]),
            "account_id": str(rec.get("account_id") or ""),
            "name": str(rec.get("name") or ("RAUFZEN_" + str(rec["uid"])[-4:])),
            "region": str(rec.get("region") or "IND").upper(),
            "jwt_token": rec.get("jwt_token") or "",
            "server_url": rec.get("server_url") or "",
            "token_time": time.time(),
            "created_at": time.time(),
            "level": int(rec.get("level") or 2),
            "exp": int(rec.get("exp") or 0),
            "dead": False,
        }
        with self.lock:
            for i, old in enumerate(self.accounts):
                if str(old.get("uid")) == item["uid"]:
                    item["created_at"] = old.get("created_at", item["created_at"])
                    self.accounts[i] = item
                    break
            else:
                self.accounts.append(item)
            self.save_accounts()
        return item

    def live_accounts(self):
        return [a for a in self.accounts if not a.get("dead")]

    def remove(self, uid):
        with self.lock:
            before = len(self.accounts)
            self.accounts = [a for a in self.accounts
                             if str(a.get("uid")) != str(uid)]
            if len(self.accounts) != before:
                self.save_accounts()
            return before - len(self.accounts)

    def today(self):
        return datetime.now().strftime("%Y-%m-%d")

    def used_today(self, target):
        return set(str(x) for x in
                   (self.usage.get(self.today(), {}) or {}).get(str(target), []))

    def mark_used(self, target, uid):
        with self.lock:
            day = self.usage.setdefault(self.today(), {})
            lst = day.setdefault(str(target), [])
            if str(uid) not in lst:
                lst.append(str(uid))
            self.save_usage()

    def available(self, region, target):
        used = self.used_today(target)
        region = str(region).upper()
        return [a for a in self.live_accounts()
                if str(a.get("region", "")).upper() == region
                and str(a["uid"]) not in used]

    def senders(self, region, target):
        """Available accounts that are not known to be below level 8."""
        out = []
        for a in self.available(region, target):
            lv = int(a.get("level") or 0)
            if lv == 0 or lv >= 8:      # 0 = level not known yet
                out.append(a)
        return out

    def stats(self):
        by_region = {}
        for a in self.live_accounts():
            r = str(a.get("region") or "?").upper()
            by_region[r] = by_region.get(r, 0) + 1
        used_today = sum(len(v) for v in
                         (self.usage.get(self.today(), {}) or {}).values())
        return {
            "total": len(self.live_accounts()),
            "dead": len(self.accounts) - len(self.live_accounts()),
            "by_region": by_region,
            "used_today": used_today,
        }


# ----------------------------------------------------------------- like
async def send_like(session, account, target, region, pool):
    """One account -> one profile like. Returns (ok, error)."""
    uid = str(account.get("uid"))
    is_public_token = bool(account.get("public")) and not account.get("password")
    for attempt in range(2):
        jwt = account.get("jwt_token")
        server = str(account.get("server_url") or "").rstrip("/")
        age = time.time() - float(account.get("token_time") or 0)
        need_login = (not is_public_token) and (
            (attempt > 0) or (not jwt) or (not server) or age > 6 * 3600)
        if need_login:
            loop = asyncio.get_running_loop()
            rec = await loop.run_in_executor(
                None, login_existing, uid, account.get("password"),
                account.get("region") or region)
            if not rec or not rec.get("jwt_token") or not rec.get("server_url"):
                account["_last_error"] = "login failed"
                account["fails"] = int(account.get("fails") or 0) + 1
                if account.get("cred") and account["fails"] >= 2:
                    account["dead"] = True
                return False, "login failed"
            account.update(rec)
            jwt = rec["jwt_token"]
            server = str(rec["server_url"]).rstrip("/")
            if not account.get("cred"):
                pool.save_accounts()
        if not jwt or not server:
            return False, "no token"
        try:
            url = server + "/LikeProfile"
            async with session.post(
                    url, data=make_like_payload(target, region),
                    headers=like_headers(jwt), timeout=25) as r:
                body = await r.read()
                if r.status == 200:
                    return True, "ok"
                if r.status in (401, 403):
                    if is_public_token:
                        account["dead"] = True
                        return False, "HTTP %d (dead token)" % r.status
                    continue
                if r.status == 429:
                    await asyncio.sleep(4)
                    continue
                if r.status == 404:
                    return False, "HTTP 404 (target/server mismatch?)"
                return False, "HTTP %d %s" % (r.status, body[:80].decode("latin1", "ignore"))
        except Exception as e:
            if attempt == 0:
                await asyncio.sleep(1.5)
                continue
            return False, str(e)[:80]
    return False, "auth failed"


async def fetch_profile(session, account, target, region, pool):
    is_public_token = bool(account.get("public")) and not account.get("password")
    for attempt in range(2):
        jwt = account.get("jwt_token")
        server = str(account.get("server_url") or "").rstrip("/")
        age = time.time() - float(account.get("token_time") or 0)
        if (not is_public_token) and ((not jwt) or (not server) or age > 6 * 3600):
            loop = asyncio.get_running_loop()
            rec = await loop.run_in_executor(
                None, login_existing, str(account["uid"]),
                account.get("password"), account.get("region") or region)
            if rec and rec.get("jwt_token") and rec.get("server_url"):
                account.update(rec)
                jwt, server = rec["jwt_token"], str(rec["server_url"]).rstrip("/")
                pool.save_accounts()
        if not jwt or not server:
            return None
        try:
            async with session.post(
                    server + "/GetPlayerPersonalShow",
                    data=make_show_payload(target),
                    headers=like_headers(jwt), timeout=20) as r:
                if r.status == 200:
                    return parse_profile(await r.read())
        except Exception:
            pass
        await asyncio.sleep(0.5)
    return None


class LikeEngine:
    def __init__(self, base_dir, concurrency=6, gen_workers=3, like_api=None,
                 min_sender_level=8):
        self.pool = LikePool(base_dir)
        self.public = PublicPool(base_dir)
        self.concurrency = max(1, int(concurrency))
        self.gen_workers = max(1, int(gen_workers))
        self.like_api = like_api or {}
        # saved accounts below this level are not used for likes (FF doesn't
        # count their likes). 0 = no filter.
        self.min_sender_level = max(0, int(min_sender_level))

    def _api_enabled(self, region):
        cfg = self.like_api or {}
        if not cfg.get("enabled"):
            return False
        regions = [str(x).upper() for x in (cfg.get("regions") or [])]
        return (not regions) or (str(region).upper() in regions)

    async def _probe_public_level(self, region):
        """Fetch sender levels (spread sample) and store them on the tokens.

        Level 8+ likes are the only ones FF counts, so known low-level tokens
        are dropped from the usable list. Returns True if any is level 8+.
        """
        alive = self.public.alive(region)
        if not alive:
            return None
        toks = alive[:60]
        sem = asyncio.Semaphore(8)

        async with aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=False),
                timeout=aiohttp.ClientTimeout(total=45)) as s:

            async def probe(t):
                async with sem:
                    try:
                        async with s.post(
                                str(t["server_url"]).rstrip("/") + "/GetPlayerPersonalShow",
                                data=make_show_payload(t["account_id"]),
                                headers=like_headers(t["jwt_token"]),
                                timeout=15) as r:
                            if r.status == 200:
                                lv = parse_profile(await r.read()).get("level")
                                if lv is not None:
                                    t["level"] = int(lv)
                    except Exception:
                        pass

            await asyncio.gather(*[probe(t) for t in toks])
        try:
            self.public.save()
        except Exception:
            pass
        known = [int(t.get("level") or 0) for t in alive if t.get("level")]
        if not known:
            return None
        return max(known) >= 8

    async def generate(self, region, count, progress=None, cancelled=None):
        """Generate guest accounts into the pool."""
        loop = asyncio.get_running_loop()
        created = []
        done = 0
        ex = ThreadPoolExecutor(max_workers=self.gen_workers)
        try:
            futs = [
                loop.run_in_executor(
                    ex, functools.partial(
                        AccountGenerator.create_one, region=region,
                        prefix="RAUFZEN", active_mode=True))
                for _ in range(int(count))
            ]
            for fut in asyncio.as_completed(futs):
                if cancelled and cancelled():
                    break
                try:
                    rec = await fut
                except Exception:
                    rec = None
                done += 1
                if rec and rec.get("jwt_token") and rec.get("server_url"):
                    item = self.pool.add(rec)
                    if item:
                        created.append(item)
                if progress:
                    await progress("gen", done, count, rec)
        finally:
            ex.shutdown(wait=False)
        return created

    async def like_target(self, target, region, count, progress=None,
                          cancelled=None):
        target = str(target).strip()
        region = str(region or "IND").upper()
        count = max(1, min(200, int(count)))
        started = time.time()

        # 1) accounts saved by us (real, can re-login)
        avail = self.pool.senders(region, target)
        if self.min_sender_level:
            avail = [a for a in avail
                     if not int(a.get("level") or 0)
                     or int(a.get("level") or 0) >= self.min_sender_level]
        # 2) public level-8+ token pool (free, expires fast)
        try:
            await self.public.ensure(region)
        except Exception:
            pass
        # 3) public uid+password accounts (level 20+, can re-login)
        try:
            await self.public.ensure_creds(region)
        except Exception:
            pass
        # verify the public feed actually has level 8+ senders once per refresh
        if self.public.alive(region) and self.public.level_stale(region):
            ok = await self._probe_public_level(region)
            if ok is not None:
                self.public.set_level_ok(region, ok)
        if self.public.level_ok(region) is False:
            pub_blocked = True
        else:
            pub_blocked = False
        used = self.pool.used_today(target)
        pub_avail = [] if pub_blocked else [
            t for t in self.public.usable(region, used)
            if str(t.get("account_id")) != target]
        cred_avail = [a for a in self.public.cred_accounts(region, used)
                      if str(a.get("account_id")) != target]
        avail = [a for a in avail if str(a.get("account_id") or a.get("uid")) != target]

        # 0) external LIKE API (uid+password provider). It owns the cred pool,
        #    so when it answers we exclude creds from the local sender list.
        api = None
        api_used = False
        api_given = 0
        api_min = int(self.like_api.get("min_count") or 50)
        if (self._api_enabled(region) and cred_avail and count >= api_min):
            if progress:
                await progress("api", 0, 1, None)
            from api_client import api_like
            api = await api_like(target, region, self.like_api)
            if api and api.get("ok"):
                api_used = True
                api_given = int(api.get("given") or 0)
                for c in cred_avail:
                    self.pool.mark_used(target, c["uid"])
                cred_avail = []

        remaining = max(0, count - api_given) if api_used else count
        accounts = (avail + cred_avail + pub_avail)[:remaining]
        generated = 0

        # never auto-generate level-2 accounts for likes: they don't count
        if not accounts:
            if api_used:
                return {
                    "ok": True, "target": target, "region": region,
                    "requested": count, "available_before": 0, "generated": 0,
                    "attempted": 0, "sent": 0, "failed": 0, "low_level": 0,
                    "public_sent": 0, "public_available": 0, "errors": {},
                    "before_likes": api.get("before"),
                    "after_likes": api.get("after"),
                    "nickname": api.get("nickname"),
                    "seconds": int(time.time() - started),
                    "pool": self.pool.stats(),
                    "api_used": True, "api_given": api_given, "api_error": None,
                }
            return {
                "ok": False,
                "error": ("Is region (%s) ke liye koi level 8+ sender account "
                          "nahi mila. Doosra region try karein ya /add se "
                          "account dein." % region),
                "sent": 0, "failed": 0, "generated": 0,
                "target": target, "region": region, "low_level": 0,
                "public_available": len(pub_avail) + len(cred_avail),
                "api_used": False, "api_given": 0,
                "api_error": (api or {}).get("error"),
            }

        low_level = sum(1 for a in accounts
                        if not a.get("public")
                        and int(a.get("level") or 0) < 8)
        public_used = sum(1 for a in accounts if a.get("public"))

        session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=self.concurrency * 2, ssl=False),
            timeout=aiohttp.ClientTimeout(total=40))
        before = None
        after = None
        ok_count = 0
        fail_count = 0
        errors = {}
        done = 0
        try:
            for probe in accounts[:3]:
                try:
                    before = await fetch_profile(session, probe, target, region, self.pool)
                except Exception:
                    before = None
                if before and before.get("nickname") is not None:
                    break

            sem = asyncio.Semaphore(self.concurrency)
            total = len(accounts)

            async def one(acc):
                nonlocal ok_count, fail_count, done
                if cancelled and cancelled():
                    return
                async with sem:
                    if cancelled and cancelled():
                        return
                    ok, err = await send_like(session, acc, target, region, self.pool)
                    if ok:
                        self.pool.mark_used(target, acc["uid"])
                        ok_count += 1
                    else:
                        if acc.get("public") and acc.get("dead"):
                            self.public.mark_dead(acc)
                        fail_count += 1
                        key = err.split(" ", 2)[0:2]
                        key = " ".join(key) if isinstance(key, list) else str(key)
                        errors[key] = errors.get(key, 0) + 1
                    done += 1
                    if progress:
                        await progress("like", done, total, err if not ok else "ok")

            tasks = [asyncio.create_task(one(a)) for a in accounts]
            await asyncio.gather(*tasks)
            await asyncio.sleep(2)
            for probe in reversed(accounts[:5]):
                try:
                    after = await fetch_profile(session, probe, target, region, self.pool)
                except Exception:
                    after = None
                if after and after.get("likes") is not None:
                    break
        finally:
            await session.close()
            try:
                self.public.save()
            except Exception:
                pass

        took = int(time.time() - started)
        return {
            "ok": ok_count > 0,
            "target": target,
            "region": region,
            "requested": count,
            "available_before": len(avail),
            "generated": generated,
            "attempted": ok_count + fail_count,
            "sent": ok_count,
            "failed": fail_count,
            "low_level": low_level,
            "public_sent": min(public_used, ok_count),
            "public_available": len(pub_avail),
            "errors": errors,
            "before_likes": (before or {}).get("likes") if (before or {}).get("likes") is not None
                            else (api or {}).get("before"),
            "after_likes": (after or {}).get("likes") if (after or {}).get("likes") is not None
                           else (api or {}).get("after"),
            "nickname": (after or before or {}).get("nickname") or (api or {}).get("nickname"),
            "seconds": took,
            "pool": self.pool.stats(),
            "api_used": api_used,
            "api_given": api_given,
            "api_error": (api or {}).get("error"),
        }
