import os
import re
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import notifications, otp as otp_service
from .agreement import build_agreement_html
from .auth import create_token, get_current_admin, get_current_user, hash_password, safe_user, verify_password
from .db import BASE_DIR, UPLOADS_DIR, ensure_db, now_iso, read_db, uid, write_db
from .jalali import MONTHS, current_month_key, enrollment_month_key

load_dotenv(BASE_DIR / ".env")

MAIN_ADMIN_PHONE = os.getenv("MAIN_ADMIN_PHONE", "09304130229").strip() or "09304130229"
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "0").strip().lower() in {"1", "true", "yes"}
ALLOWED_ORIGINS = [
    origin
    for origin in [
        "https://tsunami-front.vercel.app",
        "https://sunamitkd.ir",
        "https://www.sunamitkd.ir",
        os.getenv("CLIENT_ORIGIN"),
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    if origin
]

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}
CSP_API = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
CSP_UPLOADS = "default-src 'none'; img-src 'self' data:; sandbox"
CSP_AGREEMENT = (
    "default-src 'none'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; "
    "script-src 'sha256-MguIPR6qNR8D3B+eAlK+bIRTZe8t3wkOY4B/56Me9FU='; "
    "frame-ancestors 'none'; base-uri 'none'"
)

RATE_LIMITS = {
    "read": (600, 60),
    "otp": (10, 600),
    "auth": (20, 300),
    "contact": (5, 600),
    "upload": (30, 600),
    "write": (120, 300),
}
_rate_buckets: dict[tuple, deque] = {}
_rate_lock = threading.Lock()


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64] or "unknown"
    return request.client.host if request.client else "unknown"


def rate_limit(key: tuple, limit: int, window: int) -> int | None:
    now = time.monotonic()
    with _rate_lock:
        if len(_rate_buckets) > 10000:
            for bucket_key in [k for k, dq in _rate_buckets.items() if not dq or dq[-1] + window < now]:
                _rate_buckets.pop(bucket_key, None)
        bucket = _rate_buckets.setdefault(key, deque())
        while bucket and bucket[0] <= now - window:
            bucket.popleft()
        if len(bucket) >= limit:
            return max(1, int(bucket[0] + window - now))
        bucket.append(now)
        return None


def rate_bucket(method: str, path: str, content_type: str) -> str:
    if method in {"GET", "HEAD", "OPTIONS"}:
        return "read"
    if path == "/api/auth/otp/request":
        return "otp"
    if path in {"/api/auth/login", "/api/auth/register"}:
        return "auth"
    if path == "/api/contact":
        return "contact"
    if content_type.startswith("multipart/form-data") or "/photo" in path:
        return "upload"
    return "write"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    scheduler_task = notifications.start_scheduler()
    try:
        yield
    finally:
        await notifications.stop_scheduler(scheduler_task)


app = FastAPI(
    title="Tsunami TKD Backend",
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=600,
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    method, path = request.method.upper(), request.url.path
    content_type = (request.headers.get("content-type") or "").lower()

    if method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            response = JSONResponse({"detail": "مبدأ درخواست معتبر نیست."}, status_code=403)
            for key, value in SECURITY_HEADERS.items():
                response.headers[key] = value
            response.headers["Content-Security-Policy"] = CSP_API
            return response

    if method in {"POST", "PUT", "PATCH"} and content_type.startswith("application/json"):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > 256 * 1024:
            response = JSONResponse({"detail": "حجم درخواست بیش از حد مجاز است."}, status_code=413)
            for key, value in SECURITY_HEADERS.items():
                response.headers[key] = value
            response.headers["Content-Security-Policy"] = CSP_API
            return response

    limit, window = RATE_LIMITS[rate_bucket(method, path, content_type)]
    retry = rate_limit((client_ip(request), rate_bucket(method, path, content_type)), limit, window)
    if retry is not None:
        response = JSONResponse({"detail": "تعداد درخواست‌ها بیش از حد مجاز است؛ لطفاً کمی صبر کنید."}, status_code=429, headers={"Retry-After": str(retry)})
        for key, value in SECURITY_HEADERS.items():
            response.headers[key] = value
        response.headers["Content-Security-Policy"] = CSP_API
        return response

    response = await call_next(request)
    for key, value in SECURITY_HEADERS.items():
        response.headers[key] = value
    if path.startswith("/uploads/"):
        response.headers["Content-Security-Policy"] = CSP_UPLOADS
    elif path.startswith("/api/admin/users/") and path.endswith("/agreement"):
        response.headers["Content-Security-Policy"] = CSP_AGREEMENT
        response.headers["Content-Disposition"] = 'attachment; filename="agreement-athlete.html"'
    else:
        response.headers["Content-Security-Policy"] = CSP_API
    return response


ensure_db()


class SecureStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = CSP_UPLOADS
        return response


app.mount("/uploads", SecureStaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def clean_text(value, max_len: int, label: str = "مقدار") -> str:
    if value is None:
        text = ""
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise HTTPException(status_code=400, detail=f"{label} معتبر نیست.")
    if len(text) > max_len:
        raise HTTPException(status_code=400, detail=f"طول {label} بیش از حد مجاز است.")
    if any(ord(char) < 32 and char not in "\t\n\r" for char in text):
        raise HTTPException(status_code=400, detail=f"{label} شامل کاراکترهای نامعتبر است.")
    return text


MAX_UPLOAD_BYTES = {
    "avatars": 2 * 1024 * 1024,
    "documents": 2 * 1024 * 1024,
    "receipts": 5 * 1024 * 1024,
    "players": 5 * 1024 * 1024,
    "achievements": 5 * 1024 * 1024,
}
IMAGE_MIMES = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp"}


def detect_image_ext(data: bytes) -> Optional[str]:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"BM"):
        return "bmp"
    return None


def save_upload(file: UploadFile, folder: str, allowed: tuple[str, ...]) -> str:
    if not file.filename:
        raise HTTPException(status_code=400, detail="فایل یا فرمت آن معتبر نیست.")
    limit = MAX_UPLOAD_BYTES.get(folder, 2 * 1024 * 1024)
    chunks, total = [], 0
    while True:
        chunk = file.file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=400, detail="حجم فایل بیش از حد مجاز است.")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="فایل خالی است.")
    declared = (file.content_type or "").split(";")[0].strip().lower()
    ext = detect_image_ext(data)
    if ext and any(prefix == "image/" for prefix in allowed):
        mime = IMAGE_MIMES[ext]
        if declared and declared not in {"application/octet-stream", mime, "image/jpg"}:
            raise HTTPException(status_code=400, detail="نوع اعلام‌شده فایل با محتوای آن مطابقت ندارد.")
    elif "application/pdf" in allowed and data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]:
        if declared and declared not in {"application/octet-stream", "application/pdf"}:
            raise HTTPException(status_code=400, detail="نوع اعلام‌شده فایل با محتوای آن مطابقت ندارد.")
        ext = "pdf"
    else:
        raise HTTPException(status_code=400, detail="فقط فایل‌های تصویری معتبر (JPG، PNG، WebP، GIF، BMP) و PDF برای رسید مجاز هستند.")
    directory = UPLOADS_DIR / folder
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{uid('file')}.{ext}"
    (directory / name).write_bytes(data)
    return f"/uploads/{folder}/{name}"


def delete_uploads(urls: list) -> None:
    root = UPLOADS_DIR.resolve()
    for url in urls:
        if not isinstance(url, str) or not url.startswith("/uploads/"):
            continue
        try:
            path = (root / url[len("/uploads/"):]).resolve()
            if root in path.parents and path.is_file():
                path.unlink(missing_ok=True)
        except OSError:
            pass


def fee_month(value: str) -> tuple[str, int]:
    parts = " ".join(str(value).strip().split()).translate(DIGITS).split(" ")
    if len(parts) != 2 or parts[0] not in MONTHS or not parts[1].isdigit() or not 1300 <= int(parts[1]) <= 1600:
        raise HTTPException(status_code=400, detail="ماه شهریه را به‌درستی انتخاب کنید.")
    return f"{parts[0]} {int(parts[1])}", int(parts[1]) * 12 + MONTHS.index(parts[0]) + 1


def bootstrap_admin():
    db = read_db()
    phone, password = os.getenv("ADMIN_PHONE", "").strip(), os.getenv("ADMIN_PASSWORD", "")
    if phone and password:
        user = next((item for item in db["users"] if item.get("phone") == phone), None)
        if user:
            changed = False
            if user.get("role") != "admin":
                user["role"] = "admin"
                changed = True
            # Apply the configured bootstrap password once, until the admin changes it in the app.
            if not user.get("passwordManaged") and not verify_password(password, user.get("passwordHash", "")):
                user["passwordHash"] = hash_password(password)
                changed = True
            if changed:
                write_db(db)
            return
        if len(password) < 8:
            raise RuntimeError("ADMIN_PASSWORD باید حداقل ۸ کاراکتر باشد.")
        db["users"].append({"id": uid("usr"), "name": os.getenv("ADMIN_NAME", "مدیر باشگاه"), "phone": phone, "email": "", "passwordHash": hash_password(password), "role": "admin", "passwordManaged": False, "birthDate": "", "nationalId": "", "gender": "", "emergencyContact": "", "address": "", "belt": "", "avatar": "", "bio": "", "insurancePhoto": "", "medicalLetterPhoto": "", "agreementAccepted": False, "registrationStatus": "approved", "rejectionReason": "", "createdAt": now_iso()})
        write_db(db)
        return
    if any(user.get("role") == "admin" for user in db["users"]):
        return
    raise RuntimeError("هیچ ادمینی تعریف نشده است؛ ADMIN_PHONE و ADMIN_PASSWORD را در فایل .env تنظیم کنید.")


bootstrap_admin()


@app.get("/api/health")
def health():
    return {"ok": True, "service": "tsunami-tkd-backend"}


@app.get("/api/settings")
def settings():
    return read_db()["settings"]


@app.get("/api/classes")
def classes():
    db, output = read_db(), []
    for item in db["classes"]:
        active = len([enrollment for enrollment in db["enrollments"] if enrollment["classId"] == item["id"] and enrollment.get("status", "active") == "active"])
        count = item.get("enrolled", 0) + active
        output.append({**item, "enrolledCount": count, "remaining": max(0, item["capacity"] - count)})
    return output


@app.get("/api/players")
def players():
    return read_db()["players"]


@app.get("/api/club-achievements")
def club_achievements():
    return read_db()["clubAchievements"]


@app.post("/api/contact")
def contact(payload: dict):
    name = clean_text(payload.get("name"), 100, "نام")
    phone = clean_text(payload.get("phone"), 20, "شماره تماس")
    message = clean_text(payload.get("message"), 2000, "پیام")
    if not name or not phone or not message:
        raise HTTPException(status_code=400, detail="نام، شماره تماس و پیام الزامی است.")
    if not re.match(r"^09\d{9}$", phone.translate(DIGITS)):
        raise HTTPException(status_code=400, detail="شماره تماس معتبر نیست.")
    db = read_db()
    db["contactMessages"].insert(0, {"id": uid("msg"), "name": name, "phone": phone, "message": message, "createdAt": now_iso(), "status": "new"})
    write_db(db)
    return {"ok": True, "message": "پیام شما با موفقیت ثبت شد."}


@app.post("/api/auth/otp/request")
def request_otp(payload: dict):
    purpose = clean_text(payload.get("purpose"), 20, "نوع درخواست")
    phone = clean_text(payload.get("phone"), 20, "شماره موبایل").translate(DIGITS)
    if purpose not in {"register", "login"}:
        raise HTTPException(status_code=400, detail="نوع درخواست کد تایید معتبر نیست.")
    if not re.match(r"^09\d{9}$", phone):
        raise HTTPException(status_code=400, detail="شماره موبایل معتبر نیست. مثال: 09123456789")
    retry = rate_limit((f"otp_phone:{purpose}", phone), 5, 3600)
    if retry is not None:
        raise HTTPException(status_code=429, detail="تعداد درخواست کد برای این شماره بیش از حد مجاز است؛ لطفاً بعداً تلاش کنید.")
    exists = any(user["phone"] == phone for user in read_db()["users"])
    if purpose == "register" and exists:
        raise HTTPException(status_code=409, detail="این شماره موبایل قبلاً ثبت شده است.")
    if purpose == "login" and not exists:
        raise HTTPException(status_code=404, detail="حسابی با این شماره موبایل یافت نشد؛ ابتدا ثبت‌نام کنید.")
    try:
        return otp_service.create_otp(phone, purpose)
    except otp_service.OtpError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail)


@app.post("/api/auth/register")
def register(payload: dict):
    name = clean_text(payload.get("name"), 100, "نام")
    phone = clean_text(payload.get("phone"), 20, "شماره موبایل").translate(DIGITS)
    code = clean_text(payload.get("code"), 12, "کد تایید").translate(DIGITS)
    email = clean_text(payload.get("email"), 120, "ایمیل")
    if not name or not re.match(r"^09\d{9}$", phone):
        raise HTTPException(status_code=400, detail="نام و شماره موبایل معتبر الزامی است.")
    db = read_db()
    if any(user["phone"] == phone for user in db["users"]):
        raise HTTPException(status_code=409, detail="این شماره موبایل قبلاً ثبت شده است.")
    try:
        otp_service.verify_otp(phone, "register", code)
    except otp_service.OtpError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail)
    user = {"id": uid("usr"), "name": name, "phone": phone, "email": email, "passwordHash": "", "role": "athlete", "birthDate": "", "nationalId": "", "gender": "", "emergencyContact": "", "address": "", "belt": "", "avatar": "", "bio": "", "insurancePhoto": "", "medicalLetterPhoto": "", "agreementAccepted": False, "registrationStatus": "incomplete", "rejectionReason": "", "createdAt": now_iso()}
    db["users"].append(user)
    write_db(db)
    return {"token": create_token(user), "user": safe_user(user)}


@app.post("/api/auth/login")
def login(payload: dict):
    phone = clean_text(payload.get("phone"), 20, "شماره موبایل").translate(DIGITS)
    code = clean_text(payload.get("code"), 12, "کد تایید").translate(DIGITS)
    password = clean_text(payload.get("password"), 72, "رمز عبور")
    user = next((item for item in read_db()["users"] if item["phone"] == phone), None)
    if code:
        if not user:
            raise HTTPException(status_code=404, detail="حسابی با این شماره موبایل یافت نشد؛ ابتدا ثبت‌نام کنید.")
        try:
            otp_service.verify_otp(phone, "login", code)
        except otp_service.OtpError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail)
    elif password:
        if not user or not verify_password(password, user.get("passwordHash", "")):
            raise HTTPException(status_code=401, detail="شماره موبایل یا رمز عبور نادرست است.")
    else:
        raise HTTPException(status_code=400, detail="کد تایید الزامی است.")
    return {"token": create_token(user), "user": safe_user(user)}


@app.get("/api/auth/me")
def me(current_user: dict = Depends(get_current_user)):
    return {"user": safe_user(current_user)}


REQUIRED_PROFILE_FIELDS = [
    ("name", "نام و نام خانوادگی"),
    ("phone", "شماره موبایل"),
    ("nationalId", "کد ملی"),
    ("birthDate", "تاریخ تولد"),
    ("gender", "جنسیت"),
    ("belt", "کمربند"),
    ("emergencyContact", "شماره تماس اضطراری"),
    ("address", "آدرس"),
]


@app.put("/api/profile")
def profile(
    background_tasks: BackgroundTasks,
    name: Optional[str] = Form(None),
    phone: Optional[str] = Form(None),
    email: Optional[str] = Form(None),
    birthDate: Optional[str] = Form(None),
    nationalId: Optional[str] = Form(None),
    gender: Optional[str] = Form(None),
    emergencyContact: Optional[str] = Form(None),
    address: Optional[str] = Form(None),
    belt: Optional[str] = Form(None),
    bio: Optional[str] = Form(None),
    agreementAccepted: Optional[str] = Form(None),
    removeAvatar: Optional[str] = Form(None),
    avatar: Optional[UploadFile] = File(None),
    insurancePhoto: Optional[UploadFile] = File(None),
    medicalLetterPhoto: Optional[UploadFile] = File(None),
    current_user: dict = Depends(get_current_user),
):
    db = read_db()
    user = next((item for item in db["users"] if item["id"] == current_user["id"]), None)
    became_pending = False
    field_limits = {"name": 100, "phone": 20, "email": 120, "birthDate": 40, "nationalId": 20, "gender": 30, "emergencyContact": 30, "address": 300, "belt": 40, "bio": 1000}
    for key, value in {"name": name, "phone": phone, "email": email, "birthDate": birthDate, "nationalId": nationalId, "gender": gender, "emergencyContact": emergencyContact, "address": address, "belt": belt, "bio": bio}.items():
        if value is not None:
            clean = clean_text(value, field_limits[key], key)
            user[key] = clean.translate(DIGITS) if key in {"phone", "nationalId", "emergencyContact"} else clean
    if agreementAccepted is not None:
        user["agreementAccepted"] = str(agreementAccepted).lower() in {"true", "1", "yes", "on"}
    if avatar and avatar.filename:
        user["avatar"] = save_upload(avatar, "avatars", ("image/",))
    if removeAvatar == "true":
        user["avatar"] = ""
    if insurancePhoto and insurancePhoto.filename:
        user["insurancePhoto"] = save_upload(insurancePhoto, "documents", ("image/",))
    if medicalLetterPhoto and medicalLetterPhoto.filename:
        user["medicalLetterPhoto"] = save_upload(medicalLetterPhoto, "documents", ("image/",))

    if not re.match(r"^09\d{9}$", user["phone"]):
        raise HTTPException(status_code=400, detail="شماره موبایل معتبر نیست.")
    if any(item["phone"] == user["phone"] and item["id"] != user["id"] for item in db["users"]):
        raise HTTPException(status_code=409, detail="این شماره موبایل قبلاً استفاده شده است.")

    if user.get("role") != "admin":
        missing = [label for key, label in REQUIRED_PROFILE_FIELDS if not str(user.get(key, "")).strip()]
        if not user.get("insurancePhoto"):
            missing.append("عکس بیمه ورزشی")
        if not user.get("medicalLetterPhoto"):
            missing.append("عکس نامه پزشکی")
        if not user.get("agreementAccepted"):
            missing.append("موافقت با تعهدنامه و قوانین باشگاه")
        if missing:
            raise HTTPException(status_code=400, detail="تکمیل پروفایل ممکن نشد؛ موارد الزامی زیر را وارد کنید: " + "، ".join(missing))
        if user.get("registrationStatus") in {"incomplete", "rejected"}:
            user["registrationStatus"] = "pending"
            user["rejectionReason"] = ""
            user["submittedAt"] = now_iso()
            became_pending = True
    else:
        user["registrationStatus"] = "approved"

    write_db(db)
    if became_pending:
        background_tasks.add_task(notifications.notify_admin_new_registration, user.get("name", ""), user.get("phone", ""))
    return {"user": safe_user(user)}



@app.put("/api/profile/password")
def change_password(payload: dict, current_user: dict = Depends(get_current_user)):
    current_password = clean_text(payload.get("currentPassword"), 72, "رمز عبور فعلی")
    new_password = clean_text(payload.get("newPassword"), 72, "رمز عبور جدید")
    if len(new_password.encode("utf-8")) > 72:
        raise HTTPException(status_code=400, detail="رمز عبور جدید خیلی بلند است.")
    if not verify_password(current_password, current_user.get("passwordHash", "")):
        raise HTTPException(status_code=400, detail="رمز عبور فعلی نادرست است.")
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="رمز عبور جدید باید حداقل ۸ کاراکتر باشد.")
    if verify_password(new_password, current_user.get("passwordHash", "")):
        raise HTTPException(status_code=400, detail="رمز عبور جدید باید با رمز عبور فعلی متفاوت باشد.")
    db = read_db()
    user = next((item for item in db["users"] if item["id"] == current_user["id"]), None)
    if not user:
        raise HTTPException(status_code=404, detail="کاربر یافت نشد.")
    user["passwordHash"] = hash_password(new_password)
    user["passwordManaged"] = True
    write_db(db)
    return {"ok": True, "message": "رمز عبور با موفقیت تغییر یافت."}


@app.get("/api/enrollments")
def enrollments(current_user: dict = Depends(get_current_user)):
    return [item for item in read_db()["enrollments"] if item["userId"] == current_user["id"]]


@app.post("/api/enrollments")
def add_enrollment(payload: dict, current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != "admin" and current_user.get("registrationStatus") != "approved":
        if current_user.get("registrationStatus") == "rejected":
            raise HTTPException(status_code=403, detail="ثبت‌نام شما توسط ادمین رد شده است؛ لطفاً پروفایل را اصلاح و دوباره ارسال کنید.")
        raise HTTPException(status_code=403, detail="تا زمانی که ادمین ثبت‌نام شما را تأیید نکند، امکان ثبت‌نام در کلاس وجود ندارد.")
    class_id, db = clean_text(payload.get("classId"), 64, "کلاس"), read_db()
    class_item = next((item for item in db["classes"] if item["id"] == class_id), None)
    if not class_item:
        raise HTTPException(status_code=404, detail="کلاس یافت نشد.")
    if any(item["userId"] == current_user["id"] and item["classId"] == class_id for item in db["enrollments"]):
        raise HTTPException(status_code=409, detail="شما قبلاً در این کلاس ثبت‌نام کرده‌اید.")
    count = class_item.get("enrolled", 0) + len([item for item in db["enrollments"] if item["classId"] == class_id and item.get("status", "active") == "active"])
    if count >= class_item["capacity"]:
        raise HTTPException(status_code=400, detail="ظرفیت این کلاس تکمیل است.")
    item = {"id": uid("enr"), "userId": current_user["id"], "classId": class_id, "status": "active", "enrolledAt": now_iso(), "createdAt": now_iso()}
    db["enrollments"].append(item)
    write_db(db)
    return item


@app.delete("/api/enrollments/{class_id}")
def remove_enrollment(class_id: str, current_user: dict = Depends(get_current_user)):
    db, before = read_db(), 0
    before = len(db["enrollments"])
    db["enrollments"] = [item for item in db["enrollments"] if not (item["userId"] == current_user["id"] and item["classId"] == class_id)]
    if len(db["enrollments"]) == before:
        raise HTTPException(status_code=404, detail="ثبت‌نام یافت نشد.")
    write_db(db)
    return {"ok": True}


@app.get("/api/payments")
def payments(current_user: dict = Depends(get_current_user)):
    return sorted([item for item in read_db()["payments"] if item["userId"] == current_user["id"]], key=lambda item: item.get("createdAt", ""), reverse=True)


@app.post("/api/payments")
def add_payment(background_tasks: BackgroundTasks, amount: int = Form(...), month: str = Form(...), classId: str = Form(...), sessions: Optional[int] = Form(None), description: Optional[str] = Form(""), receipt: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    db = read_db()
    month_label, month_key = fee_month(month)
    enrollment = next((item for item in db["enrollments"] if item["userId"] == current_user["id"] and item["classId"] == classId and item.get("status", "active") == "active"), None)
    class_item = next((item for item in db["classes"] if item["id"] == classId), None)
    if not enrollment or not class_item:
        raise HTTPException(status_code=400, detail="برای پرداخت شهریه باید در این کلاس ثبت‌نام فعال داشته باشید.")
    if month_key < enrollment_month_key(enrollment.get("enrolledAt") or enrollment.get("createdAt", "")):
        raise HTTPException(status_code=400, detail="پرداخت شهریه فقط از ماه ثبت‌نام در کلاس امکان‌پذیر است.")
    if month_key > current_month_key() + 5:
        raise HTTPException(status_code=400, detail="شهریه حداکثر تا ۵ ماه آینده قابل پرداخت است.")
    fee_type = class_item.get("feeType", "monthly")
    if fee_type == "session":
        if sessions is None or sessions < 1 or sessions > 100:
            raise HTTPException(status_code=400, detail="تعداد جلسات را به‌درستی وارد کنید (۱ تا ۱۰۰ جلسه).")
        expected_amount = int(class_item["price"]) * sessions
        amount_error = f"مبلغ پرداخت باید دقیقاً برابر با شهریه {sessions} جلسه باشد."
    else:
        sessions = None
        expected_amount = int(class_item["price"])
        amount_error = "مبلغ شهریه باید دقیقاً برابر با شهریه ماهانه این کلاس باشد."
    if amount != expected_amount:
        raise HTTPException(status_code=400, detail=amount_error)
    if any(item["userId"] == current_user["id"] and item.get("classId") == classId and item.get("monthKey") == month_key and item.get("sessions") == sessions and item.get("status") != "rejected" for item in db["payments"]):
        raise HTTPException(status_code=409, detail="برای این کلاس و ماه، رسید دیگری در حال بررسی یا تایید شده است.")
    item = {"id": uid("pay"), "userId": current_user["id"], "athleteName": current_user.get("name", ""), "athletePhone": current_user.get("phone", ""), "classId": classId, "classTitle": class_item.get("title", ""), "amount": amount, "sessions": sessions, "month": month_label, "monthKey": month_key, "description": clean_text(description, 500, "توضیحات"), "receiptName": receipt.filename or "receipt", "receiptUrl": save_upload(receipt, "receipts", ("image/", "application/pdf")), "status": "pending", "createdAt": now_iso()}
    db["payments"].insert(0, item)
    write_db(db)
    background_tasks.add_task(notifications.notify_admin_new_payment, current_user.get("name", ""), amount, month_label)
    return item


def admin_data():
    db = read_db()
    users, class_items = {item["id"]: item for item in db["users"]}, {item["id"]: item for item in db["classes"]}
    return db, users, class_items


@app.get("/api/admin/summary")
def admin_summary(current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    return {"athletes": len([item for item in db["users"] if item.get("role") != "admin"]), "classes": len(db["classes"]), "activeEnrollments": len([item for item in db["enrollments"] if item.get("status", "active") == "active"]), "pendingPayments": len([item for item in db["payments"] if item.get("status") == "pending"]), "approvedRevenue": sum(int(item.get("amount", 0)) for item in db["payments"] if item.get("status") == "approved"), "newMessages": len([item for item in db["contactMessages"] if item.get("status") == "new"]), "pendingRegistrations": len([item for item in db["users"] if item.get("role") != "admin" and item.get("registrationStatus") == "pending"])}


@app.get("/api/admin/users")
def admin_users(current_admin: dict = Depends(get_current_admin)):
    db, _, class_items = admin_data()
    users = []
    for user in db["users"]:
        joined = [item for item in db["enrollments"] if item["userId"] == user["id"]]
        paid = [item for item in db["payments"] if item["userId"] == user["id"] and item.get("status") == "approved"]
        users.append({**safe_user(user), "enrollments": [{**item, "classTitle": class_items.get(item["classId"], {}).get("title", "-")} for item in joined], "approvedMonths": [{"classId": item.get("classId"), "classTitle": class_items.get(item.get("classId"), {}).get("title", "-"), "month": item.get("month")} for item in paid]})
    return sorted(users, key=lambda item: item.get("createdAt", ""), reverse=True)


@app.patch("/api/admin/users/{user_id}/registration")
def review_registration(user_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    status_value = clean_text(payload.get("status"), 20, "وضعیت تأیید")
    if status_value not in {"approved", "rejected"}:
        raise HTTPException(status_code=400, detail="وضعیت تأیید معتبر نیست.")
    db = read_db()
    user = next((item for item in db["users"] if item["id"] == user_id), None)
    if not user or user.get("role") == "admin":
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    if user.get("registrationStatus") != "pending":
        raise HTTPException(status_code=400, detail="این ورزشکار درخواست در انتظار تأیید ندارد.")
    user["registrationStatus"] = status_value
    user["rejectionReason"] = "" if status_value == "approved" else clean_text(payload.get("reason"), 500, "دلیل رد") or "لطفاً اطلاعات یا مدارک خود را اصلاح و دوباره ارسال کنید."
    user["reviewedAt"] = now_iso()
    user["reviewedBy"] = current_admin.get("name", "ادمین باشگاه")
    write_db(db)
    return {"user": safe_user(user), "message": "ثبت‌نام ورزشکار تأیید شد." if status_value == "approved" else "ثبت‌نام ورزشکار رد شد."}


@app.get("/api/admin/users/{user_id}/agreement", response_class=HTMLResponse)
def download_athlete_agreement(user_id: str, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    user = next((item for item in db["users"] if item["id"] == user_id and item.get("role") != "admin"), None)
    if not user:
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    html = build_agreement_html(user, bool(user.get("agreementAccepted")))
    return HTMLResponse(content=html, headers={"Content-Disposition": 'attachment; filename="agreement-athlete.html"'})


@app.delete("/api/admin/users/{user_id}/enrollments/{class_id}")
def admin_remove_enrollment(user_id: str, class_id: str, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    user = next((item for item in db["users"] if item["id"] == user_id and item.get("role") != "admin"), None)
    if not user:
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    before = len(db["enrollments"])
    db["enrollments"] = [item for item in db["enrollments"] if not (item["userId"] == user_id and item["classId"] == class_id)]
    if len(db["enrollments"]) == before:
        raise HTTPException(status_code=404, detail="ثبت‌نام این ورزشکار در این کلاس یافت نشد.")
    write_db(db)
    return {"ok": True}


@app.delete("/api/admin/users/{user_id}")
def admin_delete_user(user_id: str, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    user = next((item for item in db["users"] if item["id"] == user_id), None)
    if not user:
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    if user.get("role") == "admin":
        raise HTTPException(status_code=400, detail="حذف حساب ادمین امکان‌پذیر نیست.")
    urls = [user.get(key) for key in ("avatar", "insurancePhoto", "medicalLetterPhoto")]
    class_titles = {item["id"]: item.get("title", "") for item in db["classes"]}
    for payment in db["payments"]:
        if payment.get("userId") == user_id:
            payment.setdefault("athleteName", user.get("name", ""))
            payment.setdefault("athletePhone", user.get("phone", ""))
            payment.setdefault("classTitle", class_titles.get(payment.get("classId"), "کلاس نامشخص"))
    db["users"] = [item for item in db["users"] if item["id"] != user_id]
    db["enrollments"] = [item for item in db["enrollments"] if item["userId"] != user_id]
    # رسیدها و فایل‌های آن‌ها پس از حذف ورزشکار حفظ می‌شوند
    write_db(db)
    delete_uploads(urls)
    return {"ok": True}


@app.get("/api/admin/admins")
def admin_admins(current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    admins = [
        {"id": item["id"], "name": item.get("name", ""), "phone": item.get("phone", ""), "avatar": item.get("avatar", ""), "createdAt": item.get("createdAt", "")}
        for item in db["users"] if item.get("role") == "admin"
    ]
    return sorted(admins, key=lambda item: item["phone"] != MAIN_ADMIN_PHONE)


@app.delete("/api/admin/admins/{admin_id}")
def delete_admin(admin_id: str, current_admin: dict = Depends(get_current_admin)):
    if current_admin.get("phone") != MAIN_ADMIN_PHONE:
        raise HTTPException(status_code=403, detail="شما این دسترسی را ندارید.")
    db = read_db()
    target = next((item for item in db["users"] if item["id"] == admin_id and item.get("role") == "admin"), None)
    if not target:
        raise HTTPException(status_code=404, detail="ادمین یافت نشد.")
    if target.get("phone") == MAIN_ADMIN_PHONE:
        raise HTTPException(status_code=400, detail="حذف ادمین اصلی امکان‌پذیر نیست.")
    db["users"] = [item for item in db["users"] if item["id"] != admin_id]
    write_db(db)
    delete_uploads([target.get("avatar", "")])
    return {"ok": True}


@app.post("/api/admin/admins")
def create_admin(payload: dict, current_admin: dict = Depends(get_current_admin)):
    if current_admin.get("phone") != MAIN_ADMIN_PHONE:
        raise HTTPException(status_code=403, detail="شما این دسترسی را ندارید.")
    name = clean_text(payload.get("name"), 100, "نام")
    phone = clean_text(payload.get("phone"), 20, "شماره موبایل").translate(DIGITS)
    password = clean_text(payload.get("password"), 72, "رمز عبور")
    if not name or not re.match(r"^09\d{9}$", phone) or len(password) < 8 or len(password.encode("utf-8")) > 72:
        raise HTTPException(status_code=400, detail="نام، شماره موبایل معتبر و رمز عبور حداقل ۸ کاراکتر الزامی است.")
    db = read_db()
    if any(user.get("phone") == phone for user in db["users"]):
        raise HTTPException(status_code=409, detail="این شماره موبایل قبلاً ثبت شده است.")
    user = {
        "id": uid("usr"),
        "name": name,
        "phone": phone,
        "email": clean_text(payload.get("email"), 120, "ایمیل"),
        "passwordHash": hash_password(password),
        "role": "admin",
        "birthDate": "",
        "nationalId": "",
        "gender": "",
        "emergencyContact": "",
        "address": "",
        "belt": "",
        "avatar": "",
        "bio": "",
        "createdAt": now_iso(),
    }
    db["users"].append(user)
    write_db(db)
    return {"user": safe_user(user), "message": "ادمین جدید با موفقیت اضافه شد."}


@app.get("/api/admin/payments")
def admin_payments(current_admin: dict = Depends(get_current_admin)):
    db, users, class_items = admin_data()
    return sorted([{**item, "athleteName": item.get("athleteName") or users.get(item["userId"], {}).get("name", "کاربر حذف‌شده"), "athletePhone": item.get("athletePhone") or users.get(item["userId"], {}).get("phone", ""), "classTitle": item.get("classTitle") or class_items.get(item.get("classId"), {}).get("title", "کلاس نامشخص")} for item in db["payments"]], key=lambda item: item.get("createdAt", ""), reverse=True)


@app.patch("/api/admin/payments/{payment_id}")
def review_payment(payment_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    if clean_text(payload.get("status"), 20, "وضعیت بررسی") not in {"approved", "rejected"}:
        raise HTTPException(status_code=400, detail="وضعیت بررسی معتبر نیست.")
    db = read_db()
    payment = next((item for item in db["payments"] if item["id"] == payment_id), None)
    if not payment:
        raise HTTPException(status_code=404, detail="رسید پرداخت یافت نشد.")
    payment.update({"status": payload["status"], "reviewedAt": now_iso(), "reviewedBy": current_admin["id"], "adminNote": clean_text(payload.get("adminNote"), 500, "یادداشت ادمین")})
    write_db(db)
    return payment


def valid_class(payload: dict) -> dict:
    keys = ("title", "level", "coach", "days", "time", "ageRange", "description", "color")
    item = {key: clean_text(payload.get(key), 400, key) for key in keys}
    fee_type = clean_text(payload.get("feeType"), 20, "نوع شهریه") or "monthly"
    if fee_type not in {"monthly", "session"}:
        raise HTTPException(status_code=400, detail="نوع شهریه باید ماهانه یا جلسه‌ای باشد.")
    item["feeType"] = fee_type
    try:
        item["capacity"], item["price"] = int(payload.get("capacity")), int(payload.get("price"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="ظرفیت و شهریه باید عدد معتبر باشند.")
    if any(not item[key] for key in keys) or item["capacity"] < 1 or item["price"] < 1000 or not re.match(r"^#[0-9a-fA-F]{6}$", item["color"]):
        raise HTTPException(status_code=400, detail="اطلاعات کلاس معتبر نیست.")
    return item


@app.get("/api/admin/classes")
def admin_classes(current_admin: dict = Depends(get_current_admin)):
    return classes()


@app.post("/api/admin/classes")
def create_class(payload: dict, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = {"id": uid("cls"), **valid_class(payload), "enrolled": 0, "createdAt": now_iso()}
    db["classes"].append(item)
    write_db(db)
    return item


@app.put("/api/admin/classes/{class_id}")
def update_class(class_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = next((entry for entry in db["classes"] if entry["id"] == class_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="کلاس یافت نشد.")
    clean = valid_class(payload)
    occupancy = item.get("enrolled", 0) + len([entry for entry in db["enrollments"] if entry["classId"] == class_id and entry.get("status", "active") == "active"])
    if clean["capacity"] < occupancy:
        raise HTTPException(status_code=400, detail=f"ظرفیت نمی‌تواند کمتر از تعداد ثبت‌نام‌شده ({occupancy}) باشد.")
    item.update(clean)
    write_db(db)
    return item


@app.delete("/api/admin/classes/{class_id}")
def delete_class(class_id: str, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    classes_left = [item for item in db["classes"] if item["id"] != class_id]
    if len(classes_left) == len(db["classes"]):
        raise HTTPException(status_code=404, detail="کلاس یافت نشد.")
    class_title = next((c.get("title", "کلاس نامشخص") for c in db["classes"] if c["id"] == class_id), "کلاس نامشخص")
    for payment in db["payments"]:
        if payment.get("classId") == class_id:
            payment.setdefault("classTitle", class_title)
    before = len(db["enrollments"])
    db["classes"] = classes_left
    db["enrollments"] = [item for item in db["enrollments"] if item["classId"] != class_id]
    write_db(db)
    return {"ok": True, "removedEnrollments": before - len(db["enrollments"])}


@app.get("/api/admin/messages")
def admin_messages(current_admin: dict = Depends(get_current_admin)):
    return sorted(read_db()["contactMessages"], key=lambda item: item.get("createdAt", ""), reverse=True)


@app.patch("/api/admin/messages/{message_id}")
def update_message(message_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    if clean_text(payload.get("status"), 20, "وضعیت پیام") not in {"new", "read", "archived"}:
        raise HTTPException(status_code=400, detail="وضعیت پیام معتبر نیست.")
    db = read_db()
    message = next((item for item in db["contactMessages"] if item["id"] == message_id), None)
    if not message:
        raise HTTPException(status_code=404, detail="پیام یافت نشد.")
    message["status"] = payload["status"]
    write_db(db)
    return message


def valid_player(payload: dict):
    name = clean_text(payload.get("name"), 100, "نام ورزشکار")
    belt = clean_text(payload.get("belt"), 40, "کمربند")
    belt_color = clean_text(payload.get("beltColor"), 7, "رنگ کمربند") or "#17212b"
    age_group = clean_text(payload.get("ageGroup"), 40, "گروه سنی")
    photo = clean_text(payload.get("photo"), 200, "مسیر عکس")
    raw_medals = payload.get("medals", [])
    medals = []
    if isinstance(raw_medals, list):
        for item in raw_medals[:50]:
            if not isinstance(item, dict):
                continue
            kind = clean_text(item.get("kind"), 10, "نوع مدال")
            title = clean_text(item.get("title"), 150, "عنوان مدال")
            if kind in {"طلا", "نقره", "برنز"} and title:
                medals.append({"kind": kind, "title": title})
    if not name or not belt or not re.match(r"^#[0-9a-fA-F]{6}$", belt_color):
        raise HTTPException(status_code=400, detail="اطلاعات ورزشکار معتبر نیست.")
    if photo and not photo.startswith("/uploads/"):
        raise HTTPException(status_code=400, detail="مسیر عکس ورزشکار معتبر نیست.")
    return {
        "name": name,
        "belt": belt,
        "beltColor": belt_color,
        "ageGroup": age_group,
        "photo": photo,
        "medals": medals,
    }


@app.get("/api/admin/players")
def admin_players(current_admin: dict = Depends(get_current_admin)):
    return read_db()["players"]


@app.post("/api/admin/players")
def create_player(payload: dict, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = {"id": uid("plr"), **valid_player(payload)}
    db["players"].append(item)
    write_db(db)
    return item


@app.put("/api/admin/players/{player_id}")
def update_player(player_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = next((entry for entry in db["players"] if entry["id"] == player_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    old_photo = item.get("photo", "")
    item.update(valid_player(payload))
    if old_photo != item.get("photo"):
        delete_uploads([old_photo])
    write_db(db)
    return item


@app.post("/api/admin/players/{player_id}/photo")
def upload_player_photo(player_id: str, photo: UploadFile = File(...), current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = next((entry for entry in db["players"] if entry["id"] == player_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    url = save_upload(photo, "players", ("image/",))
    delete_uploads([item.get("photo", "")])
    item["photo"] = url
    write_db(db)
    return item


@app.delete("/api/admin/players/{player_id}/photo")
def delete_player_photo(player_id: str, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = next((entry for entry in db["players"] if entry["id"] == player_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    delete_uploads([item.get("photo", "")])
    item["photo"] = ""
    write_db(db)
    return item


@app.delete("/api/admin/players/{player_id}")
def delete_player(player_id: str, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    target = next((entry for entry in db["players"] if entry["id"] == player_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="ورزشکار یافت نشد.")
    delete_uploads([target.get("photo", "")])
    db["players"] = [entry for entry in db["players"] if entry["id"] != player_id]
    write_db(db)
    return {"ok": True}


def valid_club_achievement(payload: dict):
    title = clean_text(payload.get("title"), 200, "عنوان افتخار")
    year = clean_text(payload.get("year"), 12, "سال")
    photo = clean_text(payload.get("photo"), 200, "مسیر عکس")
    if not title:
        raise HTTPException(status_code=400, detail="عنوان افتخار الزامی است.")
    if photo and not photo.startswith("/uploads/"):
        raise HTTPException(status_code=400, detail="مسیر عکس افتخار معتبر نیست.")
    return {"title": title, "year": year, "photo": photo}


@app.get("/api/admin/club-achievements")
def admin_club_achievements(current_admin: dict = Depends(get_current_admin)):
    return read_db()["clubAchievements"]


@app.post("/api/admin/club-achievements")
def create_club_achievement(payload: dict, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = {"id": uid("cach"), **valid_club_achievement(payload)}
    db["clubAchievements"].append(item)
    write_db(db)
    return item


@app.put("/api/admin/club-achievements/{achievement_id}")
def update_club_achievement(achievement_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = next((entry for entry in db["clubAchievements"] if entry["id"] == achievement_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="افتخار یافت نشد.")
    old_photo = item.get("photo", "")
    item.update(valid_club_achievement(payload))
    if old_photo != item.get("photo"):
        delete_uploads([old_photo])
    write_db(db)
    return item


@app.post("/api/admin/club-achievements/{achievement_id}/photo")
def upload_club_achievement_photo(achievement_id: str, photo: UploadFile = File(...), current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    item = next((entry for entry in db["clubAchievements"] if entry["id"] == achievement_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="افتخار یافت نشد.")
    url = save_upload(photo, "achievements", ("image/",))
    delete_uploads([item.get("photo", "")])
    item["photo"] = url
    write_db(db)
    return item


@app.delete("/api/admin/club-achievements/{achievement_id}")
def delete_club_achievement(achievement_id: str, current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    target = next((entry for entry in db["clubAchievements"] if entry["id"] == achievement_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="افتخار یافت نشد.")
    delete_uploads([target.get("photo", "")])
    db["clubAchievements"] = [entry for entry in db["clubAchievements"] if entry["id"] != achievement_id]
    write_db(db)
    return {"ok": True}


@app.put("/api/admin/settings")
def update_settings(payload: dict, current_admin: dict = Depends(get_current_admin)):
    db, settings = read_db(), None
    settings = db["settings"]
    for key in ("clubName", "coachName", "phone", "mobile", "email", "address"):
        if key in payload:
            settings[key] = clean_text(payload[key], 300, key)
    if isinstance(payload.get("socials"), dict):
        settings["socials"] = {**settings.get("socials", {}), **{key: clean_text(value, 200, key) for key, value in payload["socials"].items() if key in {"instagram", "telegram"}}}
    write_db(db)
    return settings
