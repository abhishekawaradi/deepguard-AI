from datetime import datetime, timedelta, timezone
from typing import Any

import os
import secrets
from pathlib import Path
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from jose import JWTError, jwt


def _load_secret_key() -> str:
    configured = os.getenv("DEEPGUARD_SECRET_KEY")
    if configured:
        if len(configured) < 32:
            raise RuntimeError("DEEPGUARD_SECRET_KEY must contain at least 32 characters.")
        return configured

    secret_path = Path(__file__).resolve().parents[2] / "database" / ".jwt_secret"
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with secret_path.open("x", encoding="ascii") as handle:
            handle.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
    secret = secret_path.read_text(encoding="ascii").strip()
    if len(secret) < 32:
        raise RuntimeError("The persisted JWT signing key is invalid. Set DEEPGUARD_SECRET_KEY to recover.")
    return secret


SECRET_KEY = _load_secret_key()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def create_access_token(
    subject: str,
    role: str = "analyst",
    expires_minutes: int = ACCESS_TOKEN_EXPIRE_MINUTES,
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes
    )

    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "jti": str(uuid4()),
        "exp": expire,
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
        )

        subject = payload.get("sub")

        if not subject:
            return None

        return payload

    except JWTError:
        return None
