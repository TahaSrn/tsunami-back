import os
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .auth import create_token, get_current_admin, get_current_user, hash_password, safe_user, verify_password
from .db import BASE_DIR, UPLOADS_DIR, ensure_db, now_iso, read_db, uid, write_db

load_dotenv(BASE_DIR / ".env")
app = FastAPI(title="Tsunami TKD Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin
        for origin in [
            "https://tsunami-front.vercel.app",
            os.getenv("CLIENT_ORIGIN"),
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]
        if origin
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
ensure_db()
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def save_upload(file: UploadFile, folder: str, allowed: tuple[str, ...]) -> str:
    if not file.filename or not any((file.content_type or "").lower().startswith(prefix) for prefix in allowed):
        raise HTTPException(status_code=400, detail="فایل یا فرمت آن معتبر نیست.")
    data = file.file.read()
    if len(data) > (5 if folder == "receipts" else 2) * 1024 * 1024:
        raise HTTPException(status_code=400, detail="حجم فایل بیش از حد مجاز است.")
    directory = UPLOADS_DIR / folder
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{uid('file')}{Path(file.filename).suffix.lower() or '.bin'}"
    (directory / name).write_bytes(data)
    return f"/uploads/{folder}/{name}"


def fee_month(value: str) -> tuple[str, int]:
    parts = " ".join(str(value).strip().split()).translate(DIGITS).split(" ")
    if len(parts) != 2 or parts[0] not in MONTHS or not parts[1].isdigit() or not 1300 <= int(parts[1]) <= 1600:
        raise HTTPException(status_code=400, detail="ماه شهریه را به‌درستی انتخاب کنید.")
    return f"{parts[0]} {int(parts[1])}", int(parts[1]) * 12 + MONTHS.index(parts[0]) + 1


def enrollment_month_key(value: str) -> int:
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return 0
    starts = [(3, 21), (4, 21), (5, 22), (6, 22), (7, 23), (8, 23), (9, 23), (10, 23), (11, 22), (12, 22), (1, 21), (2, 20)]
    current = (date.month, date.day)
    index = next((i + 1 for i in range(11, -1, -1) if current >= starts[i]), 12)
    return (date.year - (621 if current >= (3, 21) else 622)) * 12 + index


def bootstrap_admin():
    db = read_db()
    if any(user.get("role") == "admin" for user in db["users"]):
        return
    phone, password = os.getenv("ADMIN_PHONE", "").strip(), os.getenv("ADMIN_PASSWORD", "")
    if phone:
        user = next((item for item in db["users"] if item.get("phone") == phone), None)
        if user:
            user["role"] = "admin"
        else:
            if len(password) < 8:
                raise RuntimeError("ADMIN_PASSWORD باید حداقل ۸ کاراکتر باشد.")
            db["users"].append({"id": uid("usr"), "name": os.getenv("ADMIN_NAME", "مدیر باشگاه"), "phone": phone, "email": "", "passwordHash": hash_password(password), "role": "admin", "birthDate": "", "nationalId": "", "gender": "", "emergencyContact": "", "address": "", "belt": "", "avatar": "", "bio": "", "createdAt": now_iso()})
        write_db(db)
    elif db["users"]:
        db["users"][0]["role"] = "admin"
        write_db(db)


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


@app.post("/api/contact")
def contact(payload: dict):
    name, phone, message = (str(payload.get(key, "")).strip() for key in ("name", "phone", "message"))
    if not name or not phone or not message:
        raise HTTPException(status_code=400, detail="نام، شماره تماس و پیام الزامی است.")
    db = read_db()
    db["contactMessages"].insert(0, {"id": uid("msg"), "name": name, "phone": phone, "message": message, "createdAt": now_iso(), "status": "new"})
    write_db(db)
    return {"ok": True, "message": "پیام شما با موفقیت ثبت شد."}


@app.post("/api/auth/register")
def register(payload: dict):
    name, phone, password = str(payload.get("name", "")).strip(), str(payload.get("phone", "")).strip(), str(payload.get("password", ""))
    if not name or not re.match(r"^09\d{9}$", phone) or len(password) < 4:
        raise HTTPException(status_code=400, detail="نام، شماره موبایل معتبر و رمز عبور حداقل ۴ کاراکتر الزامی است.")
    db = read_db()
    if any(user["phone"] == phone for user in db["users"]):
        raise HTTPException(status_code=409, detail="این شماره موبایل قبلاً ثبت شده است.")
    user = {"id": uid("usr"), "name": name, "phone": phone, "email": str(payload.get("email", "")).strip(), "passwordHash": hash_password(password), "role": "athlete", "birthDate": "", "nationalId": "", "gender": "", "emergencyContact": "", "address": "", "belt": "", "avatar": "", "bio": "", "createdAt": now_iso()}
    db["users"].append(user)
    write_db(db)
    return {"token": create_token(user), "user": safe_user(user)}


@app.post("/api/auth/login")
def login(payload: dict):
    phone, password = str(payload.get("phone", "")).strip(), str(payload.get("password", ""))
    user = next((item for item in read_db()["users"] if item["phone"] == phone), None)
    if not user or not verify_password(password, user.get("passwordHash", "")):
        raise HTTPException(status_code=401, detail="شماره موبایل یا رمز عبور نادرست است.")
    return {"token": create_token(user), "user": safe_user(user)}


@app.get("/api/auth/me")
def me(current_user: dict = Depends(get_current_user)):
    return {"user": safe_user(current_user)}


@app.put("/api/profile")
def profile(name: Optional[str] = Form(None), phone: Optional[str] = Form(None), email: Optional[str] = Form(None), birthDate: Optional[str] = Form(None), nationalId: Optional[str] = Form(None), gender: Optional[str] = Form(None), emergencyContact: Optional[str] = Form(None), address: Optional[str] = Form(None), belt: Optional[str] = Form(None), bio: Optional[str] = Form(None), removeAvatar: Optional[str] = Form(None), avatar: Optional[UploadFile] = File(None), current_user: dict = Depends(get_current_user)):
    db = read_db()
    user = next((item for item in db["users"] if item["id"] == current_user["id"]), None)
    for key, value in {"name": name, "phone": phone, "email": email, "birthDate": birthDate, "nationalId": nationalId, "gender": gender, "emergencyContact": emergencyContact, "address": address, "belt": belt, "bio": bio}.items():
        if value is not None:
            user[key] = str(value).strip()
    if not re.match(r"^09\d{9}$", user["phone"]):
        raise HTTPException(status_code=400, detail="شماره موبایل معتبر نیست.")
    if any(item["phone"] == user["phone"] and item["id"] != user["id"] for item in db["users"]):
        raise HTTPException(status_code=409, detail="این شماره موبایل قبلاً استفاده شده است.")
    if avatar and avatar.filename:
        user["avatar"] = save_upload(avatar, "avatars", ("image/",))
    if removeAvatar == "true":
        user["avatar"] = ""
    write_db(db)
    return {"user": safe_user(user)}


@app.put("/api/profile/password")
def change_password(payload: dict, current_user: dict = Depends(get_current_user)):
    current_password = str(payload.get("currentPassword", ""))
    new_password = str(payload.get("newPassword", ""))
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
    write_db(db)
    return {"ok": True, "message": "رمز عبور با موفقیت تغییر یافت."}


@app.get("/api/enrollments")
def enrollments(current_user: dict = Depends(get_current_user)):
    return [item for item in read_db()["enrollments"] if item["userId"] == current_user["id"]]


@app.post("/api/enrollments")
def add_enrollment(payload: dict, current_user: dict = Depends(get_current_user)):
    class_id, db = str(payload.get("classId", "")), read_db()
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
def add_payment(amount: int = Form(...), month: str = Form(...), classId: str = Form(...), description: Optional[str] = Form(""), receipt: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    db = read_db()
    month_label, month_key = fee_month(month)
    enrollment = next((item for item in db["enrollments"] if item["userId"] == current_user["id"] and item["classId"] == classId and item.get("status", "active") == "active"), None)
    class_item = next((item for item in db["classes"] if item["id"] == classId), None)
    if not enrollment or not class_item:
        raise HTTPException(status_code=400, detail="برای پرداخت شهریه باید در این کلاس ثبت‌نام فعال داشته باشید.")
    if month_key < enrollment_month_key(enrollment.get("enrolledAt") or enrollment.get("createdAt", "")):
        raise HTTPException(status_code=400, detail="پرداخت شهریه فقط از ماه ثبت‌نام در کلاس امکان‌پذیر است.")
    if amount < int(class_item["price"]):
        raise HTTPException(status_code=400, detail="مبلغ شهریه از مبلغ ماهانه کلاس کمتر است.")
    if any(item["userId"] == current_user["id"] and item.get("classId") == classId and item.get("monthKey") == month_key and item.get("status") != "rejected" for item in db["payments"]):
        raise HTTPException(status_code=409, detail="برای این کلاس و ماه، رسید دیگری در حال بررسی یا تایید شده است.")
    item = {"id": uid("pay"), "userId": current_user["id"], "classId": classId, "amount": amount, "month": month_label, "monthKey": month_key, "description": (description or "").strip(), "receiptName": receipt.filename or "receipt", "receiptUrl": save_upload(receipt, "receipts", ("image/", "application/pdf")), "status": "pending", "createdAt": now_iso()}
    db["payments"].insert(0, item)
    write_db(db)
    return item


def admin_data():
    db = read_db()
    users, class_items = {item["id"]: item for item in db["users"]}, {item["id"]: item for item in db["classes"]}
    return db, users, class_items


@app.get("/api/admin/summary")
def admin_summary(current_admin: dict = Depends(get_current_admin)):
    db = read_db()
    return {"athletes": len([item for item in db["users"] if item.get("role") != "admin"]), "classes": len(db["classes"]), "activeEnrollments": len([item for item in db["enrollments"] if item.get("status", "active") == "active"]), "pendingPayments": len([item for item in db["payments"] if item.get("status") == "pending"]), "approvedRevenue": sum(int(item.get("amount", 0)) for item in db["payments"] if item.get("status") == "approved"), "newMessages": len([item for item in db["contactMessages"] if item.get("status") == "new"])}


@app.get("/api/admin/users")
def admin_users(current_admin: dict = Depends(get_current_admin)):
    db, _, class_items = admin_data()
    users = []
    for user in db["users"]:
        joined = [item for item in db["enrollments"] if item["userId"] == user["id"]]
        paid = [item for item in db["payments"] if item["userId"] == user["id"] and item.get("status") == "approved"]
        users.append({**safe_user(user), "enrollments": [{**item, "classTitle": class_items.get(item["classId"], {}).get("title", "-")} for item in joined], "approvedMonths": [{"classId": item.get("classId"), "classTitle": class_items.get(item.get("classId"), {}).get("title", "-"), "month": item.get("month")} for item in paid]})
    return sorted(users, key=lambda item: item.get("createdAt", ""), reverse=True)


@app.post("/api/admin/admins")
def create_admin(payload: dict, current_admin: dict = Depends(get_current_admin)):
    name = str(payload.get("name", "")).strip()
    phone = str(payload.get("phone", "")).strip()
    password = str(payload.get("password", ""))
    if not name or not re.match(r"^09\d{9}$", phone) or len(password) < 8:
        raise HTTPException(status_code=400, detail="نام، شماره موبایل معتبر و رمز عبور حداقل ۸ کاراکتر الزامی است.")
    db = read_db()
    if any(user.get("phone") == phone for user in db["users"]):
        raise HTTPException(status_code=409, detail="این شماره موبایل قبلاً ثبت شده است.")
    user = {
        "id": uid("usr"),
        "name": name,
        "phone": phone,
        "email": str(payload.get("email", "")).strip(),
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
    return sorted([{**item, "athleteName": users.get(item["userId"], {}).get("name", "کاربر حذف‌شده"), "athletePhone": users.get(item["userId"], {}).get("phone", ""), "classTitle": class_items.get(item.get("classId"), {}).get("title", "کلاس نامشخص")} for item in db["payments"]], key=lambda item: item.get("createdAt", ""), reverse=True)


@app.patch("/api/admin/payments/{payment_id}")
def review_payment(payment_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    if payload.get("status") not in {"approved", "rejected"}:
        raise HTTPException(status_code=400, detail="وضعیت بررسی معتبر نیست.")
    db = read_db()
    payment = next((item for item in db["payments"] if item["id"] == payment_id), None)
    if not payment:
        raise HTTPException(status_code=404, detail="رسید پرداخت یافت نشد.")
    payment.update({"status": payload["status"], "reviewedAt": now_iso(), "reviewedBy": current_admin["id"], "adminNote": str(payload.get("adminNote", "")).strip()[:500]})
    write_db(db)
    return payment


def valid_class(payload: dict) -> dict:
    keys = ("title", "level", "coach", "days", "time", "ageRange", "description", "color")
    item = {key: str(payload.get(key, "")).strip() for key in keys}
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
    if any(item["classId"] == class_id for item in db["enrollments"]):
        raise HTTPException(status_code=400, detail="کلاس دارای ورزشکار را حذف نکنید؛ آن را ویرایش کنید.")
    classes_left = [item for item in db["classes"] if item["id"] != class_id]
    if len(classes_left) == len(db["classes"]):
        raise HTTPException(status_code=404, detail="کلاس یافت نشد.")
    db["classes"] = classes_left
    write_db(db)
    return {"ok": True}


@app.get("/api/admin/messages")
def admin_messages(current_admin: dict = Depends(get_current_admin)):
    return sorted(read_db()["contactMessages"], key=lambda item: item.get("createdAt", ""), reverse=True)


@app.patch("/api/admin/messages/{message_id}")
def update_message(message_id: str, payload: dict, current_admin: dict = Depends(get_current_admin)):
    if payload.get("status") not in {"new", "read", "archived"}:
        raise HTTPException(status_code=400, detail="وضعیت پیام معتبر نیست.")
    db = read_db()
    message = next((item for item in db["contactMessages"] if item["id"] == message_id), None)
    if not message:
        raise HTTPException(status_code=404, detail="پیام یافت نشد.")
    message["status"] = payload["status"]
    write_db(db)
    return message


@app.put("/api/admin/settings")
def update_settings(payload: dict, current_admin: dict = Depends(get_current_admin)):
    db, settings = read_db(), None
    settings = db["settings"]
    for key in ("clubName", "coachName", "phone", "mobile", "email", "address"):
        if key in payload:
            settings[key] = str(payload[key]).strip()
    if isinstance(payload.get("socials"), dict):
        settings["socials"] = {**settings.get("socials", {}), **{key: str(value).strip() for key, value in payload["socials"].items() if key in {"instagram", "telegram"}}}
    write_db(db)
    return settings
