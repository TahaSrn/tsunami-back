from datetime import datetime

from .db import TEHRAN_TZ

MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_JALALI_BREAKS = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]


def _div(a: int, b: int) -> int:
    return int(a / b)


def _mod(a: int, b: int) -> int:
    return a - _div(a, b) * b


def _g2d(gy: int, gm: int, gd: int) -> int:
    d = _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4) + _div(153 * _mod(gm + 9, 12) + 2, 5) + gd - 34840408
    return d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752


def _d2g(jdn: int) -> tuple[int, int, int]:
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return gy, gm, gd


def _jal_cal(jy: int) -> dict:
    gy, leap_j, jp, jump = jy + 621, -14, _JALALI_BREAKS[0], 0
    for jm in _JALALI_BREAKS[1:]:
        jump = jm - jp
        if jy < jm:
            break
        leap_j += _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm
    n = jy - jp
    leap_j += _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1
    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g
    if jump - n < 6:
        n = n - jump + _div(jump + 4, 33) * 33
    leap = _mod(_mod(n + 1, 33) - 1, 4)
    if leap == -1:
        leap = 4
    return {"leap": leap, "gy": gy, "march": march}


def gregorian_to_jalaali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    jdn = _g2d(gy, gm, gd)
    gy2 = _d2g(jdn)[0]
    jy = gy2 - 621
    r = _jal_cal(jy)
    k = jdn - _g2d(gy2, 3, r["march"])
    if k >= 0:
        if k <= 185:
            return jy, 1 + _div(k, 31), _mod(k, 31) + 1
        k -= 186
    else:
        jy -= 1
        k += 179
        if r["leap"] == 1:
            k += 1
    return jy, 7 + _div(k, 30), _mod(k, 30) + 1


def tehran_now() -> datetime:
    return datetime.now(TEHRAN_TZ).replace(tzinfo=None)


def month_key_from_date(year: int, month: int, day: int) -> int:
    jy, jm, _ = gregorian_to_jalaali(year, month, day)
    return jy * 12 + jm


def month_name_from_key(month_key: int) -> str:
    return MONTHS[(month_key - 1) % 12]


def current_month_key(now: datetime | None = None) -> int:
    current = now or tehran_now()
    return month_key_from_date(current.year, current.month, current.day)


def enrollment_month_key(value: str) -> int:
    try:
        date = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return 0
    if date.tzinfo is not None:
        date = date.astimezone(TEHRAN_TZ)
    return month_key_from_date(date.year, date.month, date.day)


def jalali_today(now: datetime | None = None) -> tuple[int, int, int]:
    current = now or tehran_now()
    return gregorian_to_jalaali(current.year, current.month, current.day)


def parse_jalali_date(value: str) -> tuple[int, int, int] | None:
    clean = str(value or "").strip().translate(DIGITS).replace("-", "/")
    parts = [part.strip() for part in clean.split("/")]
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    if len(parts[0]) == 4:
        jy, jm, jd = map(int, parts)
    else:
        jd, jm, jy = map(int, parts)
    if not (1200 <= jy <= 1600 and 1 <= jm <= 12 and 1 <= jd <= 31):
        return None
    if jd > (31 if jm <= 6 else 30):
        return None
    return jy, jm, jd
