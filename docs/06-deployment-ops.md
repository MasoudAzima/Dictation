# ۶. استقرار و عملیات (بدون Docker)

## پیش‌نیاز
Python 3.10+، برای GPU: درایور NVIDIA + CUDA 12 و cuDNN مطابق نیاز `ctranslate2` (نسخه دقیق را از مستندات `faster-whisper` همان زمان چک کنید). بدون GPU نیازی به هیچ پکیج CUDA نیست: پیش‌فرض `WHISPER_DEVICE=auto` روی چنین هاستی CPU با `int8` انتخاب می‌کند (مدل کوچک‌تر مثل `medium/small` فقط برای سرعت/حافظه).

## نصب
```bash
cd server
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux: source .venv/bin/activate
pip install -r requirements.txt
# فقط ویندوز + GPU: کتابخانه‌های CUDA 12 (cuBLAS + cuDNN 9) به‌صورت wheel (روی هاست CPU-only این خط را اجرا نکنید)
pip install -r requirements-gpu-win.txt
cp .env.example .env
python manage.py create-key --name his-test --rate 60     # کلید فقط یک‌بار نمایش داده می‌شود
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
**مهم:** با `--workers 1` اجرا شود (مدل GPU و rate limit در حافظه).

### نکته‌های ویندوز/GPU
- `faster-whisper==1.2.1` با `av==16.0.1` آزمایش شده است؛ pin موجود در `requirements.txt` را حفظ کنید. PyAV 19 پارامتر `metadata_errors` را حذف کرده و با این نسخهٔ faster-whisper هنگام خواندن صوت خطا می‌دهد.
- اگر سیستم CUDA/cuDNN سیستمی ندارد، `requirements-gpu-win.txt` کافی است؛ `app/gpu_dlls.py` مسیر DLLهای داخل venv را فقط در مسیر GPU و پیش از بارگذاری مدل به فرایند اضافه می‌کند. نصب CUDA toolkit روی سیستم لازم نیست و در حالت CPU هیچ‌کدام از این مسیرها اجرا نمی‌شود.
- کش مدل با `HF_HOME` کنترل می‌شود (در `.env` تنظیم کنید تا درایو سیستمی پر نشود).
- اولین اجرا مدل را دانلود می‌کند (`large-v3` ≈ ۲.۹GB). در محیط بدون اینترنت، پوشه کش را از قبل کپی کنید.
- دانلود مدل را با `python tools/fetch_model.py --model large-v3 --cache <مسیر>` انجام دهید (قابل ادامه بعد از قطعی). اگر دانلود روی `0 bytes` گیر کرد، `HF_HUB_DISABLE_XET=1` را ست کنید (اسکریپت به‌صورت پیش‌فرض انجام می‌دهد).
- اگر حافظه کارت کم بود (`out of memory`): `WHISPER_GPU_COMPUTE=int8_float16` یا مدل `medium`. سرویس روی GPU صریح خطای load را fallback نمی‌کند؛ یا فضا را آزاد کنید یا دستگاه را عوض کنید.

### انتخاب دستگاه inference (CPU / GPU / AUTO)
تنظیم در `.env` است و با **ری‌استارت سرویس** اعمال می‌شود؛ تغییر در حین اجرا session فعال را قطع نمی‌کند.

| متغیر | معنی | پیش‌فرض |
|---|---|---|
| `WHISPER_DEVICE` | `cpu`، `cuda` (یا alias آن `gpu`)، یا `auto` | `auto` |
| `WHISPER_CPU_COMPUTE` | دقت CPU (مثل `int8`) | `int8` |
| `WHISPER_GPU_COMPUTE` | دقت GPU (مثل `float16`, `int8_float16`) | `float16` |
| `WHISPER_COMPUTE` | override قدیمی تک‌مقداری؛ مقدار device-specific بر آن مقدم است | خالی = پیش‌فرض دستگاه |
| `WHISPER_CPU_THREADS` | تردهای CPU؛ `0` یعنی نصف هسته‌های منطقی | `0` |
| `WHISPER_CPU_WORKERS` | هم‌زمانی inference روی CPU (GPU همیشه ۱) | `1` |
| `WHISPER_GPU_DEVICE_INDEX` | اندیس GPU | `0` |

رفتار سه دستگاه یکی نیست:
- `cpu`: CUDA هرگز probe یا init نمی‌شود؛ روی هاست بدون CUDA هم کامل کار می‌کند.
- `cuda`: اگر CUDA/in dex/compute قابل‌استفاده نباشد، سرویس در startup با پیام روشن متوقف می‌شود. **fallback خاموش به CPU وجود ندارد.**
- `auto`: فقط وقتی کل مسیر CUDA (دستگاه + compute type) سالم باشد GPU انتخاب می‌شود؛ وگرنه CPU و دلیل در `device_reason` و خروجی `manage.py status`.

پیش‌بررسی روی همان هاست (بدون load مدل و بدون پرسیدن از پروسس در حال اجرا):
```powershell
server\.venv\Scripts\python.exe server\manage.py status
server\.venv\Scripts\python.exe server\manage.py set-device cpu    # اعتبارسنجی می‌شود؛ سپس ری‌استارت کنید
server\.venv\Scripts\python.exe server\manage.py set-device auto
```
`set-device` اگر انتخاب روی این هاست نامعتبر باشد (مثلاً GPU بدون CUDA) بدون `--force` چیزی نمی‌نویسد. وضعیت واقعی پروسس در حال اجرا را از `GET /v1/health` بگیرید: `device` همان configured است و `device_active` فقط پس از load موفق پر می‌شود.

اندازه‌گیری واقعی CPU روی همین مخزن (i9-13900HX، ‏۳۲ هستهٔ منطقی، ‏۳۱٫۷GB RAM، مدل `large-v3` با `int8`، نمونه‌های FLEURS موجود؛ CUDA در این شل دستگاهی گزارش نکرد پس عدد GPU اینجا اندازه‌گیری نشده است):

| سنجه | CPU int8 |
|---|---|
| زمان load مدل | ۴٫۵۲ ثانیه |
| RSS پردازش پس از load | ≈۱٫۶۷GB |
| زمان پردازش ۶ فایل (۱۴۳٫۸ ثانیه صوت) | ۹۴٫۹ ثانیه |
| RTF تجمیعی | ۰٫۶۶ |
| WER / CER روی ۳ مرجع متمایز | ۰٫۲۰۳ / ۰٫۰۶۲ |

برای عدد GPU همان دستور را روی هاست GPUدار با `--device cuda --gpu-compute float16` اجرا کنید (`tools/benchmark.py`)؛ تا وقتی برگزار نشده ادعای سرعت GPU نکنید. عددهای تاریخی اجرای GPU در `docs/04-tasks.md` (فاز ۱ و ۲) ثبت شده‌اند.

**هاست هدف تولید سرور Xeon است، نه ماشین توسعه.** عددهای CPU این بخش روی i9-13900HX فقط صحت چارچوب و کارکرد مسیر CPU را نشان می‌دهند و برای انتخاب thread/worker/compute روی Xeon قابل انتقال نیستند (هسته/کش/حافظه متفاوت). بنچمارک فاز ۲ باید روی خود سرور Xeon اجرا شود؛ اسکریپت `tools/run_phase2_benchmark.ps1` اول سرویس در حال اجرا روی پورت را رد می‌کند (برای timing تمیز)، `manage.py status` می‌گیرد و بعد ماتریس متمرکز را با خروجی `benchmark-results/xeon-phase2.{json,csv,md}` اجرا می‌کند. بعد از آن سرویس API را با `tools/start_network_api.ps1` برگردانید و `device_active` را در `/v1/health` تأیید کنید. تا وقتی فایل نتایج Xeon نیامده، هیچ پیش‌فرض production بر اساس ماشین توسعه تغییر نمی‌کند.

### تکرار عبارت‌های راهنما در خروجی
- `INITIAL_PROMPT` به‌صورت پیش‌فرض خالی است. عبارت‌های آماده مثل عنوان‌های گزارش ممکن است در ضبط کم‌کیفیت وارد خروجی شوند؛ فهرست راهنما را فقط پس از ارزیابی روی صدای واقعی همان کاربرد تنظیم کنید. برای نمونه‌های قدیمی `.env`، مقدار قبلی را خالی و سرویس را دوباره راه‌اندازی کنید.
- `HOTWORDS` نیز اختیاری است. اصلاح دیکشنری با `apply_corrections` مستقل از این راهنماهاست و واژه‌های تشخیص‌داده‌شده را اصلاح می‌کند.
- VAD فعال است و `condition_on_previous_text=False` احتمال انتقال تکرار از یک پنجره به پنجرهٔ بعد را کاهش می‌دهد. برای صوت بدون متن تشخیص‌داده‌شده، `text` و `raw_text` خالی‌اند؛ کلمات یا تکرارهای واقعاً گفته‌شده از متن حذف نمی‌شوند.

### ادامهٔ دانلود نیمه‌کاره (شبکهٔ ضعیف/ناپایدار)
اگر دانلود مدل یا wheelهای CUDA وسط کار قطع شد، **دوباره از صفر شروع نکنید**. اسکریپت `tools/resume_downloads.ps1` هر فایل را با `curl -C -` از آخرین بایت ادامه می‌دهد؛ اجرای مجدد آن بی‌خطر است و فایل‌های کامل را رد می‌کند.

```powershell
# هر دو (مدل + wheelها) و سپس نصب آفلاین wheelها
powershell -ExecutionPolicy Bypass -File tools\resume_downloads.ps1

# فقط مدل / فقط wheelها / بدون نصب
powershell -ExecutionPolicy Bypass -File tools\resume_downloads.ps1 -ModelOnly
powershell -ExecutionPolicy Bypass -File tools\resume_downloads.ps1 -WheelsOnly
powershell -ExecutionPolicy Bypass -File tools\resume_downloads.ps1 -WheelsOnly -NoInstall
```

- مقصد مدل: `model-cache/faster-whisper-large-v3/` (مقدار `WHISPER_MODEL` را روی همین پوشه بگذارید تا نیازی به کش HF نباشد).
- برای اجرای آفلاین در این سیستم، `.env` شامل `WHISPER_MODEL=D:/PUB/Hermes/his-voice-dictation-pack/model-cache/faster-whisper-large-v3` و `HF_HUB_OFFLINE=1` است؛ `HF_HUB_DISABLE_TELEMETRY=1` و `DO_NOT_TRACK=1` نیز تنظیم شده‌اند. این تنظیمات پس از تأیید کامل‌بودن مدل اعمال شدند.
- مقصد wheelها: `%TEMP%\opencode\wheels` و نصب با `uv pip install --no-index --find-links <dir>`.
- اندازهٔ تمام فایل‌ها و SHA-256 مدل و هر سه wheel پیش از نصب بررسی می‌شود؛ نسخه‌های دقیق wheelها با `--no-index` نصب می‌شوند. درخواست‌های قطع‌شده از اندازهٔ جدید فایل ادامه پیدا می‌کنند و خطای HTTP باعث نصب فایل ناقص نمی‌شود.
- مدل به revision ثابت `edaa852ec7e145841d8ffdb056a99866b5f0a478` وابسته است. SHA-256 واقعی `model.bin` برابر `69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1` است؛ مقدار `xetHash` در API هاگینگ‌فیس، SHA-256 فایل نیست.
- اگر فایل هنوز ناقص باشد، اجرای مجدد آن را ادامه می‌دهد. اگر اندازه کامل باشد ولی SHA-256 نادرست باشد، ادامه‌دادن آن را تعمیر نمی‌کند؛ اسکریپت متوقف می‌شود و فایل برای بررسی حفظ می‌شود.
- چرا curl و نه دانلودر پیش‌فرض؟ در این شبکه `huggingface_hub` (Xet) روی ۰ بایت معطل می‌ماند و `uv`/`hf_hub` وسط انتقال hang می‌کنند؛ `curl -C - --retry` تنها مسیر پایدار بود.

در بررسی ۲۰۲۶-۱۲-۰۸، آدرس‌های DNS محلی `huggingface.co` به TLS وصل نمی‌شدند. آدرس رسمی همان میزبان از resolver دیگر پاسخ داد. در صورت تکرار این مشکل، آدرس روز را بررسی کنید و فقط برای همان اجرای curl استفاده کنید (بدون تغییر DNS سیستم و با اعتبارسنجی عادی گواهی TLS):

```powershell
Resolve-DnsName huggingface.co -Type A -Server 1.1.1.1 -DnsOnly
# نمونهٔ آدرس تأییدشده در تاریخ بالا؛ ممکن است بعداً تغییر کند
powershell -ExecutionPolicy Bypass -File tools\resume_downloads.ps1 -ModelOnly -CurlResolve 'huggingface.co:443:3.169.107.37'
```

### بررسی واقعی GPU و API
پس از تکمیل و تأیید دانلود، از ریشهٔ پروژه اجرا کنید:

```powershell
server\.venv\Scripts\python.exe tools\smoke_test.py
```

این ابزار مدل محلی را با `cuda/float16` و `HF_HUB_OFFLINE=1` اجرا می‌کند؛ یک سرور HTTP موقت روی loopback با یک worker بالا می‌آورد، سلامت، خطای 401 و تبدیل نمونهٔ فارسی را بررسی می‌کند و سپس سرور را می‌بندد. کلید فقط در حافظه است؛ دیتابیس موقت فقط هش و فراداده دارد و در پایان حذف می‌شود. خروجی فقط فراداده و تعداد نویسه‌هاست؛ متن و صوت در گزارش یا لاگ ذخیره نمی‌شوند. این بررسی جایگزین ارزیابی دقت پزشکی در فاز ۵ نیست.

## سرویس ویندوز (NSSM)
### اجرای استودیوی وب محلی
از ریشهٔ پروژه اجرا کنید:

```powershell
server\.venv\Scripts\python.exe tools\serve_test.py --port 8765
```

سپس `http://127.0.0.1:8765/` را باز کنید. این اجرای مستقل یک API واقعی و استودیوی «تحلیل گران فارس» را در همان فرایند inference ارائه می‌دهد (دستگاه active در فوتر صفحه از `/v1/health` خوانده می‌شود)؛ تغییر به API اصلی محدود به سخت‌سازی‌های فاز ۲ است و مسیرهای استودیو جزو قرارداد `/v1` نیستند.

- فارسی و انگلیسی از انتخاب «زبان صدا» قابل آزمایش‌اند؛ API به‌ترتیب `language=fa` یا `language=en` می‌گیرد. نمونهٔ آماده، فارسی است و زبان را به فارسی بازمی‌گرداند.
- صفحه، ضبط میکروفون با MediaRecorder، پیش‌نمایش صوت، بارگذاری/رهاکردن فایل، نمایش متن نهایی/اولیه، کپی متن و وضعیت اتصال دارد. درخواست‌ها دارای کلید واقعی‌اند؛ اتصال آزمایشی خودکار از `/test/session` ساخته می‌شود. این مسیر فقط از loopback و درخواست همان مبدأ با هدر مخصوص قابل استفاده است.
- با «پایان ضبط»، پس از نهایی‌شدن فایل و آزادشدن میکروفن، تبدیل خودکار آغاز می‌شود. دکمهٔ تبدیل برای فایل و نمونه است؛ خطای ارسال ضبط، امکان «ارسال دوبارهٔ ضبط» می‌دهد. ضبطی که بدون سیگنال اندازه‌گیری شده باشد، یا با خروج از تب/قطع میکروفن متوقف شود، خودکار ارسال نمی‌شود.
- کلید plaintext یک بار در پاسخ صادر و فقط در حافظهٔ صفحه نگه داشته می‌شود؛ DB محلی `server/web-test.db` فقط هش و فراداده دارد. کلیدهای همان اجرا در خاموش‌شدن معمولی ابطال می‌شوند. در بسته‌شدن اجباری فرایند، از `manage.py revoke-key` با همان DB برای ابطال کلیدهای قدیمی استفاده کنید.
- فایل صوتیِ درخواست در پوشهٔ موقت اختصاصی پردازش و در پایان حذف می‌شود. متن در مرورگر نمایش داده می‌شود و سرور آن را ذخیره یا لاگ نمی‌کند. پاسخ‌های صفحه و API `no-store` دارند. هیچ LocalStorage، SessionStorage یا سرویس خارجی استفاده نشده است.
- تمام assets محلی‌اند؛ فونت Vazirmatn نسخه `33.003` تحت SIL OFL است و مجوز در `web/fonts/OFL-Vazirmatn.txt` نگهداری می‌شود. CSP فقط منابع همان مبدأ را مجاز می‌کند و Hostهای مجاز محدودند.
- تست حقیقی فاز ۲: `server/.venv/Scripts/python.exe tools/smoke_test.py --phase2` (از ریشه). گزارش فقط فراداده است.

### نصب سرویس دائمی
```
nssm install HisStt "C:\stt\server\.venv\Scripts\python.exe" "-m uvicorn app.main:app --host 0.0.0.0 --port 8000"
nssm set HisStt AppDirectory C:\stt\server
nssm start HisStt
```

## سرویس لینوکس (systemd)
```ini
[Unit]
Description=HIS STT API
After=network.target
[Service]
WorkingDirectory=/opt/stt/server
ExecStart=/opt/stt/server/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
Restart=always
User=stt
[Install]
WantedBy=multi-user.target
```

### نصب خودکار روی Ubuntu خام (سرور Xeon)
از داخل پروژه:
```bash
sudo bash tools/deploy_ubuntu.sh --client-name his-prod
```
یا به‌صورت مستقل روی سرور خام (خودش پروژه را clone می‌کند؛ مخزن: `https://github.com/MasoudAzima/Dictation.git`):
```bash
sudo bash deploy_ubuntu.sh --repo-url https://github.com/MasoudAzima/Dictation.git --app-dir /opt/Dictation --client-name his-prod
```
اسکریپت روی Ubuntu 22.04/24.04 ‏x86_64 این کارها را به ترتیب انجام می‌دهد: نصب پکیج‌های سیستمی و انتخاب Python ‏≥3.11 (روی Ubuntu 22.04 که Python 3.10 دارد، اسکریپت CPython 3.12 را با uv برای کاربر سرویس نصب می‌کند؛ pinهای فعلی مثل `fastapi==0.165.2` روی 3.10 نصب نمی‌شوند)، ساخت کاربر سرویسی `hisstt`، ساخت `server/.venv` و نصب `requirements.txt` (CPU-only؛ wheelهای CUDA فقط با فلگ `--with-gpu-wheels`)، دانلود یک‌بارهٔ مدل `large-v3` در `model-cache/`، نوشتن `server/.env` با مسیر محلی مدل و اجرای آفلاین (`HF_HUB_OFFLINE=1`)، نصب واحد systemd ‏`his-stt` (یک worker) و استارت + بررسی `GET /v1/health`. اجرا idempotent است و دوباره‌اجرایش بی‌خطر است.

نکته‌ها: دانلود apt/pip/مدل یک‌بار اینترنت می‌خواهد؛ بعد از آن سرویس آفلاین می‌ماند (یا کش مدل را از قبل کپی و `--skip-model-download` بزنید). فلگ‌های مهم: `--host/--port`، ‏`--model-cache`، ‏`--firewall` (ufw برای SSH و پورت API)، ‏`--skip-start`. سرویس روی HTTP بالا می‌آید؛ مثل قبل TLS را با reverse proxy جلو آن بگذارید. بنچمارک فاز ۲ روی همین سرور بعد از توقف سرویس: `server/.venv/bin/python tools/benchmark.py --matrix focused --out benchmark-results/xeon-phase2.json`.

### تحویل دمو به برنامه‌نویس HIS (فرم ویندوزی + فرانت وب)
دو artefact تحویل:
- **فرم ویندوزی:** `dist/TahlilgaranVoice-win-x64.zip` — از حالت فشرده خارج کنید و `TahlilgaranVoice.exe` را اجرا کنید؛ در تنظیمات برنامه آدرس سرور (`http://<SERVER_IP>:8000/`) و کلید API همان کاربر را وارد کنید. ضبط با پایان ضبط خودکار تبدیل می‌شود.
- **API مرجع برای ادغام در HIS:** `docs/openapi.yaml` + `integration/INTEGRATION-GUIDE.md` (نمونهٔ C# تایپ‌شده در `integration/samples/`).

فرانت وب (`web/studio`) برای دمو روی LAN به‌صورت تک‌پروسسی اجرا می‌شود (هم API هم صفحه؛ مدل دوبار بالا نمی‌آید). سرویس `his-stt` را موقت متوقف کنید:
```bash
sudo systemctl stop his-stt
sudo systemd-run --unit=his-stt-studio \
  --property=User=hisstt \
  --property=WorkingDirectory=/opt/Dictation \
  --setenv=HOME=/var/lib/hisstt \
  --setenv=DB_PATH=/opt/Dictation/server/stt.db \
  /opt/Dictation/server/.venv/bin/python tools/serve_test.py \
  --host 0.0.0.0 --port 8765 --allowed-hosts <SERVER_IP>
```
بعد برنامه‌نویس HIS در مرورگر `http://<SERVER_IP>:8765/` را باز می‌کند و در تنظیمات استودیو (دکمهٔ چرخ‌دنده) کلید API را وارد می‌کند (کلید خودکار فقط روی loopback صادر می‌شود؛ روی LAN باید کلید واقعی وارد شود — با `manage.py create-key` در دیتابیس تولید ساخته می‌شود). ضبط میکروفون مرورگر فقط روی `localhost` یا HTTPS کار می‌کند (روی HTTP شبکه‌ای مرورگر پیام «نیاز به HTTPS یا localhost» می‌دهد). دو راه: (۱) سریع‌ترین: از کامپیوتر خودتان تونل `ssh -L 8765:127.0.0.1:8765 <user>@<SERVER_IP>` بزنید و `http://127.0.0.1:8765/` را باز کنید (کلید خودکار هم فعال می‌شود)؛ (۲) HTTPS روی LAN: گواهی self-signed با SAN برابر IP سرور بسازید (`openssl req -x509 -newkey rsa:2048 -nodes -keyout server/studio.key -out server/studio.crt -days 365 -addext "subjectAltName=IP:<SERVER_IP>,IP:127.0.0.1,DNS:localhost"`)، استودیو را با `--certfile server/studio.crt --keyfile server/studio.key` اجرا کنید و صفحه را با `https://<SERVER_IP>:8765/` باز کنید (هشدار گواهی self-signed را بپذیرید؛ برای حذف هشدار، CA داخلی در مرورگرها نصب کنید). ضبط زندهٔ اصلی برای تحویل، **فرم ویندوزی** است.
برگشت به تولید: `sudo systemctl stop his-stt-studio && sudo systemctl start his-stt`
هر دو پروسس را هم‌زمان اجرا نکنید (دو مدل `large-v3` هم‌زمان بارگذاری می‌شود).

## شبکه
- فایروال: فقط IP/VLAN کلاینت‌های HIS به پورت سرویس.
- TLS با reverse proxy داخلی (nginx/IIS) توصیه می‌شود؛ چون صدا و متن بیمار روی شبکه عبور می‌کند.
- سرور اینترنت خروجی نیاز ندارد (مدل را یک‌بار دانلود و آفلاین نگه دارید).

## عملیات روزمره
| کار | دستور |
|---|---|
| کلید جدید | `python manage.py create-key --name <نام> --rate <در دقیقه>` |
| فهرست کلیدها | `python manage.py list-keys` |
| ابطال کلید | `python manage.py revoke-key --id <id>` (فوری اعمال می‌شود) |
| گزارش مصرف | `python manage.py usage --days 7` |
| پیش‌بررسی دستگاه | `python manage.py status` (configured/intended/hardware؛ بدون load مدل) |
| تغییر دستگاه | `python manage.py set-device cpu\|cuda\|auto` سپس ری‌استارت سرویس |
| افزودن اصطلاح | ویرایش `terms.txt` (بدون ری‌استارت) |
| مانیتورینگ | بررسی دوره‌ای `GET /v1/health` |

## چرخش کلید
کلید جدید بساز ← به تیم HIS بده ← پس از تعویض، کلید قدیمی را revoke کن.

## بکاپ
فقط `stt.db` (کلیدهای hash شده و مصرف) و `terms.txt` و `.env`. هیچ داده بیماری ذخیره نمی‌شود.
