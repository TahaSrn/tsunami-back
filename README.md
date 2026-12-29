# Tsunami TKD Backend (FastAPI)

بک‌اند پروژه باشگاه تکواندو سونامی با **Python + FastAPI**.

## اجرا

```bash
cd C:\Users\Taha\Desktop\tsunami-tkd-backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 4000
```

سرور محلی: `http://localhost:4000`
مستندات Swagger فقط در توسعه محلی با `ENABLE_DOCS=1` فعال می‌شود: `http://localhost:4000/docs`
در هاستProduction از `--reload` استفاده نکنید و `JWT_SECRET` را با حداقل ۳۲ بایت تصادفی تنظیم نمایید.
آدرس بک‌اند در هاست: `https://api.sunamitkd.ir` (مثال: `https://api.sunamitkd.ir/api/classes` و `https://api.sunamitkd.ir/docs`)

## API ها

- `GET /api/health`
- `GET /api/settings`
- `GET /api/classes`
- `POST /api/contact`
- `POST /api/auth/register`
- `POST /api/auth/login`
- `GET /api/auth/me`
- `PUT /api/profile` (multipart + avatar)
- `GET /api/enrollments`
- `POST /api/enrollments`
- `DELETE /api/enrollments/{class_id}`
- `GET /api/payments`
- `POST /api/payments` (multipart + receipt)

## ذخیره‌سازی

- داده‌ها: `data/db.sqlite3` (SQLite با حالت WAL و تراکنش امن برای دسترسی همزمان)
  - اگر فایل قدیمی `data/db.json` موجود باشد، در نخستین اجرا به‌طور خودکار به SQLite منتقل می‌شود و یک کپی پشتیبان به نام `data/db.json.bak` نگهداری می‌شود.
- فایل‌ها: `uploads/avatars` , `uploads/receipts`
## پنل مدیر

برای ساخت مدیر نخست، متغیرهای ADMIN_NAME، ADMIN_PHONE و ADMIN_PASSWORD را در فایل .env تنظیم کنید و سپس بک‌اند را اجرا کنید. اگر پروژه قبلاً کاربر داشته باشد و این متغیرها تنظیم نشده باشند، نخستین حساب موجود به مدیر تبدیل می‌شود. پنل در مسیر /admin در دسترس است.

