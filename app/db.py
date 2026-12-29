import copy
import re
import json
import sqlite3
import threading
from pathlib import Path
from datetime import datetime, timedelta, timezone
import secrets

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "db.sqlite3"
LEGACY_DB_PATH = DATA_DIR / "db.json"
UPLOADS_DIR = BASE_DIR / "uploads"

COLLECTIONS = ("users", "classes", "enrollments", "payments", "contactMessages", "players", "clubAchievements")
_init_lock = threading.Lock()
_write_lock = threading.Lock()
_local = threading.local()

DEFAULT_DATA = {
    "users": [],
    "enrollments": [],
    "payments": [],
    "contactMessages": [],
    "classes": [
        {
            "id": "c1",
            "title": "تکواندو کودکان",
            "level": "مبتدی",
            "coach": "استاد نسترن احمدی",
            "days": "شنبه و دوشنبه",
            "time": "۱۶:۰۰ تا ۱۷:۳۰",
            "capacity": 20,
            "enrolled": 14,
            "price": 850000,
            "ageRange": "۷ تا ۱۲ سال",
            "description": "آموزش اصول پایه، هماهنگی بدن و انضباط فردی در محیطی شاد و امن برای کودکان.",
            "color": "#1fb6a6",
        },
        {
            "id": "c2",
            "title": "تکواندو نوجوانان",
            "level": "متوسط",
            "coach": "استاد نسترن احمدی",
            "days": "یکشنبه و سه‌شنبه",
            "time": "۱۷:۳۰ تا ۱۹:۰۰",
            "capacity": 18,
            "enrolled": 11,
            "price": 950000,
            "ageRange": "۱۳ تا ۱۷ سال",
            "description": "تقویت تکنیک‌های رزمی، آمادگی جسمانی و آماده‌سازی برای مسابقات استانی.",
            "color": "#3b82f6",
        },
        {
            "id": "c3",
            "title": "تکواندو بزرگسالان",
            "level": "همه سطوح",
            "coach": "استاد نسترن احمدی",
            "days": "شنبه تا چهارشنبه",
            "time": "۱۹:۰۰ تا ۲۰:۳۰",
            "capacity": 25,
            "enrolled": 19,
            "price": 1100000,
            "ageRange": "۱۸ سال به بالا",
            "description": "تمرینات حرفه‌ای تکنیک، اسپارینگ و بدنسازی تخصصی تکواندو برای بزرگسالان.",
            "color": "#e85d4a",
        },
        {
            "id": "c4",
            "title": "کلاس بانوان",
            "level": "همه سطوح",
            "coach": "استاد نسترن احمدی",
            "days": "یکشنبه و چهارشنبه",
            "time": "۱۵:۰۰ تا ۱۶:۳۰",
            "capacity": 15,
            "enrolled": 9,
            "price": 950000,
            "ageRange": "۱۲ سال به بالا",
            "description": "کلاس ویژه بانوان با آموزش تخصصی، با تمرکز بر دفاع شخصی، تناسب اندام و تکنیک.",
            "color": "#a855f7",
        },
        {
            "id": "c5",
            "title": "تیم مسابقات",
            "level": "پیشرفته",
            "coach": "استاد نسترن احمدی",
            "days": "هر روز",
            "time": "۲۰:۳۰ تا ۲۲:۰۰",
            "capacity": 12,
            "enrolled": 10,
            "price": 1500000,
            "ageRange": "دعوتی",
            "description": "تمرینات فشرده و تخصصی برای اعضای تیم مسابقات باشگاه سونامی.",
            "color": "#f59e0b",
        },
    ],
    "players": [
        {
            "id": "p4",
            "name": "زهرا قلی تبار",
            "belt": "کمربند مشکی پوم ۲",
            "beltColor": "#17212b",
            "ageGroup": "رده نوجوانان",
            "photo": "/uploads/players/p4.jpg",
            "medals": [
                {"kind": "طلا", "title": "استانی نونهالان سال 1403 و کسب عنوان پرامتیازترین بازیکن"},
                {"kind": "نقره", "title": "استانی نونهالان سال 1402"},
                {"kind": "نقره", "title": "استانی لیگ نونهالان و کسب عنوان فنی‌ترین بازیکن سال 1403"},
                {"kind": "نقره", "title": "استانی لیگ نونهالان سال 1404"},
                {"kind": "برنز", "title": "استانی خردسالان سال 1401"},
                {"kind": "برنز", "title": "استانی نونهالان سال 1403", "count": 2},
                {"kind": "برنز", "title": "لیگ منطقه 2 کشور سال 1402"},
                {"kind": "برنز", "title": "استانی لیگ نونهالان سال 1401"},
            ],
        },
        {
            "id": "p1",
            "name": "آوین رضاییان",
            "belt": "کمربند مشکی پوم ۲",
            "beltColor": "#17212b",
            "ageGroup": "رده نونهالان",
            "photo": "/uploads/players/p1.jpg",
            "medals": [
                {"kind": "طلا", "title": "کشوری خردسالان گلستان سال 1403 (کسب سهمیه دعوت به مرحله دوم انتخابی تیم ملی)"},
                {"kind": "طلا", "title": "استانی خردسالان سال 1403"},
                {"kind": "طلا", "title": "لیگ منطقه‌ای نونهالان کشور سال 1404"},
                {"kind": "نقره", "title": "کشوری خردسالان تهران سال 1403"},
                {"kind": "نقره", "title": "استانی خردسالان سال 1402", "count": 2},
                {"kind": "برنز", "title": "استانی نونهالان سال 1405 و 1404"},
            ],
        },
        {
            "id": "p2",
            "name": "محیا دیوسالار",
            "belt": "کمربند مشکی پوم ۲",
            "beltColor": "#17212b",
            "ageGroup": "رده نونهالان",
            "photo": "/uploads/players/p2.jpg",
            "medals": [
                {"kind": "نقره", "title": "استانی خردسالان سال 1402"},
                {"kind": "نقره", "title": "لیگ استان خردسالان سال 1403"},
                {"kind": "نقره", "title": "لیگ استان نونهالان سال 1404"},
                {"kind": "برنز", "title": "استانی خردسالان سال 1403"},
                {"kind": "برنز", "title": "استانی نونهالان سال 1404"},
            ],
        },
        {
            "id": "p3",
            "name": "فاطمه صالحانی",
            "belt": "کمربند مشکی دان ۱",
            "beltColor": "#17212b",
            "ageGroup": "رده جوانان",
            "photo": "/uploads/players/p3.jpg",
            "medals": [
                {"kind": "طلا", "title": "استانی خردسالان سال 1398"},
                {"kind": "نقره", "title": "استانی نوجوانان سال 1403"},
                {"kind": "برنز", "title": "استانی نوجوانان سال 1403"},
            ],
        },
    ],
    "clubAchievements": [
        {"id": "ca1", "title": "مقام سوم لیگ نوجوانان استان", "year": "۱۴۰۳", "photo": "/uploads/achievements/ga1.jpeg"},
        {"id": "ca2", "title": "مقام دوم لیگ نونهالان استان", "year": "۱۴۰۴", "photo": "/uploads/achievements/ga2.jpg"},
        {"id": "ca3", "title": "کاپ اخلاق لیگ نوجوانان استان", "year": "۱۴۰۴", "photo": "/uploads/achievements/ga3.jpg"},
        {"id": "ca4", "title": "مقام دوم لیگ خردسالان استان", "year": "۱۴۰۳", "photo": "/uploads/achievements/ga4.jpg"},
        {"id": "ca5", "title": "مقام دوم لیگ نونهالان استان", "year": "۱۴۰۳", "photo": "/uploads/achievements/ga5.jpg"},
    ],
    "settings": {
        "clubName": "باشگاه تکواندو سونامی",
        "coachName": "نسترن احمدی",
        "phone": "",
        "mobile": "09123456789",
        "email": "info@tsunami-tkd.ir",
        "address": "",
        "socials": {"instagram": "", "telegram": ""},
    },
}


LEGACY_CLUB_ACHIEVEMENTS = [
    {"id": "ca1", "title": "قهرمانی تیمی مسابقات استانی تکواندو", "photo": ""},
    {"id": "ca2", "title": "عنوان برتر جام باشگاه‌های تهران", "photo": ""},
    {"id": "ca3", "title": "کاپ اخلاق و انضباط مسابقات منطقه‌ای", "photo": ""},
]
LEGACY_PLAYER_NAMES = {"طاها احمدی", "آرین محمدی", "سارا رضایی", "محمدامین کریمی", "یاسمین حسینی"}
CURATED_PLAYER_NAMES = {"آوین رضاییان", "محیا دیوسالار", "فاطمه صالحانی", "زهرا قلی تبار"}


def _connect():
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def _init_schema(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS records (
            collection TEXT NOT NULL,
            id TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (collection, id)
        );
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            payload TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _apply_migrations(data):
    for k, v in DEFAULT_DATA.items():
        if k not in data:
            data[k] = copy.deepcopy(v)
    for user in data["users"]:
        user.setdefault("role", "athlete")
        user.setdefault("insurancePhoto", "")
        user.setdefault("medicalLetterPhoto", "")
        user.setdefault("agreementAccepted", False)
        user.setdefault("rejectionReason", "")
        if "registrationStatus" not in user:
            user["registrationStatus"] = "approved" if user.get("role") == "admin" else "incomplete"
    for enrollment in data["enrollments"]:
        enrollment.setdefault("enrolledAt", enrollment.get("createdAt", ""))
    for cls in data["classes"]:
        if cls.get("feeType") not in {"monthly", "session"}:
            cls["feeType"] = "monthly"
    for player in data["players"]:
        player.setdefault("beltColor", "#17212b")
        player.setdefault("photo", "")
        player.pop("bio", None)
        for medal in player.get("medals", []):
            medal.setdefault("count", 1)
            match = re.search(r"\s*\(\s*\*\s*(\d+)\s*\)\s*$", str(medal.get("title", "")))
            if match:
                medal["title"] = str(medal["title"])[: match.start()].rstrip()
                medal["count"] = int(match.group(1))
    for achievement in data.get("clubAchievements", []):
        achievement.setdefault("year", "")
        achievement.setdefault("photo", "")
    return data


def _replace_all(conn, data):
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("DELETE FROM records")
    conn.execute("DELETE FROM settings")
    for key in COLLECTIONS:
        for item in data.get(key, []):
            item_id = str(item.get("id") or uid())
            conn.execute(
                "INSERT INTO records (collection, id, payload) VALUES (?, ?, ?)",
                (key, item_id, json.dumps(item, ensure_ascii=False)),
            )
    conn.execute(
        "INSERT INTO settings (id, payload) VALUES (1, ?)",
        (json.dumps(data.get("settings", DEFAULT_DATA["settings"]), ensure_ascii=False),),
    )
    conn.commit()


def _migrate_legacy_json():
    if LEGACY_DB_PATH.exists():
        try:
            legacy = json.loads(LEGACY_DB_PATH.read_text(encoding="utf-8-sig"))
            if not isinstance(legacy, dict):
                raise ValueError("invalid legacy database")
        except (OSError, ValueError):
            legacy = copy.deepcopy(DEFAULT_DATA)
    else:
        legacy = copy.deepcopy(DEFAULT_DATA)
    data = _apply_migrations(legacy)
    conn = _connect()
    try:
        _init_schema(conn)
        _replace_all(conn, data)
    finally:
        conn.close()
    if LEGACY_DB_PATH.exists():
        backup = DATA_DIR / "db.json.bak"
        if backup.exists():
            backup.unlink()
        LEGACY_DB_PATH.replace(backup)


def ensure_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOADS_DIR / "avatars").mkdir(parents=True, exist_ok=True)
    (UPLOADS_DIR / "receipts").mkdir(parents=True, exist_ok=True)
    (UPLOADS_DIR / "players").mkdir(parents=True, exist_ok=True)
    (UPLOADS_DIR / "achievements").mkdir(parents=True, exist_ok=True)
    with _init_lock:
        if not DB_PATH.exists():
            _migrate_legacy_json()
        else:
            conn = _connect()
            try:
                _init_schema(conn)
            finally:
                conn.close()
        conn = _connect()
        try:
            seeded = conn.execute("SELECT value FROM meta WHERE key = 'seed:clubAchievements'").fetchone()
            if seeded is None or seeded["value"] != "2":
                rows = [
                    json.loads(row["payload"])
                    for row in conn.execute("SELECT payload FROM records WHERE collection = 'clubAchievements'")
                ]
                placeholders = LEGACY_CLUB_ACHIEVEMENTS
                is_legacy = sorted(rows, key=lambda item: item.get("id", "")) == sorted(placeholders, key=lambda item: item.get("id", ""))
                if not rows or is_legacy:
                    conn.execute("DELETE FROM records WHERE collection = 'clubAchievements'")
                    for item in DEFAULT_DATA["clubAchievements"]:
                        conn.execute(
                            "INSERT OR IGNORE INTO records (collection, id, payload) VALUES (?, ?, ?)",
                            ("clubAchievements", item["id"], json.dumps(item, ensure_ascii=False)),
                        )
                conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('seed:clubAchievements', '2')")
                conn.commit()
            seeded_players = conn.execute("SELECT value FROM meta WHERE key = 'seed:players'").fetchone()
            if seeded_players is None or seeded_players["value"] != "3":
                rows = [
                    json.loads(row["payload"])
                    for row in conn.execute("SELECT payload FROM records WHERE collection = 'players'")
                ]
                rows_to_write = None
                if not rows or all(item.get("name") in LEGACY_PLAYER_NAMES for item in rows):
                    rows_to_write = DEFAULT_DATA["players"]
                elif all(item.get("name") in CURATED_PLAYER_NAMES for item in rows):
                    order = {item["id"]: index for index, item in enumerate(DEFAULT_DATA["players"])}
                    rows_to_write = sorted(rows, key=lambda item: order.get(item.get("id"), len(order)))
                if rows_to_write is not None:
                    conn.execute("DELETE FROM records WHERE collection = 'players'")
                    for item in rows_to_write:
                        conn.execute(
                            "INSERT OR IGNORE INTO records (collection, id, payload) VALUES (?, ?, ?)",
                            ("players", item["id"], json.dumps(item, ensure_ascii=False)),
                        )
                conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('seed:players', '3')")
                conn.commit()
        finally:
            conn.close()


def read_db():
    ensure_db()
    conn = _connect()
    try:
        data = {key: ([] if key in COLLECTIONS else {}) for key in DEFAULT_DATA}
        snapshot = set()
        for row in conn.execute("SELECT collection, id, payload FROM records"):
            snapshot.add((row["collection"], row["id"]))
            if row["collection"] in data and isinstance(data[row["collection"]], list):
                data[row["collection"]].append(json.loads(row["payload"]))
        row = conn.execute("SELECT payload FROM settings WHERE id = 1").fetchone()
        if row:
            data["settings"] = json.loads(row["payload"])
        _local.snapshot_keys = snapshot
    finally:
        conn.close()
    return _apply_migrations(data)


def write_db(data):
    ensure_db()
    with _write_lock:
        conn = _connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            current = {
                (row["collection"], row["id"]): row["payload"]
                for row in conn.execute("SELECT collection, id, payload FROM records")
            }
            incoming = {}
            for key in COLLECTIONS:
                for item in data.get(key, []):
                    item_id = str(item.get("id") or uid())
                    incoming[(key, item_id)] = json.dumps(item, ensure_ascii=False)
            # Only delete records that existed in this request's own read snapshot,
            # so a concurrent registration/payment by another request is never lost.
            snapshot = getattr(_local, "snapshot_keys", set(current))
            for key in (snapshot & set(current)) - set(incoming):
                conn.execute("DELETE FROM records WHERE collection = ? AND id = ?", key)
            for key, payload in incoming.items():
                if current.get(key) != payload:
                    conn.execute(
                        "INSERT INTO records (collection, id, payload) VALUES (?, ?, ?) "
                        "ON CONFLICT(collection, id) DO UPDATE SET payload = excluded.payload",
                        (key[0], key[1], payload),
                    )
            settings_payload = json.dumps(data.get("settings", DEFAULT_DATA["settings"]), ensure_ascii=False)
            row = conn.execute("SELECT payload FROM settings WHERE id = 1").fetchone()
            if row is None or row["payload"] != settings_payload:
                conn.execute(
                    "INSERT INTO settings (id, payload) VALUES (1, ?) "
                    "ON CONFLICT(id) DO UPDATE SET payload = excluded.payload",
                    (settings_payload,),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    _local.snapshot_keys = set(incoming)


def get_meta(key: str):
    ensure_db()
    conn = _connect()
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None
    finally:
        conn.close()


def set_meta(key: str, value: str) -> None:
    ensure_db()
    with _write_lock:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            conn.commit()
        finally:
            conn.close()


def delete_meta(key: str, expected: str | None = None) -> bool:
    ensure_db()
    with _write_lock:
        conn = _connect()
        try:
            if expected is None:
                cursor = conn.execute("DELETE FROM meta WHERE key = ?", (key,))
            else:
                cursor = conn.execute("DELETE FROM meta WHERE key = ? AND value = ?", (key, expected))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def uid(prefix: str = "id") -> str:
    return f"{prefix}_{int(datetime.now().timestamp()*1000)}_{secrets.token_hex(3)}"


def now_iso() -> str:
    return datetime.now(TEHRAN_TZ).replace(tzinfo=None).isoformat()
