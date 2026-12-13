"""Client for the local RAUFZEN LIKE API (LIKEAPISRC).

The API uses uid+password accounts and verifies before/after likes itself.
Used by the bot as an extra provider for regions where it is configured.
"""
import aiohttp


async def api_like(target, region, cfg):
    """Call <url>/like. Returns dict:
    {ok, given, before, after, nickname, status, error}
    """
    cfg = cfg or {}
    url = str(cfg.get("url") or "").rstrip("/")
    if not url:
        return {"ok": False, "error": "api url missing"}
    params = {
        "uid": str(target),
        "server_name": str(region).upper(),
        "key": str(cfg.get("key") or ""),
    }
    timeout = aiohttp.ClientTimeout(total=float(cfg.get("timeout") or 180))
    try:
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.get(url + "/like", params=params) as r:
                body = await r.text()
                if r.status != 200:
                    return {"ok": False, "error": "HTTP %d %s" % (
                        r.status, body[:80])}
        import json
        d = json.loads(body)
        if not isinstance(d, dict):
            return {"ok": False, "error": "bad json"}
        if d.get("error"):
            return {"ok": False, "error": str(d["error"])[:100]}
        return {
            "ok": True,
            "given": int(d.get("LikesGivenByAPI") or 0),
            "before": d.get("LikesbeforeCommand"),
            "after": d.get("LikesafterCommand"),
            "nickname": d.get("PlayerNickname"),
            "status": d.get("status"),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)[:100]}
