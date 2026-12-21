from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.security import decode_token
from ..models import User


def current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> User:
    scheme, _, tok = authorization.partition(" ")
    uid = decode_token(tok) if scheme.lower() == "bearer" else None
    user = db.get(User, uid) if uid else None
    if not user:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return user
