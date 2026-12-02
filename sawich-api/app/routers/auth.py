from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_user
from app.core.errors import AppError
from app.core.security import hash_password, validate_password_strength, verify_password
from app.models import User, utcnow
from app.schemas import (
    ForgotIn, LoginIn, ProfileUpdate, RefreshIn, RegisterIn, ResetIn, TokenOut, UserOut,
)
from app.services import auth_service
from app.services.common import audit

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=TokenOut, status_code=201)
def register(data: RegisterIn, request: Request, db: Session = Depends(get_db)):
    return auth_service.register(db, data, request)


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    return auth_service.login(db, data.email, data.password, request)


@router.post("/refresh", response_model=TokenOut)
def refresh(data: RefreshIn, db: Session = Depends(get_db)):
    return auth_service.refresh(db, data.refresh_token)


@router.post("/logout", status_code=204)
def logout(data: RefreshIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    auth_service.logout(db, data.refresh_token)
    return Response(status_code=204)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(data: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    for field in ("full_name", "phone", "organization_name", "address"):
        value = getattr(data, field)
        if value is not None:
            setattr(user, field, value)
    if data.new_password:
        if not data.current_password or not verify_password(data.current_password, user.password_hash):
            raise AppError(400, "INVALID_PASSWORD", "Your current password is incorrect")
        validate_password_strength(data.new_password)
        user.password_hash = hash_password(data.new_password)
        auth_service.revoke_all(db, user.id)
        audit(db, user.id, "PASSWORD_CHANGED", "user", user.id)
    user.updated_at = utcnow()
    db.commit()
    return user


@router.post("/password/forgot", status_code=202)
def forgot(data: ForgotIn, request: Request, db: Session = Depends(get_db)):
    auth_service.forgot_password(db, data.email, request)
    return {"message": "If an account exists for that email, a reset link has been sent."}


@router.post("/password/reset", status_code=204)
def reset(data: ResetIn, db: Session = Depends(get_db)):
    auth_service.reset_password(db, data.token, data.new_password)
    return Response(status_code=204)
