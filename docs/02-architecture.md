# ۲. معماری

```
[HIS client (مسئولیت تیم HIS)]
   ضبط → WAV 16kHz mono
        │ HTTPS/HTTP + Bearer API key
        ▼
[his-stt API  (این پروژه)]
  FastAPI ─ auth (hash lookup) ─ rate limit ─ validation (size/decode/duration)
        │ صف محدود (MAX_QUEUE) → admission
        ▼
  SpeechEngine (app/engine.py) ─ faster-whisper ─► TermCorrector (terms.txt) ─► JSON
        │            configured: cpu | cuda | auto (از .env، با ری‌استارت اعمال می‌شود)
        │            available:  probe واقعی CUDA/CPU (app/hardware.py)
        │            active:     دستگاه مدلِ بارگذاری‌شده (فقط پس از load موفق)
        ▼
  SQLite: api_keys(hash), usage(metadata only)
```

## اجزا
- `app/main.py` endpointها، خطاها، صف پذیرش و شمارش active (از engine).
- `app/engine.py` مرز inference: تصمیم دستگاه (resolve)، چرخهٔ عمر مدل، semaphore هم‌زمانی، transcription. پیاده‌سازی فعلی `FasterWhisperEngine` است؛ API فقط با interface `SpeechEngine` کار می‌کند.
- `app/hardware.py` پروب سخت‌افزار بدون import موتور inference: CUDA/CPU compute typeها، CPU/RAM، و فهرست GPU از `nvidia-smi`.
- `app/gpu_dlls.py` فقط در مسیر GPU، پیش از بارگذاری ctranslate2.
- `app/auth.py` احراز هویت + rate limit در حافظه (به‌ازای هر کلید).
- `app/db.py` کلیدها و مصرف.
- `app/corrector.py` اصلاح اصطلاحات با reload خودکار (نرمال‌سازی ی/ک عربی و ZWNJ مستقل از موتور inference است).
- `manage.py` مدیریت کلیدها، گزارش مصرف، و پیش‌بررسی دستگاه (`status` / `set-device`).

## تصمیم‌های طراحی
- مدل یک‌بار هنگام استارت بارگذاری می‌شود (`PRELOAD_MODEL=1`).
- دستگاه configured از `WHISPER_DEVICE` می‌آید: `cpu` یعنی هرگز CUDA probe/init نمی‌شود؛ `cuda` یعنی اگر CUDA قابل‌استفاده نباشد سرویس در startup با خطای روشن متوقف می‌شود (fallback خاموش ممنوع)؛ `auto` (پیش‌فرض) فقط وقتی GPU انتخاب می‌شود که کل مسیر CUDA سالم باشد، وگرنه CPU با ذکر دلیل.
- `device_active` در `/v1/health` فقط پس از load موفق پر می‌شود؛ از روی configured بودن GPU هرگز active گزارش نمی‌شود.
- compute پیش‌فرض به دستگاه وابسته است (CPU: `int8`، GPU: `float16`) و با `WHISPER_CPU_COMPUTE` / `WHISPER_GPU_COMPUTE` یا override قدیمی `WHISPER_COMPUTE` قابل تنظیم است. در `auto` اگر مقدار قدیمی روی دستگاه انتخاب‌شده پشتیبانی نشود، به پیش‌فرض دستگاه اصلاح و دلیلش گزارش می‌شود.
- هم‌زمانی inference داخل engine محدود است: GPU همیشه ۱؛ CPU با `WHISPER_CPU_WORKERS` (پیش‌فرض ۱) و `WHISPER_CPU_THREADS` (۰ یعنی نصف هسته‌های منطقی). صف پذیرش `MAX_QUEUE` (فعال + منتظر) همان سقف قبلی است؛ بیشتر از آن `503 + Retry-After`.
- تغییر دستگاه با `manage.py set-device` در `.env` نوشته می‌شود و با ری‌استارت اعمال می‌شود؛ در حین اجرا چیزی جابه‌جا نمی‌شود تا session فعال قطع نشود. `manage.py status` همان انتخاب را روی همین هاست، بدون load مدل، پیش‌بررسی می‌کند.
- rate limit در حافظه است؛ اگر چند instance اجرا شود باید به ذخیره مشترک منتقل شود (فعلاً یک instance).
- فایل موقت همیشه در `finally` حذف می‌شود.
