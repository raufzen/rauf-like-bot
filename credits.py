"""Free daily quota + paid credits for the Telegram bot.

Rules:
  * every normal user gets FREE_DAILY free likes per day
  * 1 like = 1 credit after that
  * owner/admin is unlimited and can credit any chat id
"""
import json
import os
import threading
from datetime import datetime


def _atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


class Credits:
    def __init__(self, base_dir, free_daily=10, admin_ids=()):
        self.path = os.path.join(base_dir, "credits.json")
        self.free_daily = max(0, int(free_daily))
        self.admins = set(str(x) for x in (admin_ids or ()))
        self.lock = threading.RLock()
        self.data = {"balances": {}, "free": {}, "history": []}
        self._load()

    # ---------------------------------------------------------------- store
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f) or {}
            if isinstance(d, dict):
                self.data["balances"] = d.get("balances") or {}
                self.data["free"] = d.get("free") or {}
                self.data["history"] = d.get("history") or []
        except Exception:
            pass
        self._prune()

    def _save(self):
        with self.lock:
            _atomic(self.path, self.data)

    def _prune(self):
        keep = set()
        now = datetime.now()
        for i in range(10):
            keep.add(datetime.fromtimestamp(
                now.timestamp() - i * 86400).strftime("%Y-%m-%d"))
        self.data["free"] = {k: v for k, v in self.data["free"].items()
                             if k in keep}
        self.data["history"] = (self.data["history"] or [])[-500:]

    def today(self):
        return datetime.now().strftime("%Y-%m-%d")

    # --------------------------------------------------------------- query
    def is_admin(self, chat):
        return str(chat) in self.admins

    def balance(self, chat):
        return int(self.data["balances"].get(str(chat)) or 0)

    def free_used(self, chat):
        return int((self.data["free"].get(self.today()) or {})
                   .get(str(chat)) or 0)

    def free_left(self, chat):
        if self.is_admin(chat):
            return 10 ** 9
        return max(0, self.free_daily - self.free_used(chat))

    def allowed(self, chat):
        if self.is_admin(chat):
            return 10 ** 9
        return self.free_left(chat) + self.balance(chat)

    # -------------------------------------------------------------- update
    def charge(self, chat, amount):
        """Use free quota first, then credits. Returns (free, credits)."""
        amount = max(0, int(amount))
        if self.is_admin(chat) or amount == 0:
            return 0, 0
        with self.lock:
            free = min(amount, self.free_left(chat))
            if free:
                day = self.data["free"].setdefault(self.today(), {})
                day[str(chat)] = self.free_used(chat) + free
            rest = amount - free
            cred = 0
            if rest:
                bal = self.balance(chat)
                cred = min(rest, bal)
                self.data["balances"][str(chat)] = bal - cred
            self._save()
        return free, cred

    def add(self, chat, amount):
        with self.lock:
            new = max(0, self.balance(chat) + int(amount))
            self.data["balances"][str(chat)] = new
            self.data["history"].append({
                "chat": str(chat), "amount": int(amount),
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            self._save()
            return new

    def set(self, chat, amount):
        with self.lock:
            new = max(0, int(amount))
            self.data["balances"][str(chat)] = new
            self._save()
            return new
