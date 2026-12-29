import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timezone

from .db import delete_meta, get_meta, set_meta
from .sms import SmsError, send_pattern

OTP_TTL_SECONDS = 120
OTP_RESEND_SECONDS = 120
OTP_MAX_ATTEMPTS = 5
OTP_CODE_LENGTH = 6


class OtpError(Exception):
    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _now() -> float:
    return datetime.now(timezone.utc).timestamp()


def _meta_key(phone: str, purpose: str) -> str:
    return f"otp:{purpose}:{phone}"


def _code_hash(phone: str, purpose: str, code: str) -> str:
    secret = os.getenv("JWT_SECRET", "tsunami-dev-secret-change-me").encode("utf-8")
    message = f"{purpose}:{phone}:{code}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _read_record(phone: str, purpose: str) -> tuple[str | None, dict | None]:
    raw = get_meta(_meta_key(phone, purpose))
    if not raw:
        return None, None
    try:
        record = json.loads(raw)
    except ValueError:
        return raw, None
    return raw, record if isinstance(record, dict) else None


def _generate_code() -> str:
    return f"{secrets.randbelow(10**OTP_CODE_LENGTH):0{OTP_CODE_LENGTH}d}"


def send_otp(phone: str, code: str) -> None:
    try:
        send_pattern(phone, os.getenv("MELIPAYAMAK_OTP_BODY_ID", "").strip(), [code])
    except SmsError as error:
        raise OtpError(error.detail, error.status_code)


def create_otp(phone: str, purpose: str) -> dict:
    now = _now()
    _, record = _read_record(phone, purpose)
    if record:
        elapsed = now - float(record.get("sentAt", 0) or 0)
        if elapsed < OTP_RESEND_SECONDS:
            wait = max(1, int(OTP_RESEND_SECONDS - elapsed) + 1)
            raise OtpError(f"برای ارسال مجدد کد لطفاً {wait} ثانیه دیگر صبر کنید.", 429)
    code = _generate_code()
    send_otp(phone, code)
    set_meta(
        _meta_key(phone, purpose),
        json.dumps(
            {
                "codeHash": _code_hash(phone, purpose, code),
                "sentAt": now,
                "expiresAt": now + OTP_TTL_SECONDS,
                "attempts": 0,
            }
        ),
    )
    return {
        "ok": True,
        "expiresIn": OTP_TTL_SECONDS,
        "resendAfter": OTP_RESEND_SECONDS,
        "codeLength": len(code),
    }


def verify_otp(phone: str, purpose: str, code: str) -> None:
    code = str(code or "").strip()
    raw, record = _read_record(phone, purpose)
    if not raw or record is None:
        raise OtpError("کد تایید منقضی شده یا درخواست نشده است؛ لطفاً دوباره کد بگیرید.", 400)
    key = _meta_key(phone, purpose)
    if _now() > float(record.get("expiresAt", 0) or 0):
        delete_meta(key, raw)
        raise OtpError("کد تایید منقضی شده است؛ لطفاً دوباره کد بگیرید.", 400)
    if not code:
        raise OtpError("کد تایید را وارد کنید.", 400)
    expected_hash = str(record.get("codeHash") or "")
    if expected_hash and hmac.compare_digest(expected_hash, _code_hash(phone, purpose, code)):
        if not delete_meta(key, raw):
            raise OtpError("کد تایید نامعتبر است.", 400)
        return
    attempts = int(record.get("attempts", 0) or 0) + 1
    if attempts >= OTP_MAX_ATTEMPTS:
        delete_meta(key, raw)
        raise OtpError("تعداد تلاش‌های ناموفق بیش از حد مجاز است؛ لطفاً دوباره کد بگیرید.", 400)
    record["attempts"] = attempts
    set_meta(key, json.dumps(record))
    raise OtpError("کد تایید نادرست است.", 400)
