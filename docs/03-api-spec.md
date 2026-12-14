# ۳. مشخصات API (خلاصه)

منبع اصلی و دقیق: `docs/openapi.yaml`.

## احراز هویت
`Authorization: Bearer sk_stt_...` (کلید را ادمین سرویس با `manage.py create-key` می‌سازد.)

## GET /v1/health
بدون احراز هویت. خروجی پایه: `status, version, model, device, queue`.
`device` مقدار configured است (همان معنای قبلی: `cpu`، `cuda` یا `auto`). فیلدهای additive جدید:
`device_configured` (همان `device`)، `device_active` (دستگاه واقعی مدل بارگذاری‌شده؛ تا وقتی مدلی load نشده `null` است و هرگز از روی configured حدس زده نمی‌شود)،
`device_reason` (دلیل انتخاب دستگاه؛ در `auto` علت fallback به CPU)، `compute_type`، `engine` و `model_loaded`.
`model` فقط نام مدل است (basename)، نه مسیر سرور.
`queue` فقط درخواست‌های منتظر inference را نشان می‌دهد؛ درخواست در حال پردازش شمرده نمی‌شود. تنظیم `MAX_QUEUE` همان سقف پذیرش مجموع درخواست‌های فعال و منتظر است (پیش‌فرض ۸).

## POST /v1/transcribe
`multipart/form-data`:
| فیلد | الزامی | شرح |
|---|---|---|
| `file` | بله | فایل صوتی (پیشنهاد: WAV 16kHz mono 16-bit) |
| `language` | خیر | پیش‌فرض `fa` برای فارسی؛ `en` برای انگلیسی |
| `apply_corrections` | خیر | پیش‌فرض `true` |

موفق `200`:
```json
{ "text": "...", "raw_text": "...", "language": "fa",
  "duration_sec": 12.4, "latency_ms": 1830, "request_id": "9f2c1a7b3d4e" }
```

اگر پس از تشخیص فعالیت گفتار، متنی تولید نشود، پاسخ همچنان `200` است و `text` و `raw_text` هر دو رشتهٔ خالی‌اند؛ کلاینت باید پیام «گفتاری تشخیص داده نشد» نمایش دهد. متن نمونه یا عنوان‌های پزشکی جایگزین سکوت نمی‌شوند. تشخیص فعالیت گفتار فعال است و مدل خروجی پنجرهٔ قبل را برای پنجرهٔ بعد به‌عنوان راهنما دریافت نمی‌کند تا احتمال تکرار کمتر شود. این تنظیمات تضمین دقت برای صدای ضعیف یا نویزی نیستند.

## خطاها (قالب ثابت)
```json
{ "error": { "code": "rate_limited", "message": "Too many requests", "request_id": "..." } }
```
| HTTP | code | معنی / رفتار پیشنهادی کلاینت |
|---|---|---|
| 400 | invalid_request | درخواست ناقص؛ تکرار نکنید |
| 401 | unauthorized | کلید نامعتبر/ابطال‌شده |
| 413 | payload_too_large | فایل بزرگ؛ تکه‌تکه کنید |
| 415 | unsupported_audio | فرمت/فایل خراب |
| 422 | audio_too_long | طول > `MAX_AUDIO_SEC` (۱۲۰ ثانیه)؛ تکه‌تکه کنید |
| 429 | rate_limited | بعد از `Retry-After` تکرار کنید |
| 503 | server_busy | بعد از `Retry-After` تکرار کنید |
| 500 | internal_error | حداکثر ۱ بار retry؛ بعد پیام خطا و تایپ دستی |

هر پاسخ هدر `X-Request-Id` دارد؛ هنگام گزارش مشکل همین را به ادمین بدهید.
پاسخ‌ها `Cache-Control: no-store` دارند. طول صوت بر اساس فریم‌های رمزگشایی‌شده بررسی می‌شود تا ضبط‌هایی مانند WebM با مدت نامشخص هم از سقف زمانی عبور نکنند.

## تعهد پایداری
در `/v1` فیلدها فقط اضافه می‌شوند (حذف یا تغییر معنی ممنوع). تغییر ناسازگار = `/v2`.
