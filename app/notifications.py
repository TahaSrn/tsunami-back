import asyncio
import logging
import os
import re

from .db import get_meta, read_db, set_meta
from .jalali import current_month_key, enrollment_month_key, jalali_today, month_name_from_key, parse_jalali_date, tehran_now
from .sms import SmsError, send_pattern

logger = logging.getLogger(__name__)
PHONE_RE = re.compile(r"^09\d{9}$")
DAILY_RUN_HOUR = 9
SCHEDULER_INTERVAL_SECONDS = 60


def _body_id(env_name: str) -> str:
    return os.getenv(env_name, "").strip()


def _pattern_ready(env_name: str) -> bool:
    return bool(os.getenv("MELIPAYAMAK_OTP_KEY", "").strip() and _body_id(env_name))


def _admin_phone() -> str:
    return (os.getenv("ADMIN_SMS_PHONE", "").strip() or os.getenv("ADMIN_PHONE", "").strip())


def _send_pattern_logged(phone: str, env_name: str, args: list, context: str) -> bool:
    if not _pattern_ready(env_name):
        logger.warning("SMS pattern %s is not configured; skipped %s", env_name, context)
        return False
    try:
        send_pattern(phone, _body_id(env_name), args)
        return True
    except SmsError as error:
        logger.error("SMS %s to %s failed: %s", context, phone, error.detail)
        return False
    except Exception:
        logger.exception("Unexpected SMS error for %s to %s", context, phone)
        return False


def notify_admin_new_registration(name: str, phone: str) -> None:
    admin_phone = _admin_phone()
    if not PHONE_RE.match(admin_phone):
        logger.warning("Admin SMS phone is not configured or invalid; skipped new registration notification")
        return
    _send_pattern_logged(
        admin_phone,
        "MELIPAYAMAK_ADMIN_REG_BODY_ID",
        [str(name or "").strip() or "ورزشکار", str(phone or "").strip() or "-"],
        "admin new registration",
    )


def notify_admin_new_payment(name: str, amount: int, month: str) -> None:
    admin_phone = _admin_phone()
    if not PHONE_RE.match(admin_phone):
        logger.warning("Admin SMS phone is not configured or invalid; skipped new payment notification")
        return
    _send_pattern_logged(
        admin_phone,
        "MELIPAYAMAK_ADMIN_PAY_BODY_ID",
        [str(name or "").strip() or "ورزشکار", str(int(amount or 0)), str(month or "").strip()],
        "admin new payment",
    )


def _unpaid_user_ids(db: dict, month_key: int) -> set:
    monthly_classes = {item["id"] for item in db["classes"] if item.get("feeType", "monthly") == "monthly"}
    covered = {
        (item.get("userId"), item.get("classId"))
        for item in db["payments"]
        if item.get("monthKey") == month_key and item.get("status") != "rejected"
    }
    unpaid = set()
    for enrollment in db["enrollments"]:
        if enrollment.get("status", "active") != "active":
            continue
        class_id = enrollment.get("classId")
        if class_id not in monthly_classes:
            continue
        user_id = enrollment.get("userId")
        if not user_id or (user_id, class_id) in covered:
            continue
        if enrollment_month_key(enrollment.get("enrolledAt") or enrollment.get("createdAt", "")) > month_key:
            continue
        unpaid.add(user_id)
    return unpaid


def run_fee_reminders(now=None) -> int:
    if not _pattern_ready("MELIPAYAMAK_FEE_BODY_ID"):
        logger.warning("Fee reminder SMS pattern is not configured; skipped")
        return 0
    current_key = current_month_key(now)
    month_marker = f"job:fee:{current_key}"
    if get_meta(month_marker):
        return 0
    previous_key = current_key - 1
    month_name = month_name_from_key(previous_key)
    db = read_db()
    users = {item["id"]: item for item in db["users"]}
    sent = 0
    for user_id in _unpaid_user_ids(db, previous_key):
        user = users.get(user_id)
        if not user or user.get("role") == "admin":
            continue
        phone = str(user.get("phone", "")).strip()
        if not PHONE_RE.match(phone):
            continue
        user_marker = f"sms:fee:{user_id}:{previous_key}"
        if get_meta(user_marker):
            continue
        name = str(user.get("name", "")).strip() or "ورزشکار"
        if _send_pattern_logged(phone, "MELIPAYAMAK_FEE_BODY_ID", [name, month_name], f"fee reminder {user_id}"):
            set_meta(user_marker, "1")
            sent += 1
    set_meta(month_marker, "1")
    return sent


def run_birthday_greetings(now=None) -> int:
    if not _pattern_ready("MELIPAYAMAK_BIRTHDAY_BODY_ID"):
        logger.warning("Birthday SMS pattern is not configured; skipped")
        return 0
    jy, jm, jd = jalali_today(now)
    db = read_db()
    sent = 0
    for user in db["users"]:
        if user.get("role") == "admin":
            continue
        phone = str(user.get("phone", "")).strip()
        if not PHONE_RE.match(phone):
            continue
        parsed = parse_jalali_date(user.get("birthDate", ""))
        if not parsed or (parsed[1], parsed[2]) != (jm, jd):
            continue
        marker = f"sms:birthday:{user['id']}:{jy}"
        if get_meta(marker):
            continue
        name = str(user.get("name", "")).strip() or "ورزشکار"
        if _send_pattern_logged(phone, "MELIPAYAMAK_BIRTHDAY_BODY_ID", [name], f"birthday {user['id']}"):
            set_meta(marker, "1")
            sent += 1
    return sent


def run_daily_tasks(now=None) -> dict:
    current = now or tehran_now()
    jy, jm, jd = jalali_today(current)
    daily_marker = f"job:daily:{jy:04d}-{jm:02d}-{jd:02d}"
    if get_meta(daily_marker):
        return {"skipped": True}
    fee_sent = run_fee_reminders(current)
    birthday_sent = run_birthday_greetings(current)
    set_meta(daily_marker, "1")
    return {"feeReminders": fee_sent, "birthdayGreetings": birthday_sent}


async def _scheduler_loop() -> None:
    while True:
        try:
            now = tehran_now()
            if now.hour >= DAILY_RUN_HOUR:
                await asyncio.to_thread(run_daily_tasks, now)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("SMS scheduler cycle failed")
        await asyncio.sleep(SCHEDULER_INTERVAL_SECONDS)


def start_scheduler() -> asyncio.Task:
    return asyncio.create_task(_scheduler_loop())


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if not task:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
