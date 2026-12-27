from fastapi import APIRouter, Depends, HTTPException, status
from datetime import datetime, timezone

from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from backend.app.database.database import get_db
from backend.app.database.models import AuditLog, RevokedToken, User
from backend.app.dependencies import bearer_scheme, get_current_user
from backend.app.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


def _record_auth_event(db: Session, user: User, action: str) -> None:
    db.add(AuditLog(
        user_id=user.id,
        action=action,
        resource_type="USER",
        resource_id=user.id,
        details="{}",
    ))
    db.commit()


class RegisterRequest(BaseModel):
    username: str = Field(..., max_length=100)
    email: EmailStr = Field(..., max_length=255)
    password: str = Field(..., max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(..., max_length=100)
    password: str = Field(..., max_length=128)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str
    user_id: str
    username: str
    email: str
    role: str


@router.post("/register", response_model=AuthResponse)
def register(
    request: RegisterRequest,
    db: Session = Depends(get_db),
):
    username = request.username.strip()
    email = str(request.email).strip().lower()

    if len(username) < 3 or len(username) > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username must contain between 3 and 100 characters.",
        )

    if len(request.password) < 12 or len(request.password) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must contain between 12 and 128 characters.",
        )

    existing_username = (
        db.query(User)
        .filter(User.username == username)
        .first()
    )

    if existing_username:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists.",
        )

    existing_email = (
        db.query(User)
        .filter(User.email == email)
        .first()
    )

    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already exists.",
        )

    user = User(
        username=username,
        email=email,
        password_hash=hash_password(request.password),
        role="analyst",
        is_active=True,
    )

    db.add(user)
    db.commit()
    db.refresh(user)
    _record_auth_event(db, user, "AUTH_REGISTERED")

    token = create_access_token(
        subject=user.id,
        role=user.role,
    )
    _record_auth_event(db, user, "AUTH_LOGIN_SUCCEEDED")

    return AuthResponse(
        access_token=token,
        token_type="bearer",
        user_id=user.id,
        username=user.username,
        email=user.email,
        role=user.role,
    )


@router.post("/logout")
def logout(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke the current access token so it cannot be reused after sign-out."""
    payload = decode_access_token(credentials.credentials)
    token_id = payload.get("jti") if payload else None
    expiry = payload.get("exp") if payload else None
    if not isinstance(token_id, str) or not token_id or expiry is None:
        raise HTTPException(status_code=401, detail="The current session cannot be revoked. Please sign in again.")

    expires_at = datetime.fromtimestamp(int(expiry), tz=timezone.utc)
    if db.query(RevokedToken.token_id).filter(RevokedToken.token_id == token_id).first() is None:
        db.add(RevokedToken(token_id=token_id, user_id=current_user.id, expires_at=expires_at))
        db.add(AuditLog(
            user_id=current_user.id,
            action="AUTH_LOGOUT_SUCCEEDED",
            resource_type="USER",
            resource_id=current_user.id,
            details="{}",
        ))
        db.commit()
    return {"status": "success", "message": "Current session revoked."}


@router.post("/login", response_model=AuthResponse)
def login(
    request: LoginRequest,
    db: Session = Depends(get_db),
):
    username = request.username.strip()

    user = (
        db.query(User)
        .filter(User.username == username)
        .first()
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    if not verify_password(
        request.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    token = create_access_token(
        subject=user.id,
        role=user.role,
    )

    return AuthResponse(
        access_token=token,
        token_type="bearer",
        user_id=user.id,
        username=user.username,
        email=user.email,
        role=user.role,
    )
