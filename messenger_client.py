# DataChat — ساخته شده توسط KW Parsa
# مدیریت حساب‌ها و ارتباط با شاد و روبیکا (کتابخانه‌ی maxrubika) و بله (balelink)

import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path

from Crypto.PublicKey import RSA
from Crypto.Signature import pkcs1_15
from maxrubika import Client as RubikaClient
from maxrubika import Shad
from maxrubika.client.core.cipher import Cipher
from maxrubika.client.exceptions import (
    CodeIsExpired, InvalidInput, TooRequests
)

from bale_backend import (
    BaleBackend, NeedPassword, UserFacingError, bale_session_file,
    bale_session_name, bale_session_rel, is_bale_session,
)
from bale_backend import explain_error as explain_bale_error

log = logging.getLogger("datachat.accounts")
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("[حساب‌ها] %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False

BASE_DIR = Path(__file__).parent
SESSIONS_DIR = BASE_DIR / "sessions"
REGISTRY_PATH = BASE_DIR / "accounts.json"

# نشست قدیمی (mySession.maxrubika) به‌عنوان اولین حساب شناخته می‌شود
LEGACY_SESSION = "mySession"

# شاد و روبیکا API یکسانی دارند و در کتابخانه فقط کلاس کلاینتشان فرق می‌کند:
# شاد = Shad و روبیکا = Client
PLATFORMS = {
    "shad": {
        "label": "شاد",
        "client": Shad,
        "device": "DataChat",
    },
    "rubika": {
        "label": "روبیکا",
        "client": RubikaClient,
        "device": "DataChat",
    },
    # بله API متفاوتی دارد و با کتابخانه‌ی غیررسمی balelink (bale_backend.py) کار می‌کند
    "bale": {
        "label": "بله",
        "client": None,
        "device": "DataChat",
        "kind": "bale",
    },
}
DEFAULT_PLATFORM = "shad"
LOGIN_TTL_SECONDS = 600
ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

def send_type_label(send_type, platform):
    if send_type == "SMS":
        return "پیامک"
    if send_type == "CallCode":
        return "تماس تلفنی"
    if send_type == "Internal":
        name = PLATFORMS[platform]["label"]
        return (
            f"اعلان ورود داخل برنامه‌ی {name} "
            "(دستگاهی که حساب از قبل در آن باز است)"
        )
    return str(send_type)


class NotLoggedIn(Exception):
    """هیچ حساب فعالی وجود ندارد."""


class AccountError(UserFacingError):
    """خطایی که پیامش مستقیم به کاربر نشان داده می‌شود."""


def _field(result, name, default=None):
    """پاسخ کتابخانه گاهی dict است و گاهی شیء؛ هر دو را می‌خوانیم."""
    if isinstance(result, dict):
        return result.get(name, default)
    return getattr(result, name, default)


def normalize_phone(raw):
    """همان قاعده‌ی خود کتابخانه: فقط رقم، با کد کشور و بدون «+»
    (مثلاً 989123456789). ورودی‌های +98…، 0098…، 09… و ۰۹… همه پذیرفته می‌شوند."""
    text = (raw or "").translate(DIGITS)
    text = re.sub(r"[\s\-.()+]", "", text)

    if text.startswith("00"):
        text = text[2:]

    if text.startswith("0"):
        text = "98" + text[1:]
    elif text.startswith("9") and not text.startswith("98"):
        text = "98" + text

    if not re.fullmatch(r"\d{7,15}", text):
        raise AccountError(
            "شماره تلفن معتبر نیست. مثال: 09123456789 یا ‎+989123456789"
        )

    return text


class MessengerClient:
    """مدیریت چند حساب (شاد و روبیکا)؛ هر لحظه فقط یکی از آن‌ها فعال است."""

    def __init__(self):
        # Flask چندنخی است؛ کلاینت شاد را فقط با قفل صدا می‌زنیم
        self.lock = threading.RLock()
        self.login_lock = threading.Lock()

        self._app = None
        self.my_guid = None
        self.names = {}  # guid -> نام فرستنده (برای گروه‌ها)
        self.pending = {}  # token -> مرحله‌ی در حال انجام ورود

        self.registry = {"active": None, "accounts": []}
        self._load_registry()
        self._adopt_legacy_session()

        active = self._find(self.registry.get("active"))
        if active:
            try:
                self._activate(active)
            except Exception:
                # برنامه باید بالا بیاید تا کاربر بتواند حساب دیگری انتخاب کند
                log.exception("باز کردن حساب فعال ناموفق بود")

    # ---------- دسترسی به کلاینت فعال ----------

    @property
    def app(self):
        if self._app is None:
            raise NotLoggedIn("حساب فعالی وجود ندارد.")
        return self._app

    # ---------- فهرست حساب‌ها (accounts.json، بدون هیچ رمز یا کلیدی) ----------

    def _load_registry(self):
        try:
            data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
            accounts = [
                a for a in data.get("accounts", [])
                if isinstance(a, dict)
                and ACCOUNT_ID_RE.match(str(a.get("id", "")))
                and a.get("session")
            ]
            for account in accounts:
                # حساب‌های قدیمی فیلد platform ندارند و همه شاد بوده‌اند
                if account.get("platform") not in PLATFORMS:
                    account["platform"] = DEFAULT_PLATFORM

            self.registry = {
                "active": data.get("active"),
                "accounts": accounts,
                "legacy_removed": bool(data.get("legacy_removed")),
            }
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("خواندن accounts.json ناموفق بود")

    def _save_registry(self):
        tmp = REGISTRY_PATH.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self.registry, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        os.replace(tmp, REGISTRY_PATH)

    def _adopt_legacy_session(self):
        """اگر فهرستی نیست ولی mySession.maxrubika هست، همان را حساب اول می‌گیریم."""
        if self.registry["accounts"]:
            return

        # کاربر قبلاً آن را عمداً حذف کرده؛ دوباره اضافه‌اش نکن
        if self.registry.get("legacy_removed"):
            return

        if not self._session_file(LEGACY_SESSION).exists():
            return

        self.registry = {
            "active": "main",
            "accounts": [{
                "id": "main",
                "session": LEGACY_SESSION,
                "platform": "shad",
                "label": "حساب اصلی",
                "username": "",
                "guid": "",
            }],
        }
        self._save_registry()

    @staticmethod
    def _session_file(session_rel):
        if is_bale_session(session_rel):
            return bale_session_file(session_rel)
        return BASE_DIR / (session_rel + ".maxrubika")

    @staticmethod
    def _is_bale(platform):
        return PLATFORMS.get(platform, {}).get("kind") == "bale"

    def _bale(self):
        """کلاینت فعال اگر بله باشد، وگرنه None."""
        app = self.app
        return app if isinstance(app, BaleBackend) else None

    def _find(self, account_id):
        for account in self.registry["accounts"]:
            if account["id"] == account_id:
                return account
        return None

    def accounts_view(self):
        """چیزی که به مرورگر داده می‌شود؛ بدون مسیر نشست و بدون کلید."""
        with self.lock:
            active = self.registry["active"] if self._app else None
            return {
                "active": active,
                "accounts": [
                    {
                        "id": a["id"],
                        "label": a.get("label") or "حساب",
                        "username": a.get("username") or "",
                        "platform": a["platform"],
                        "platform_label": PLATFORMS[a["platform"]]["label"],
                        "active": a["id"] == active,
                    }
                    for a in self.registry["accounts"]
                ],
                "platforms": [
                    {"id": key, "label": value["label"]}
                    for key, value in PLATFORMS.items()
                ],
            }

    @property
    def platform_id(self):
        account = self._find(self.registry.get("active"))
        return account["platform"] if account else DEFAULT_PLATFORM

    @property
    def platform_label(self):
        """نام پیام‌رسانِ حساب فعال (برای خروجی HTML و پیام‌ها)."""
        return PLATFORMS[self.platform_id]["label"]

    # ---------- باز و بسته کردن کلاینت ----------

    @staticmethod
    def _new_client(session_rel, platform):
        # continue_on_error=False: اگر نشست منقضی شده بود، به‌جای پرسیدن
        # شماره در ترمینال (که سرور را قفل می‌کند) خطا بدهد
        return PLATFORMS[platform]["client"](
            str(BASE_DIR / session_rel),
            show_welcome=False,
            continue_on_error=False,
        )

    def _open(self, session_rel, platform=DEFAULT_PLATFORM, account=None):
        if not self._session_file(session_rel).exists():
            raise AccountError("فایل نشست این حساب پیدا نشد.")

        if self._is_bale(platform):
            backend = BaleBackend(bale_session_name(session_rel))
            if account:
                backend.identity = {
                    "guid": account.get("guid") or "",
                    "username": account.get("username") or "",
                    "label": account.get("label") or "حساب بله",
                }
            try:
                backend.start()
            except Exception:
                backend.close()
                raise
            return backend

        client = self._new_client(session_rel, platform)
        try:
            client.__enter__()
        except Exception:
            self._close(client)
            raise

        return client

    @staticmethod
    def _logout_client(client):
        if isinstance(client, BaleBackend):
            client.logout()
        else:
            client.logout(confirm=False)

    @staticmethod
    def _close(client):
        if isinstance(client, BaleBackend):
            client.close()
            return

        try:
            client.__exit__(None, None, None)
        except Exception:
            pass

        # disconnect() کتابخانه فایل نشست (SQLite) را نمی‌بندد؛ در ویندوز
        # تا باز است نمی‌شود پاکش کرد
        try:
            client.session.close()
        except Exception:
            pass

    @staticmethod
    def _identity(client, account=None):
        if isinstance(client, BaleBackend):
            return dict(client.identity)

        user = client.get_me().to_dict().get("user", {})
        name = " ".join(filter(None, [
            user.get("first_name"), user.get("last_name")
        ])).strip()

        return {
            "guid": user.get("user_guid") or "",
            "username": user.get("username") or "",
            "label": name or user.get("username") or "حساب",
        }

    def _install(self, client, account):
        """client را حساب فعال می‌کند و قبلی را می‌بندد (فقط وقتی باز شدن موفق بوده)."""
        identity = self._identity(client, account)

        old = self._app
        self._app = client
        # در بله پیام‌های خودم با author_object_guid="me" علامت می‌خورند
        self.my_guid = (
            "me" if isinstance(client, BaleBackend)
            else (identity["guid"] or None)
        )
        self.names = {}

        account.update(identity)
        self.registry["active"] = account["id"]
        self._save_registry()

        if old is not None and old is not client:
            self._close(old)

    def _activate(self, account):
        client = self._open(account["session"], account["platform"], account)
        try:
            self._install(client, account)
        except Exception:
            self._close(client)
            raise

    # ---------- جابجایی حساب ----------

    def switch(self, account_id):
        with self.lock:
            account = self._find(account_id)
            if not account:
                raise AccountError("این حساب پیدا نشد.")

            if self._app is not None and self.registry["active"] == account_id:
                return

            try:
                self._activate(account)
            except AccountError:
                raise
            except Exception:
                log.exception("جابجایی به حساب %s ناموفق بود", account_id)
                raise AccountError(
                    "وارد این حساب نشد؛ شاید نشست آن منقضی شده است. "
                    "می‌توانی آن را حذف و دوباره وارد شوی."
                )

    # ---------- ورود با حساب جدید (شماره ← رمز دومرحله‌ای ← کد) ----------

    def _purge_pending(self):
        now = time.time()
        for token in [
            t for t, p in self.pending.items()
            if now - p["created"] > LOGIN_TTL_SECONDS
        ]:
            self._drop_pending(token)

    def _drop_pending(self, token):
        pending = self.pending.pop(token, None)
        if not pending:
            return

        self._close(pending["client"])

        # نشستِ نیمه‌کاره (قبل از ثبت در فهرست) پاک می‌شود
        if not self._find(pending["account_id"]):
            self._delete_session_files(pending["session_rel"])

    @staticmethod
    def _delete_session_files(session_rel):
        base = MessengerClient._session_file(session_rel)
        for path in (base, Path(str(base) + "-journal"),
                     Path(str(base) + "-wal"), Path(str(base) + "-shm")):
            for attempt in range(6):
                try:
                    path.unlink()
                    break
                except FileNotFoundError:
                    break
                except PermissionError:
                    # ویندوز: گاهی چند لحظه طول می‌کشد تا فایل آزاد شود
                    time.sleep(0.3)
                    if attempt == 5:
                        log.warning(
                            "فایل %s پاک نشد؛ برنامه را ببند و دستی پاکش کن.",
                            path.name
                        )
                except Exception:
                    log.exception("پاک کردن فایل نشست ناموفق بود")
                    break

    @staticmethod
    def _explain(error):
        if isinstance(error, AccountError):
            return str(error)
        bale_text = explain_bale_error(error)
        if bale_text:
            return bale_text
        if isinstance(error, InvalidInput):
            return "اطلاعات واردشده معتبر نیست."
        if isinstance(error, TooRequests):
            return "تعداد درخواست‌ها زیاد است؛ کمی صبر کن و دوباره تلاش کن."
        if isinstance(error, CodeIsExpired):
            return "کد منقضی شده است؛ دوباره شماره را وارد کن."
        return (
            "ارتباط با سرور برقرار نشد (" + type(error).__name__ + "). "
            "اینترنت را بررسی کن و دوباره تلاش کن."
        )

    def _take(self, token):
        pending = self.pending.get(token)
        if not pending:
            raise AccountError("زمان ورود تمام شده است؛ دوباره از اول شروع کن.")
        return pending

    def login_start(self, phone, platform=DEFAULT_PLATFORM):
        if platform not in PLATFORMS:
            raise AccountError("پیام‌رسان انتخاب‌شده معتبر نیست.")

        phone = normalize_phone(phone)

        if self._is_bale(platform):
            return self._bale_login_start(phone, platform)

        with self.login_lock:
            self._purge_pending()
            for old in list(self.pending):
                self._drop_pending(old)

            account_id = secrets.token_hex(6)
            session_rel = f"sessions/{account_id}"
            SESSIONS_DIR.mkdir(exist_ok=True)

            client = self._new_client(session_rel, platform)
            pending = {
                "client": client,
                "platform": platform,
                "account_id": account_id,
                "session_rel": session_rel,
                "phone": phone,
                "hash": None,
                "created": time.time(),
            }
            token = secrets.token_urlsafe(16)
            self.pending[token] = pending

            try:
                client.connect()
                result = client.send_code(phone_number=phone)
                return token, self._after_send_code(pending, result)
            except Exception as error:
                log.warning(
                    "ارسال کد ناموفق بود: %s: %s",
                    type(error).__name__, str(error)[:300]
                )
                self._drop_pending(token)
                raise AccountError(self._explain(error))

    def _after_send_code(self, pending, result):
        status = _field(result, "status")

        if status == "SendPassKey":
            return {
                "step": "password",
                "hint": _field(result, "hint_pass_key") or "",
            }

        code_hash = _field(result, "phone_code_hash")
        if not code_hash:
            log.warning("پاسخ send_code بدون phone_code_hash: status=%s", status)
            raise AccountError(
                "کدی ارسال نشد (وضعیت: %s). شماره را بررسی کن یا کمی بعد "
                "دوباره تلاش کن." % (status or "نامشخص")
            )

        pending["hash"] = code_hash
        send_type = _field(result, "send_type") or "SMS"
        log.info("کد از راه «%s» ارسال شد", send_type)
        return {
            "step": "code",
            "via": send_type_label(send_type, pending["platform"]),
        }

    def login_password(self, token, password):
        if not password:
            raise AccountError("رمز را وارد کن.")

        with self.login_lock:
            pending = self._take(token)

            if self._is_bale(pending["platform"]):
                return self._bale_sign_in(
                    token, pending, pending.get("code"), password
                )

            try:
                result = pending["client"].send_code(
                    phone_number=pending["phone"], pass_key=password
                )
            except Exception as error:
                raise AccountError(self._explain(error))

            status = _field(result, "status")
            if status == "InvalidPassKey":
                raise AccountError("رمز دومرحله‌ای نادرست است.")
            if status != "OK" or not _field(result, "phone_code_hash"):
                raise AccountError("تأیید رمز ناموفق بود.")

            return self._after_send_code(pending, result)

    def login_code(self, token, code):
        code = (code or "").translate(DIGITS).strip()
        if not code:
            raise AccountError("کد تأیید را وارد کن.")

        with self.login_lock:
            pending = self._take(token)

            if self._is_bale(pending["platform"]):
                return self._bale_sign_in(token, pending, code, None)

            client = pending["client"]

            public_key, private_key = Cipher.create_keys()

            try:
                result = client.sign_in(
                    phone_number=pending["phone"],
                    phone_code=code,
                    phone_code_hash=pending["hash"],
                    public_key=public_key,
                )
            except Exception as error:
                raise AccountError(self._explain(error))

            status = _field(result, "status")
            if status == "CodeIsInvalid":
                raise AccountError("کد وارد شده نادرست است.")
            if status != "OK":
                raise AccountError("ورود ناموفق بود؛ دوباره از اول تلاش کن.")

            try:
                auth = Cipher.decrypt_RSA_OAEP(private_key, _field(result, "auth"))
                client.session.insert(
                    auth=auth,
                    guid=_field(result, "user_guid"),
                    user_agent=client.user_agent,
                    phone_number=_field(result, "phone"),
                    private_key=private_key,
                )
            except Exception:
                log.exception("ذخیره‌ی نشست جدید ناموفق بود")
                self._drop_pending(token)
                raise AccountError("ذخیره‌ی نشست جدید ناموفق بود.")

            # شاد تا دستگاه ثبت نشود به نشست تازه اجازه‌ی هیچ درخواستی نمی‌دهد؛
            # پس (مثل خود کتابخانه) اول دستگاه را ثبت می‌کنیم
            try:
                client.auth = auth
                client.private_key = private_key
                client.key = Cipher.passphrase(auth)
                client.decode_auth = Cipher.decode_auth(auth)
                client.import_key = pkcs1_15.new(
                    RSA.import_key(private_key.encode())
                )
                client.guid = _field(result, "user_guid")
                client.register_device(PLATFORMS[pending["platform"]]["device"])
            except Exception:
                log.exception("ثبت دستگاه ناموفق بود")
                self._drop_pending(token)
                raise AccountError(
                    "ثبت دستگاه در %s ناموفق بود؛ دوباره تلاش کن."
                    % PLATFORMS[pending["platform"]]["label"]
                )

            # این کلاینت موقت کارش تمام است؛ نشست ذخیره‌شده را عادی باز می‌کنیم
            self.pending.pop(token, None)
            self._close(client)

            return self._finish_login(pending)

    def _bale_login_start(self, phone, platform):
        with self.login_lock:
            self._purge_pending()
            for old in list(self.pending):
                self._drop_pending(old)

            account_id = secrets.token_hex(6)
            session_rel = bale_session_rel(account_id)
            backend = BaleBackend(bale_session_name(session_rel))

            pending = {
                "client": backend,
                "platform": platform,
                "account_id": account_id,
                "session_rel": session_rel,
                "phone": phone,
                "hash": None,
                "code": None,
                "created": time.time(),
            }
            token = secrets.token_urlsafe(16)
            self.pending[token] = pending

            try:
                backend.start_login(phone)
                return token, {
                    "step": "code",
                    "via": "پیامک یا اعلان داخل برنامه‌ی بله",
                }
            except Exception as error:
                log.warning(
                    "ارسال کد بله ناموفق بود: %s: %s",
                    type(error).__name__, str(error)[:300]
                )
                self._drop_pending(token)
                raise AccountError(self._explain(error))

    def _bale_sign_in(self, token, pending, code, password):
        """ورود بله: اول کد؛ اگر رمز دومرحله‌ای لازم بود مرحله‌ی رمز."""
        backend = pending["client"]

        try:
            identity = backend.sign_in(code, password)
        except NeedPassword:
            pending["code"] = code
            return {"step": "password", "hint": ""}
        except Exception as error:
            raise AccountError(self._explain(error))

        # همین کلاینتِ وارد‌شده حساب فعال می‌شود
        self.pending.pop(token, None)
        return self._finish_login(pending, fresh=backend, identity=identity)

    def _finish_login(self, pending, fresh=None, identity=None):
        session_rel = pending["session_rel"]

        with self.lock:
            try:
                if fresh is None:
                    fresh = self._open(session_rel, pending["platform"])
                if identity is None:
                    identity = self._identity(fresh)
            except Exception:
                log.exception("باز کردن نشست تازه ناموفق بود")
                self._delete_session_files(session_rel)
                raise AccountError("ورود انجام شد ولی باز کردن حساب ناموفق بود.")

            # همین حساب قبلاً اضافه شده؟ نشست تازه را کنار می‌گذاریم
            existing = next(
                (a for a in self.registry["accounts"]
                 if identity["guid"] and a.get("guid") == identity["guid"]
                 and a["platform"] == pending["platform"]),
                None
            )
            if existing:
                try:
                    self._logout_client(fresh)
                except Exception:
                    pass
                self._close(fresh)
                self._delete_session_files(session_rel)
                self.switch(existing["id"])
                return {"account_id": existing["id"], "duplicate": True}

            account = {
                "id": pending["account_id"],
                "session": session_rel,
                "platform": pending["platform"],
                "label": identity["label"],
                "username": identity["username"],
                "guid": identity["guid"],
            }
            self.registry["accounts"].append(account)

            try:
                self._install(fresh, account)
            except Exception:
                self.registry["accounts"].remove(account)
                self._close(fresh)
                self._delete_session_files(session_rel)
                raise

            return {"account_id": account["id"], "duplicate": False}

    def login_cancel(self, token):
        with self.login_lock:
            self._drop_pending(token)

    # ---------- خروج از حساب ----------

    def logout(self, account_id, terminate=True):
        """terminate=True: نشست در خود پیام‌رسان (شاد/روبیکا) هم بسته می‌شود.
        terminate=False: فقط از این برنامه پاک می‌شود (نشست آنجا زنده می‌ماند).
        """
        with self.lock:
            account = self._find(account_id)
            if not account:
                raise AccountError("این حساب پیدا نشد.")

            is_active = self._app is not None and \
                self.registry["active"] == account_id
            terminated = False

            if terminate:
                try:
                    if is_active:
                        self._logout_client(self._app)
                    else:
                        temp = self._open(
                            account["session"], account["platform"], account
                        )
                        try:
                            self._logout_client(temp)
                        finally:
                            self._close(temp)
                    terminated = True
                except Exception:
                    # نشست شاید قبلاً منقضی شده؛ در هر حال از برنامه پاک می‌شود
                    log.warning("پایان نشست در پیام‌رسان ناموفق بود")

            if is_active:
                self._close(self._app)
                self._app = None
                self.my_guid = None

            self.registry["accounts"].remove(account)
            if self.registry["active"] == account_id:
                self.registry["active"] = None
            if account["session"] == LEGACY_SESSION:
                self.registry["legacy_removed"] = True
            self._delete_session_files(account["session"])
            self._save_registry()

            # اگر حساب فعال رفت و حساب دیگری هست، به اولین حسابِ سالم برو
            if is_active:
                for other in list(self.registry["accounts"]):
                    try:
                        self._activate(other)
                        break
                    except Exception:
                        log.warning("حساب %s باز نشد", other["id"])

            return {"terminated": terminated or not terminate}

    # ---------- گفتگوها ----------

    def get_chats(self):
        with self.lock:
            bale = self._bale()
            if bale:
                return bale.get_chats()

            response = self.app.get_chats(
                show_chat_guids=True,
                all_pages=True
            )
            return response.to_dict()

    def get_chat_messages(self, chat_guid, before=None):
        """آخرین صفحه‌ی پیام‌ها، یا با before پیام‌های قدیمی‌تر از آن شناسه."""
        with self.lock:
            bale = self._bale()
            if bale:
                return bale.get_chat_messages(chat_guid, before)

            data = self.app.get_chat_messages(
                chat=chat_guid,
                sort="FromMax",
                all_pages=False,
                limit=25,
                max_id=before
            ).to_dict()

            messages = data.get("messages") or []
            replies = self._reply_originals(chat_guid, messages)
            if chat_guid.startswith("g"):
                self._load_names(m.get("author_object_guid") for m in messages)

        for message in messages:
            author = message.get("author_object_guid")
            message["is_mine"] = author == self.my_guid
            if chat_guid.startswith("g") and not message["is_mine"]:
                message["author_name"] = self.names.get(author, "")

            original = replies.get(str(message.get("reply_to_message_id")))
            if original:
                message["reply_preview"] = original

        # مرتب‌سازی از قدیمی به جدید
        messages.sort(key=lambda m: int(m.get("message_id") or 0))

        return {
            "messages": messages,
            # کتابخانه has_continue را برنمی‌گرداند؛ دکمه‌ی «قدیمی‌تر» با
            # اولین درخواستی که چیز تازه‌ای نیاورد پنهان می‌شود
            "has_more": bool(messages),
        }

    def _reply_originals(self, chat_guid, messages):
        """پیام‌هایی که به آن‌ها پاسخ داده شده، حتی اگر در این صفحه نباشند."""
        known = {str(m.get("message_id")): m for m in messages}
        wanted = {
            str(m["reply_to_message_id"]) for m in messages
            if m.get("reply_to_message_id")
        }
        missing = sorted(wanted - set(known) - {"0"})

        if missing:
            try:
                data = self.app.get_messages_by_id(
                    chat=chat_guid, message_ids=missing
                ).to_dict()
                for m in data.get("messages") or []:
                    known[str(m.get("message_id"))] = m
            except Exception:
                log.warning("دریافت پیام‌های پاسخ‌داده‌شده ناموفق بود")

        keys = ("text", "type", "file_inline", "sticker")
        return {
            i: {k: known[i][k] for k in keys if k in known[i]}
            for i in wanted if i in known
        }

    def _load_names(self, guids):
        missing = sorted({
            g for g in guids
            if g and g != self.my_guid and g not in self.names
        })
        if not missing:
            return

        try:
            data = self.app.get_abs_chats(chats=missing[:25]).to_dict()
        except Exception:
            # نبودن نام نباید جلوی نمایش پیام‌ها را بگیرد
            log.warning("دریافت نام فرستنده‌ها ناموفق بود")
            return

        for obj in data.get("abs_objects") or []:
            name = obj.get("title") or " ".join(filter(None, [
                obj.get("first_name"), obj.get("last_name")
            ]))
            self.names[obj.get("object_guid")] = name

    def get_messages_page(self, chat_guid, min_id=None):
        """یک صفحه (حدود ۲۵ پیام) از قدیمی به جدید؛ برای خروجی گرفتن."""
        with self.lock:
            bale = self._bale()
            if bale:
                return bale.get_messages_page(chat_guid, min_id)

            data = self.app.get_chat_messages(
                chat=chat_guid,
                sort="FromMin",
                all_pages=False,
                limit=25,
                min_id=min_id
            ).to_dict()

        return data.get("messages", [])

    # ---------- ارسال / ویرایش / حذف ----------

    def send_message(self, chat_guid, text, reply_to=None):
        if not text or not text.strip():
            raise ValueError("متن پیام خالی است.")

        with self.lock:
            bale = self._bale()
            if bale:
                return bale.send_message(chat_guid, text.strip(), reply_to)

            return self.app.send_message(
                chat=chat_guid,
                text=text.strip(),
                reply_to_message_id=reply_to
            )

    def edit_message(self, chat_guid, message_id, text):
        if not text or not text.strip():
            raise ValueError("متن پیام خالی است.")

        with self.lock:
            bale = self._bale()
            if bale:
                return bale.edit_message(chat_guid, message_id, text.strip())

            return self.app.edit_message(
                chat=chat_guid,
                message_id=message_id,
                text=text.strip()
            )

    def delete_message(self, chat_guid, message_id, for_everyone):
        # Global = حذف برای همه، Local = حذف فقط برای خودم
        with self.lock:
            bale = self._bale()
            if bale:
                return bale.delete_message(chat_guid, message_id, for_everyone)

            return self.app.delete_messages(
                chat=chat_guid,
                message_ids=[str(message_id)],
                type="Global" if for_everyone else "Local"
            )

    # ---------- فایل و عکس ----------

    def send_file(self, chat_guid, file_path, file_name, file_type, caption="",
                  reply_to=None):
        """file_type: 'Image' یا 'File'"""
        bale = self._bale()
        if bale:
            with self.lock:
                return bale.send_file(
                    chat_guid, file_path, file_name, file_type, caption, reply_to
                )

        kwargs = {
            "chat": chat_guid,
            "file": str(file_path),
            "file_type": file_type,
            "file_name": file_name,
        }

        if caption and caption.strip():
            kwargs["text"] = caption.strip()

        if reply_to:
            kwargs["reply_to_message_id"] = reply_to

        with self.lock:
            return self.app.send_file(**kwargs)

    def find_message(self, chat_guid, message_id):
        """پیام را با شناسه پیدا می‌کند (برای گرفتن file_inline معتبر)."""
        message_id = str(message_id)

        with self.lock:
            try:
                data = self.app.get_messages_by_id(
                    chat=chat_guid,
                    message_ids=[message_id]
                ).to_dict()
                for message in data.get("messages", []):
                    if str(message.get("message_id")) == message_id:
                        return message
            except Exception:
                pass

            # راه جایگزین: بین ۳۰ پیام آخر بگرد
            data = self.app.get_chat_messages(
                chat=chat_guid,
                sort="FromMax",
                all_pages=False,
                limit=30
            ).to_dict()

        for message in data.get("messages", []):
            if str(message.get("message_id")) == message_id:
                return message

        return None

    def download_message_file(self, chat_guid, message_id):
        """(bytes, file_inline) برمی‌گرداند؛ اگر پیام فایل نداشت None."""
        bale = self._bale()
        if bale:
            with self.lock:
                return bale.download_message_file(chat_guid, message_id)

        message = self.find_message(chat_guid, message_id)

        if not message:
            return None

        file_inline = message.get("file_inline")
        if not file_inline:
            return None

        with self.lock:
            content = self.app.download_file(file_inline=file_inline)

        return content, file_inline

    # ---------- مخاطبین ----------

    def get_contacts(self, with_phone=False):
        with self.lock:
            bale = self._bale()
            if bale:
                return bale.get_contacts(with_phone)

            response = self.app.get_contacts(
                all_pages=True,
                show_phone_numbers=with_phone,
                show_user_guids=True
            )
            return response.to_dict()

    # ---------- ابزار اشکال‌یابی ----------

    def get_me_structure(self):
        with self.lock:
            data = self.app.get_me().to_dict()

        user = data.get("user", {})

        return {
            "user_keys": list(user.keys()),
            "user_field_types": {
                key: type(value).__name__
                for key, value in user.items()
            }
        }

    def close(self):
        with self.lock:
            for token in list(self.pending):
                self._drop_pending(token)

            if self._app is not None:
                self._close(self._app)
                self._app = None
