import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from .api import auth
from .core.config import settings
from .core.db import Base, SessionLocal, engine
from .models import Dish, Restaurant
from .seed import seed
from .simulator.engine import run_background_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # Alembic replaces this before deploy
    with SessionLocal() as db:
        if not db.scalar(select(func.count()).select_from(Restaurant)):
            seed(db)
    stop_event = asyncio.Event()
    task = asyncio.create_task(run_background_loop(stop_event))
    yield
    stop_event.set()
    await task


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(auth.router, prefix="/api")
if settings.env != "prod":
    from .api import dev
    app.include_router(dev.router, prefix="/api")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/ready")
def ready():
    with SessionLocal() as db:
        n = db.scalar(select(func.count()).select_from(Dish))
    return {"ready": n == 3000, "dishes": n}
