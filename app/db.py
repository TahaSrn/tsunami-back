import json
from pathlib import Path
from datetime import datetime
import secrets

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "db.json"
UPLOADS_DIR = BASE_DIR / "uploads"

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
            "id": "p1",
            "name": "طاها احمدی",
            "belt": "کمربند مشکی دان ۲",
            "beltColor": "#17212b",
            "ageGroup": "رده جوانان",
            "bio": "با انضباط بالا و تکنیک دقیق در مبارزه، یکی از چهره‌های پیشرو باشگاه است و در تمرینات گروهی نقش الگو برای ورزشکاران جوان‌تر را ایفا می‌کند.",
            "medals": [
                {"kind": "طلا", "title": "قهرمانی استانی تکواندو، مبارزه زیر ۶۳ کیلوگرم"},
                {"kind": "نقره", "title": "مسابقات آزاد کشوری، رده جوانان"},
                {"kind": "برنز", "title": "لیگ باشگاه‌های تهران، کتا انفرادی"},
            ],
        },
        {
            "id": "p2",
            "name": "آرین محمدی",
            "belt": "کمربند مشکی دان ۱",
            "beltColor": "#17212b",
            "ageGroup": "رده نوجوانان",
            "bio": "سرعت و قدرت ضربات او در مبارزه ممتاز است؛ در کنار موفقیت‌های مسابقاتی، برای اخلاق ورزشی و احترام به حریفان همواره مورد تحسین استاد و هم‌تیمی‌ها بوده است.",
            "medals": [
                {"kind": "طلا", "title": "مسابقات قهرمانی شهرستان، مبارزه"},
                {"kind": "برنز", "title": "مسابقات استانی نوجوانان، مبارزه"},
                {"kind": "طلا", "title": "جام داخل باشگاهی سونامی، رده نوجوانان"},
            ],
        },
        {
            "id": "p3",
            "name": "سارا رضایی",
            "belt": "کمربند مشکی دان ۱",
            "beltColor": "#17212b",
            "ageGroup": "رده دختران",
            "bio": "اجرای روان و دقیق حرکات کتا و پومسه، سارا را به یکی از موفق‌ترین ورزشکاران دختر باشگاه تبدیل کرده است. او با تمرکز و پشتکار، استاندارد بالایی در تمرینات دارد.",
            "medals": [
                {"kind": "طلا", "title": "قهرمانی استانی کتا دختران زیر ۱۴ سال"},
                {"kind": "نقره", "title": "مسابقات منطقه‌ای پومسه دختران"},
                {"kind": "طلا", "title": "جشنواره ورزشی مدارس، کتا تیمی"},
            ],
        },
        {
            "id": "p4",
            "name": "محمدامین کریمی",
            "belt": "کمربند قرمز",
            "beltColor": "#d9433c",
            "ageGroup": "رده نوجوانان",
            "bio": "ورزشکاری پرانرژی و منظم که پیشرفت چشمگیری در مهارت‌های پایه و آمادگی جسمانی داشته و بارها در مسابقات مدارس و باشگاهی افتخارآفرینی کرده است.",
            "medals": [
                {"kind": "طلا", "title": "مسابقات قهرمانی مدارس استانی، کتا"},
                {"kind": "برنز", "title": "جام سونامی، مبارزه رده نوجوانان"},
                {"kind": "نقره", "title": "مسابقات دوستانه باشگاه‌های منطقه"},
            ],
        },
        {
            "id": "p5",
            "name": "یاسمین حسینی",
            "belt": "کمربند آبی",
            "beltColor": "#2272c9",
            "ageGroup": "رده کودکان",
            "bio": "با وجود سن کم، نظم و علاقه‌ای مثال‌زدنی در شرکت مستمر در کلاس‌ها دارد و موفق شد در نخستین تجربه‌های رسمی مسابقاتی، عنوان‌های برتر را برای باشگاه به دست آورد.",
            "medals": [
                {"kind": "طلا", "title": "مسابقات باشگاهی کودکان، کتا"},
                {"kind": "نقره", "title": "جشنواره ورزشی شهرستان، رده کودکان"},
                {"kind": "طلا", "title": "مسابقه درون‌باشگاهی پومسه"},
            ],
        },
    ],
    "settings": {
        "clubName": "باشگاه تکواندو سونامی",
        "coachName": "نسترن احمدی",
        "phone": "021-44556677",
        "mobile": "09123456789",
        "email": "info@tsunami-tkd.ir",
        "address": "",
        "socials": {"instagram": "", "telegram": ""},
    },
}


def ensure_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOADS_DIR / "avatars").mkdir(parents=True, exist_ok=True)
    (UPLOADS_DIR / "receipts").mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists():
        DB_PATH.write_text(json.dumps(DEFAULT_DATA, ensure_ascii=False, indent=2), encoding="utf-8")


def read_db():
    ensure_db()
    data = json.loads(DB_PATH.read_text(encoding="utf-8"))
    for k, v in DEFAULT_DATA.items():
        if k not in data:
            data[k] = v
    # Lightweight, backwards-compatible migration for databases created before roles
    # and the explicit enrollment date were introduced.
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
    return data


def write_db(data):
    DB_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def uid(prefix: str = "id") -> str:
    return f"{prefix}_{int(datetime.now().timestamp()*1000)}_{secrets.token_hex(3)}"


def now_iso() -> str:
    return datetime.now().isoformat()
