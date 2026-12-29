import json
import os
import urllib.error
import urllib.request

MELIPAYAMAK_SHARED_URL = "https://console.melipayamak.com/api/send/shared/"


class SmsError(Exception):
    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def send_pattern(phone: str, body_id: str | int | None, args: list | None = None) -> None:
    key = os.getenv("MELIPAYAMAK_OTP_KEY", "").strip()
    body_value = str(body_id or "").strip()
    if not key or not body_value:
        raise SmsError("سرویس ارسال پیامک پیکربندی نشده است.", 503)
    payload = {
        "bodyId": int(body_value) if body_value.isdigit() else body_value,
        "to": phone,
        "args": [str(item) for item in (args or [])],
    }
    request = urllib.request.Request(
        MELIPAYAMAK_SHARED_URL + key,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        message = ""
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                message = str(parsed.get("status") or parsed.get("message") or "").strip()
        except ValueError:
            pass
        raise SmsError(message or "ارسال پیامک با خطا مواجه شد؛ لطفاً دوباره تلاش کنید.", 502)
    except (urllib.error.URLError, OSError):
        raise SmsError("سرویس ارسال پیامک در دسترس نیست؛ لطفاً دوباره تلاش کنید.", 502)
    try:
        parsed = json.loads(body)
    except ValueError:
        raise SmsError("پاسخ نامعتبر از سرویس پیامک دریافت شد.", 502)
    if not isinstance(parsed, dict):
        raise SmsError("پاسخ نامعتبر از سرویس پیامک دریافت شد.", 502)
    status_text = str(parsed.get("status") or "").strip()
    if parsed.get("recId") or status_text in {"عملیات موفق", "موفق"}:
        return
    if status_text == "ارسال نشده":
        raise SmsError(
            "پیامک به این شماره ارسال نشد؛ ممکن است این شماره در لیست مسدود باشد یا خط ارسال آن را پشتیبانی نکند. لطفاً با پشتیبانی پیامک تماس بگیرید.",
            502,
        )
    raise SmsError(status_text or "ارسال پیامک با خطا مواجه شد؛ لطفاً دوباره تلاش کنید.", 502)
