# DataChat

کلاینت وب محلی برای **شاد**، **روبیکا** و **بله**؛ گفتگوها را روی کامپیوتر خودت در مرورگر باز می‌کنی، پیام می‌فرستی و از گفتگوها و مخاطبین خروجی می‌گیری.

ساخته شده توسط **KW Parsa**

*A local web client for Shad, Rubika and Bale messengers (Persian/RTL UI). Runs on your own machine; see the English section below.*

> ⚠️ **این پروژه رسمی نیست** و ربطی به شاد، روبیکا یا بله ندارد. هر سه از APIهای غیررسمی استفاده می‌کنند؛ استفاده از آن‌ها ممکن است خلاف شرایط سرویس باشد و **ریسک محدود یا مسدود شدن حساب** دارد. با حسابی که برایت مهم است، با مسئولیت خودت استفاده کن.
##screenshots
> ### 1. Login
![DataChat Dashboard](screenshots/pic1.png)

### 2. Chat Interface
![Chat Interface](screenshots/pic2.png)

### 3. Contacts Export
![Chat Export](screenshots/pic3.png)
## امکانات

- ورود با شماره و کد تأیید (و رمز دومرحله‌ای)، چند حساب هم‌زمان و جابجایی بین آن‌ها
- فهرست گفتگوها با جستجو و فیلتر (خصوصی / گروه / کانال)
- خواندن پیام‌ها، بارگذاری پیام‌های قدیمی‌تر، به‌روزرسانی خودکار
- ارسال متن، عکس و فایل؛ پاسخ، ویرایش و حذف پیام
- نمایش و دانلود عکس، ویدیو، صدا و فایل
- **خروجی HTML مستقل** از گفتگوها (بدون نیاز به اینترنت، با جستجو و تاریخ شمسی)
- **خروجی اکسل** از مخاطبین (اختیاری با شماره تلفن)
- رابط فارسی و راست‌به‌چپ، تم تیره

| پیام‌رسان | کتابخانه |
|---|---|
| شاد و روبیکا | [`maxrubika`](https://pypi.org/project/maxrubika/) |
| بله | [`balelink`](https://pypi.org/project/balelink/) (بر پایه‌ی aiobale) |

## نصب و اجرا

نیاز: **Python 3.9 یا بالاتر**.

ویندوز: روی `start.bat` دوبار کلیک کن. لینوکس و مک: `./start.sh`

یا دستی:

```bash
pip install -r requirements.txt
python app.py
```

بعد این آدرس را در مرورگر باز کن: <http://127.0.0.1:5000>

اولین بار پنجره‌ی ورود باز می‌شود: پیام‌رسان را انتخاب کن، شماره را بده و کد تأیید را وارد کن.

> اگر نصب بله خطا داد، دقت کن بسته‌ی درست `balelink` است. نام `aiobale` در PyPI بسته‌ی بی‌ربطی است؛ نام درستِ کتابخانه‌ی زیرین `aiobale-py` است.

## تنظیمات

| متغیر محیطی | کاربرد |
|---|---|
| `DATACHAT_PORT` | تغییر پورت (پیش‌فرض ۵۰۰۰) |
| `DATACHAT_DEBUG=1` | فعال کردن endpointهای بررسی ساختار پاسخ سرورها |

## امنیت و حریم خصوصی

- برنامه فقط روی `127.0.0.1` گوش می‌دهد و درخواست‌های غیرمحلی را رد می‌کند (محافظت در برابر DNS rebinding و CSRF).
- شماره، کد تأیید و رمز فقط از همان درخواست ورود رد می‌شوند و جایی ذخیره یا لاگ نمی‌شوند.
- **فایل‌های نشست معادل خودِ حساب‌اند.** هر کس آن‌ها را داشته باشد می‌تواند پیام‌ها را بخواند و به نام تو بفرستد. شاد و روبیکا در پوشه‌ی `sessions/` و بله در `~/.balelink/` ذخیره می‌شوند. `.gitignore` همراه پروژه این‌ها و `accounts.json` را کنار می‌گذارد؛ **هرگز آن‌ها را کامیت یا منتشر نکن.**
- «خروج کامل» نشست را در خود پیام‌رسان هم می‌بندد؛ «حذف از برنامه» فقط از DataChat پاک می‌کند.

## محدودیت‌های شناخته‌شده

- بله فعلاً **آلفا** است (تست‌شده روی تعداد کمی حساب). گروه‌ها، فوروارد و رخدادهای ویرایش و حذف ممکن است مشکل داشته باشند.
- در بله نام گفتگوها با درخواست جداگانه گرفته می‌شود؛ بار اول فهرست کند باز می‌شود. تعداد خوانده‌نشده و پین نمایش داده نمی‌شود.
- «پیام‌های قدیمی‌تر» در بله بعد از ری‌استارت برنامه تا باز کردن دوباره‌ی گفتگو کار نمی‌کند.
- چون APIها غیررسمی‌اند، هر زمان ممکن است تغییر کنند و بخشی از برنامه از کار بیفتد.

## ساختار پروژه

```
app.py                # سرور Flask و endpointها
messenger_client.py   # مدیریت حساب‌ها و شاد/روبیکا
bale_backend.py       # اتصال به بله و تبدیل به قالب مشترک
export_html.py        # ساخت خروجی HTML مستقل
templates/index.html
static/css/style.css
static/js/app.js
```

## مشارکت

Issue و Pull Request خوش‌آمد است. لطفاً در گزارش خطا **شماره، کد تأیید، توکن و محتوای پیام‌ها را قرار نده.**
هرگونه مشکل یه پیشنهادی برای اضافه کردن به پروژه داشتید میتونید با من در ارتباط باشید : kw.parsaa@gmail.com

## لایسنس

[MIT](LICENSE)

---

## English

DataChat is a local Flask web app (Persian/RTL) that lets you read and send messages, and export chats (self-contained HTML) and contacts (Excel), for **Shad**, **Rubika** and **Bale**, with multi-account support.

**Not affiliated with Shad, Rubika or Bale.** It relies on unofficial APIs, which may violate the services' terms and can get an account restricted or banned. Use at your own risk.

```bash
pip install -r requirements.txt   # Python 3.9+
python app.py                     # then open http://127.0.0.1:5000
```

Session files are equivalent to your account: never commit or share them (`sessions/`, `accounts.json`, `~/.balelink/`). The app listens on `127.0.0.1` only. Bale support is alpha. Environment variables: `DATACHAT_PORT`, `DATACHAT_DEBUG=1`. Licensed under MIT.
