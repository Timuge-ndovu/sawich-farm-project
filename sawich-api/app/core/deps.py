import uuid

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import AppError, forbidden
from app.core.security import decode_token
from app.models import Role, User

bearer = HTTPBearer(auto_error=False)


def _load_user(db: Session, creds: HTTPAuthorizationCredentials | None) -> User:
    if creds is None:
        raise AppError(401, "UNAUTHORIZED", "Please log in to continue")
    payload = decode_token(creds.credentials, "access")
    user = db.get(User, uuid.UUID(payload["sub"]))
    if user is None or not user.is_active:
        raise AppError(401, "UNAUTHORIZED", "Your account is not active")
    return user


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    return _load_user(db, creds)


def optional_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User | None:
    return _load_user(db, creds) if creds else None


def require_roles(*roles: Role):
    allowed = set(roles)

    def dependency(user: User = Depends(current_user)) -> User:
        if user.role not in allowed:
            raise forbidden()
        return user

    return dependency


admin_only = require_roles(Role.ADMIN)
customer_only = require_roles(Role.CUSTOMER)
worker_only = require_roles(Role.WORKER)
staff = require_roles(Role.WORKER, Role.ADMIN)


class Pagination:
    def __init__(self, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def paginate(db: Session, query, pg: Pagination) -> tuple[list, int]:
    from sqlalchemy import func, select

    total = db.execute(select(func.count()).select_from(query.order_by(None).subquery())).scalar_one()
    items = db.execute(query.offset(pg.offset).limit(pg.page_size)).unique().scalars().all()
    return items, total


def page_of(items: list, total: int, pg: Pagination, schema) -> dict:
    return {"items": [schema.model_validate(i).model_dump(mode="json") for i in items], "total": total,
            "page": pg.page, "page_size": pg.page_size}
