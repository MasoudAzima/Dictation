import time, threading, collections
from . import db
from .errors import ApiError

_hits = collections.defaultdict(collections.deque)
_hl = threading.Lock()


def authenticate(authorization: str):
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(401, "unauthorized", "Missing or invalid API key")
    key = authorization[7:].strip()
    row = db.find_active_key(db.hash_key(key))
    if not row:
        raise ApiError(401, "unauthorized", "Missing or invalid API key")
    _check_rate(row)
    return row


def _check_rate(row):
    limit = row["rate_limit_per_min"]
    now = time.monotonic()
    with _hl:
        q = _hits[row["id"]]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= limit:
            retry = int(60 - (now - q[0])) + 1
            raise ApiError(429, "rate_limited", "Too many requests",
                           headers={"Retry-After": str(retry)})
        q.append(now)
