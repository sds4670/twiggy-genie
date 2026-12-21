import os
import sys
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite://"  # in-memory
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from sqlalchemy.pool import StaticPool

from app.core import db as dbmod


@pytest.fixture(scope="session", autouse=True)
def _engine():
    from sqlalchemy import create_engine
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    dbmod.engine = eng
    dbmod.SessionLocal.configure(bind=eng)
    from app.seed import seed
    import app.seed as seedmod
    seedmod.engine = eng
    dbmod.Base.metadata.create_all(eng)
    with dbmod.SessionLocal() as s:
        seed(s)
    return eng


@pytest.fixture
def db():
    with dbmod.SessionLocal() as s:
        yield s


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


def make_user(db, **kw):
    from app.models import User
    u = User(email=f"{os.urandom(4).hex()}@t.io", city=kw.pop("city", "Bengaluru"),
             diet=kw.pop("diet", "nonveg"), allergens=kw.pop("allergens", []), **kw)
    db.add(u)
    db.commit()
    return u
