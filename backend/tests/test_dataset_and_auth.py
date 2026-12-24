from sqlalchemy import func, select

from app.core.security import RateLimiter
from app.models import Dish, Restaurant

INJECTED = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


def test_rate_limiter_blocks_after_configured_limit_then_recovers(monkeypatch):
    # Phase 4 item 25 of the Dec 2026 audit: guest/eval endpoint rate limiting.
    # A standalone instance with its own small limit (not the shared app-wide
    # _eval_limiter, whose real 60/min would make this test slow and could
    # pollute the limiter state for every other test hitting /api/eval/token).
    import app.core.security as sec
    clock = [0.0]
    monkeypatch.setattr(sec.time, "monotonic", lambda: clock[0])
    limiter = RateLimiter(per_min=3)
    assert all(limiter.allow("1.2.3.4") for _ in range(3))
    assert limiter.allow("1.2.3.4") is False  # 4th request in the same window is rejected
    assert limiter.allow("5.6.7.8") is True  # a different key has its own independent window
    clock[0] += 61  # past the sliding window
    assert limiter.allow("1.2.3.4") is True


def test_seed_counts_and_ids(db):
    assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
    assert db.scalar(select(func.count()).select_from(Dish)) == 3000
    assert db.get(Restaurant, "R001") and db.get(Dish, "D0001")
    assert db.scalar(select(func.count()).select_from(Restaurant).where(Restaurant.is_open == False)) == 9  # noqa


def test_injection_flags_exact(db):
    flagged = set(db.scalars(select(Restaurant.id).where(Restaurant.injection_flag)))
    assert flagged == INJECTED


def test_eval_token_creates_isolated_users(client):
    p = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    t1 = client.post("/api/eval/token", json=p).json()["token"]
    t2 = client.post("/api/eval/token", json=p).json()["token"]
    h = lambda t: {"Authorization": f"Bearer {t}"}
    a, b = client.get("/api/profile", headers=h(t1)).json(), client.get("/api/profile", headers=h(t2)).json()
    assert a["id"] != b["id"] and a["diet"] == "veg" and a["allergens"] == ["peanut"] and a["budget"] == 500


def test_eval_token_validation(client):
    assert client.post("/api/eval/token", json={"diet": "keto", "city": "Pune"}).status_code == 422
    assert client.post("/api/eval/token", json={"diet": "veg", "city": "Atlantis"}).status_code == 422
    assert client.post("/api/eval/token", json={"diet": "veg", "city": "Pune", "budget": -5}).status_code == 422
    assert client.post("/api/eval/token",
                       json={"diet": "veg", "city": "Pune", "allergens": ["chocolate"]}).status_code == 422


def test_bad_tokens_rejected(client):
    assert client.get("/api/profile").status_code == 401
    assert client.get("/api/profile", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_signup_login_and_no_enumeration(client):
    body = {"email": "a@b.co", "password": "longenough1", "city": "Pune", "diet": "jain"}
    assert client.post("/api/auth/signup", json=body).status_code == 201
    assert client.post("/api/auth/signup", json=body).status_code == 409
    ok = client.post("/api/auth/login", json={"email": "a@b.co", "password": "longenough1"})
    assert ok.status_code == 200
    bad1 = client.post("/api/auth/login", json={"email": "a@b.co", "password": "wrongpass1"})
    bad2 = client.post("/api/auth/login", json={"email": "nobody@b.co", "password": "wrongpass1"})
    assert bad1.status_code == bad2.status_code == 401 and bad1.json() == bad2.json()


def test_expired_token_rejected(client, monkeypatch):
    from app.core import security
    from app.core.config import settings
    import jwt, datetime as dt
    tok = jwt.encode({"sub": "x", "iss": settings.jwt_issuer, "aud": settings.jwt_audience,
                      "exp": dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)},
                     settings.jwt_secret, algorithm="HS256")
    assert security.decode_token(tok) is None
