import time
import uuid
from collections import defaultdict, deque
from datetime import timedelta

import bcrypt
import jwt

from .config import settings
from .db import utcnow


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def make_token(user_id: str, hours: int) -> str:
    now = utcnow()
    return jwt.encode(
        {"sub": user_id, "iss": settings.jwt_issuer, "aud": settings.jwt_audience,
         "iat": now, "exp": now + timedelta(hours=hours), "jti": uuid.uuid4().hex},
        settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> str | None:
    """Return user_id or None. Verifies signature, expiry, issuer, audience."""
    try:
        p = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                       issuer=settings.jwt_issuer, audience=settings.jwt_audience,
                       options={"require": ["exp", "sub", "iss", "aud"]})
        return p["sub"]
    except jwt.PyJWTError:
        return None


class RateLimiter:
    """Tiny in-memory sliding window; fine for one instance. Documented limit."""

    def __init__(self, per_min: int):
        self.per_min, self.hits = per_min, defaultdict(deque)

    def allow(self, key: str) -> bool:
        now, q = time.monotonic(), self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_min:
            return False
        q.append(now)
        return True
