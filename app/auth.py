import os
from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from .db import BASE_DIR, read_db

load_dotenv(BASE_DIR / ".env")

JWT_ALG = "HS256"
JWT_EXPIRE_DAYS = 7
MAX_PASSWORD_BYTES = 72


def get_jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError("JWT_SECRET باید حداقل ۳۲ بایت تصادفی در فایل .env تنظیم شود.")
    return secret


JWT_SECRET = get_jwt_secret()

security = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    if len(raw) > MAX_PASSWORD_BYTES:
        raise ValueError("رمز عبور خیلی بلند است.")
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        raw = password.encode("utf-8")
        if len(raw) > MAX_PASSWORD_BYTES:
            return False
        return bcrypt.checkpw(raw, password_hash.encode("utf-8"))
    except Exception:
        return False


def create_token(user: dict) -> str:
    payload = {
        "sub": user["id"],
        "phone": user["phone"],
        "exp": datetime.now(timezone.utc) + timedelta(days=JWT_EXPIRE_DAYS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def safe_user(user: dict) -> dict:
    data = {k: v for k, v in user.items() if k != "passwordHash"}
    data["hasPassword"] = bool(user.get("passwordHash"))
    return data


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not credentials or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="ابتدا وارد حساب کاربری شوید.")
    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG], options={"require": ["exp", "sub"]})
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="نشست نامعتبر است. دوباره وارد شوید.")

    db = read_db()
    user = next((u for u in db["users"] if u["id"] == payload.get("sub")), None)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="کاربر یافت نشد.")
    return user


def get_current_admin(current_user: dict = Depends(get_current_user)):
    """Require an authenticated club administrator for management endpoints."""
    if current_user.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="دسترسی فقط برای مدیر باشگاه مجاز است.")
    return current_user
