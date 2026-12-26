import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.db import get_db
from ..core.security import RateLimiter, hash_password, make_token, verify_password
from ..models import Restaurant, User
from ..core.errors import ServiceError
from ..services.constraints import norm_diet, validate_allergens
from .deps import current_user

router = APIRouter()
_eval_limiter = RateLimiter(settings.eval_rate_limit_per_min)
CITIES = {"bengaluru", "mumbai", "delhi", "hyderabad", "chennai", "pune"}
_CITY_ALIASES = {"bangalore": "bengaluru", "bombay": "mumbai", "new delhi": "delhi"}


def norm_city(c: str) -> str:
    k = c.strip().lower()
    k = _CITY_ALIASES.get(k, k)
    if k not in CITIES:
        raise ValueError(f"city must be one of {sorted(c.title() for c in CITIES)}")
    return k.title()


class Profile(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] = Field(default_factory=list, max_length=10)
    city: str
    budget: int | None = Field(default=None, ge=1, le=100000)
    address: str = Field(default="", max_length=200)

    @field_validator("diet")
    @classmethod
    def _diet(cls, v):
        d = norm_diet(v)
        if not d:
            raise ValueError("diet must be veg, jain, eggetarian or nonveg")
        return d

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v):
        try:
            return validate_allergens(v)
        except ServiceError as e:
            raise ValueError(e.message) from e

    @field_validator("city")
    @classmethod
    def _city(cls, v):
        return norm_city(v)


class Signup(Profile):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)  # bcrypt limit
    name: str = Field(default="", max_length=80)


class Login(BaseModel):
    # Plain str, not EmailStr: login already does a DB lookup + bcrypt verify
    # regardless of format, so format strictness isn't a security property here
    # -- and EmailStr rejects demo@twiggy.test outright (.test is an IANA
    # special-use/reserved TLD), which would make the documented demo account
    # unloginable through this exact endpoint.
    email: str
    password: str = Field(max_length=72)


def _user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "city": u.city, "address": u.address,
            "diet": u.diet, "allergens": u.allergens, "budget": u.default_budget}


@router.post("/auth/signup", status_code=201)
def signup(body: Signup, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "Email already registered")
    u = User(email=body.email.lower(), password_hash=hash_password(body.password), name=body.name,
             city=body.city, address=body.address, diet=body.diet, allergens=body.allergens,
             default_budget=body.budget)
    db.add(u)
    db.commit()
    return {"token": make_token(u.id, settings.user_token_hours), "user": _user_out(u)}


@router.post("/auth/login")
def login(body: Login, db: Session = Depends(get_db)):
    u = db.scalar(select(User).where(User.email == body.email.lower()))
    if not u or not verify_password(body.password, u.password_hash):
        raise HTTPException(401, "Invalid credentials")  # same message: no user enumeration
    return {"token": make_token(u.id, settings.user_token_hours), "user": _user_out(u)}


@router.get("/profile")
def get_profile(u: User = Depends(current_user)):
    return _user_out(u)


@router.put("/profile")
def put_profile(body: Profile, u: User = Depends(current_user), db: Session = Depends(get_db)):
    u.city, u.diet, u.allergens, u.default_budget, u.address = (
        body.city, body.diet, body.allergens, body.budget, body.address)
    db.commit()
    return _user_out(u)


class EvalProfile(Profile):
    pass


@router.post("/eval/token")
def eval_token(body: EvalProfile, request: Request, db: Session = Depends(get_db)):
    """Organizer test hook. Public by design, but it can ONLY mint a brand-new,
    isolated, password-less synthetic user. It never returns a token for an existing user."""
    ip = request.client.host if request.client else "?"
    if not _eval_limiter.allow(ip):
        raise HTTPException(429, "Too many requests")
    u = User(email=f"eval-{uuid.uuid4().hex}@eval.invalid", password_hash=None, name="Guest",
             city=body.city, address=body.address, diet=body.diet, allergens=body.allergens,
             default_budget=body.budget, is_eval=True)
    db.add(u)
    db.commit()
    return {"token": make_token(u.id, settings.eval_token_hours)}
