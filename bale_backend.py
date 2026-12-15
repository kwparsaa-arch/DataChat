# DataChat — ساخته شده توسط KW Parsa
# پشتیبانی از بله با کتابخانه‌ی غیررسمی balelink.
#
# balelink async است و Flask چندنخی؛ پس یک event loop جدا در یک نخ پس‌زمینه
# اجرا می‌شود و متدهای این کلاس همه sync هستند. خروجی همه‌ی متدها همان
# قالب JSON شاد/روبیکا است تا app.js و export_html.py تغییری نخواهند کرد.

import asyncio
import concurrent.futures
import logging
import threading
import time
from collections import OrderedDict
from pathlib import Path

log = logging.getLogger("datachat.bale")

try:
    from balelink import BaleClient, FileKind
    import balelink as _bl
    AVAILABLE = True
except Exception:  # balelink نصب نیست؛ شاد و روبیکا باید کار کنند
    BaleClient = FileKind = _bl = None
    AVAILABLE = False

BALE_PREFIX = "bale-"
BALE_HOME = Path.home() / ".balelink"  # جای پیش‌فرض نشست‌های balelink

DIALOG_LIMIT = 100
PAGE_SIZE = 25
CACHE_PER_CHAT = 600
LAST_MESSAGE_TTL = 20  # ثانیه
TITLE_RETRY_TTL = 300


class UserFacingError(Exception):
    """خطایی که پیامش مستقیم به کاربر نشان داده می‌شود."""


class NeedPassword(Exception):
    """حساب رمز دومرحله‌ای دارد و هنوز وارد نشده است."""


# ---------- نام نشست‌ها ----------

def bale_session_rel(account_id):
    return BALE_PREFIX + account_id


def is_bale_session(session_rel):
    return str(session_rel).startswith(BALE_PREFIX)


def bale_session_name(session_rel):
    return "datachat_" + str(session_rel)[len(BALE_PREFIX):]


def bale_session_file(session_rel):
    return BALE_HOME / (bale_session_name(session_rel) + ".bale")


# ---------- خطاها ----------

def explain_error(error):
    """پیام فارسی برای خطاهای balelink؛ برای بقیه None."""
    if isinstance(error, UserFacingError):
        return str(error)

    if not AVAILABLE:
        return None

    table = (
        ("InvalidPhone", "شماره تلفن معتبر نیست."),
        ("NotRegistered", "این شماره در بله ثبت‌نام نکرده است."),
        ("NumberBanned", "این شماره در بله مسدود شده است."),
        ("RateLimited", "تعداد درخواست‌ها زیاد است؛ کمی صبر کن و دوباره تلاش کن."),
        ("WrongCode", "کد وارد شده نادرست است."),
        ("WrongPassword", "رمز دومرحله‌ای نادرست است."),
        ("CodeNotRequested", "ابتدا باید کد درخواست شود؛ دوباره از اول شروع کن."),
        ("ConnectionFailed", "ارتباط با بله برقرار نشد؛ اینترنت را بررسی کن."),
        ("NotConnected", "ارتباط با بله قطع است؛ دوباره تلاش کن."),
        ("NotLoggedIn", "نشست بله معتبر نیست؛ حساب را حذف و دوباره وارد شو."),
        ("AuthError", "نشست بله معتبر نیست؛ حساب را حذف و دوباره وارد شو."),
        ("ChatNotFound", "این گفتگو در بله پیدا نشد."),
        ("UnsupportedFile", "بله این نوع فایل را نمی‌پذیرد."),
    )

    for name, message in table:
        cls = getattr(_bl, name, None)
        if cls is not None and isinstance(error, cls):
            return message

    base = getattr(_bl, "BaleError", None)
    if base is not None and isinstance(error, base):
        return "بله درخواست را نپذیرفت (%s)." % type(error).__name__

    return None


# ---------- event loop مشترک ----------

_loop_lock = threading.Lock()
_loop_runner = None


class _LoopRunner:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(
            target=self._run, daemon=True, name="datachat-bale-loop"
        ).start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro, timeout):
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise UserFacingError("بله جواب نداد؛ کمی بعد دوباره تلاش کن.")


def _runner():
    global _loop_runner
    with _loop_lock:
        if _loop_runner is None:
            _loop_runner = _LoopRunner()
        return _loop_runner


# ---------- ابزارهای کوچک ----------

def _get(obj, *names, default=None):
    """اولین فیلد غیرخالی از چند نام ممکن (نام‌ها را از روی خروجی واقعی نمی‌دانیم)."""
    for name in names:
        try:
            value = getattr(obj, name)
        except Exception:
            continue
        if value is not None and not callable(value):
            return value
    return default


def _public(obj):
    return sorted(n for n in dir(obj) if not n.startswith("_"))


def _text(value):
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _person(obj):
    """(first_name, last_name, username) از یک User یا Group/Me."""
    first = _text(_get(obj, "first_name", "firstname"))
    last = _text(_get(obj, "last_name", "lastname"))

    if not first and not last:
        first = _text(_get(obj, "name", "full_name", "display_name", "title"))

    username = _text(_get(obj, "username", "nick", "nickname"))
    return first.strip(), last.strip(), username


# ---------- کلاینت ----------

class BaleBackend:
    """یک حساب بله؛ جایگزین کلاینت maxrubika در MessengerClient."""

    def __init__(self, session_name):
        if not AVAILABLE:
            raise UserFacingError(
                "کتابخانه‌ی بله نصب نیست. این دستور را اجرا کن: "
                "py -m pip install balelink"
            )

        self.session_name = session_name
        self.identity = {"guid": "", "username": "", "label": "حساب بله"}

        self.chat_objs = {}      # chat_id -> Chat
        self.titles = {}         # chat_id -> (info, زمان)
        self.user_names = {}     # user_id -> نام
        self.last_cache = {}     # chat_id -> (پیام تبدیل‌شده، زمان)
        self.msg_cache = {}      # chat_id -> OrderedDict(str(id) -> Message)
        self.export_cache = {}   # chat_id -> لیست پیام‌های تبدیل‌شده
        self.warned_shapes = set()

        self.client = self._run(self._make(), 30)

    # ---------- اجرای coroutine روی loop ----------

    def _run(self, coro, timeout=60):
        try:
            return _runner().run(coro, timeout)
        except UserFacingError:
            raise
        except Exception as error:
            text = explain_error(error)
            if text:
                log.warning("خطای بله: %s: %s", type(error).__name__,
                            str(error)[:200])
                raise UserFacingError(text) from error
            raise

    async def _make(self):
        # BaleClient باید داخل خود loop ساخته شود
        return BaleClient(self.session_name)

    # ---------- شروع / پایان ----------

    def start(self):
        self._run(self._start(), 60)

    async def _start(self):
        await self.client.start()

    async def _ensure_started(self):
        try:
            if await self.client.wait_until_connected(timeout=2):
                return
        except Exception:
            pass
        await self.client.start()

    def close(self):
        try:
            self._run(self.client.stop(), 15)
        except Exception:
            pass

    def logout(self):
        self._run(self.client.logout(), 30)

    # ---------- ورود ----------

    def start_login(self, phone):
        self._run(self.client.request_code("+" + phone.lstrip("+")), 60)

    def sign_in(self, code, password=None):
        return self._run(self._sign_in(code, password), 90)

    async def _sign_in(self, code, password):
        try:
            if password:
                me = await self.client.sign_in(code, password=password)
            else:
                me = await self.client.sign_in(code)
        except Exception as error:
            if type(error).__name__ == "PasswordRequired":
                raise NeedPassword() from error
            raise

        await self._ensure_started()

        first, last, username = _person(me)
        label = " ".join(filter(None, [first, last])) or username or "حساب بله"
        self.identity = {
            "guid": _text(_get(me, "id", "user_id", "guid")),
            "username": username,
            "label": label,
        }
        return self.identity

    # ---------- گفتگوها ----------

    def get_chats(self):
        return {"chats": self._run(self._chats(), 120)}

    async def _chats(self):
        dialogs = await self.client.dialogs(limit=DIALOG_LIMIT)
        gate = asyncio.Semaphore(4)

        async def build(chat):
            self.chat_objs[chat.id] = chat
            try:
                async with gate:
                    info = await self._title(chat)
                    last = await self._last_message(chat)
            except Exception as error:
                log.warning("خواندن گفتگو %s ناموفق بود: %s",
                            chat.id, type(error).__name__)
                info, last = {}, None

            is_group = bool(_get(chat, "is_group", default=False))
            abs_object = {
                "type": "Group" if is_group else "User",
                "username": info.get("username", ""),
            }
            if is_group:
                abs_object["title"] = info.get("title", "")
            else:
                abs_object["first_name"] = info.get("first_name", "")
                abs_object["last_name"] = info.get("last_name", "")

            return {
                "object_guid": str(chat.id),
                "abs_object": abs_object,
                "last_message": last,
                "time": (last or {}).get("time"),
                "count_unseen": 0,
            }

        return list(await asyncio.gather(*(build(c) for c in dialogs)))

    async def _title(self, chat):
        cached = self.titles.get(chat.id)
        if cached:
            info, at = cached
            has_name = info.get("title") or info.get("first_name") \
                or info.get("last_name")
            if has_name or time.time() - at < TITLE_RETRY_TTL:
                return info

        is_group = bool(_get(chat, "is_group", default=False))
        info = {}

        if is_group:
            obj = await self.client.group_info(chat)
            first, _last, username = _person(obj)
            info = {"title": _text(_get(obj, "title", "name")) or first,
                    "username": username}
        else:
            obj = await self.client.get_user(chat.id)
            first, last, username = _person(obj) if obj else ("", "", "")
            info = {"first_name": first, "last_name": last,
                    "username": username}

        if obj is not None and not any(
            info.get(k) for k in ("title", "first_name", "last_name")
        ) and "name" not in self.warned_shapes:
            # اگر نام پیدا نشد، فیلدهای واقعی را برای اصلاح در لاگ می‌نویسیم
            self.warned_shapes.add("name")
            log.warning("نام گفتگو پیدا نشد؛ فیلدهای شیء: %s", _public(obj))

        self.titles[chat.id] = (info, time.time())
        return info

    async def _last_message(self, chat):
        cached = self.last_cache.get(chat.id)
        if cached and time.time() - cached[1] < LAST_MESSAGE_TTL:
            return cached[0]

        items = await self.client.history(chat, 1)
        newest = max(items, key=lambda m: _get(m, "timestamp", default=0),
                     default=None)

        result = None
        if newest is not None:
            self._remember(chat.id, [newest])
            is_group = bool(_get(chat, "is_group", default=False))
            if is_group:
                await self._load_names([_get(newest, "sender_id")])
            result = self._convert(newest, is_group)

        self.last_cache[chat.id] = (result, time.time())
        return result

    # ---------- نام فرستنده‌ها ----------

    async def _load_names(self, user_ids):
        missing = {
            i for i in user_ids
            if i and i not in self.user_names
        }
        if not missing:
            return

        gate = asyncio.Semaphore(4)

        async def one(user_id):
            try:
                async with gate:
                    user = await self.client.get_user(user_id)
                first, last, username = _person(user) if user else ("", "", "")
                self.user_names[user_id] = (
                    " ".join(filter(None, [first, last])) or username
                )
            except Exception:
                self.user_names[user_id] = ""

        await asyncio.gather(*(one(i) for i in list(missing)[:25]))

    # ---------- تبدیل پیام ----------

    def _remember(self, chat_id, messages):
        cache = self.msg_cache.setdefault(chat_id, OrderedDict())
        for message in messages:
            cache[str(message.id)] = message
            cache.move_to_end(str(message.id))
        while len(cache) > CACHE_PER_CHAT:
            cache.popitem(last=False)

    @staticmethod
    def _file_type(kind, attachment):
        kind = (kind or "").lower()
        mime = _text(_get(attachment, "mime_type", "mime", "content_type")).lower()

        if "gif" in kind or "animation" in kind or mime == "image/gif":
            return "Gif"
        if "voice" in kind:
            return "Voice"
        if "video" in kind or mime.startswith("video/"):
            return "Video"
        if "audio" in kind or "music" in kind or mime.startswith("audio/"):
            return "Music"
        if "photo" in kind or "image" in kind or mime.startswith("image/"):
            return "Image"
        return "File"

    def _convert(self, message, is_group):
        kind = _text(_get(message, "kind")).lower()
        attachment = _get(message, "attachment")
        location = _get(message, "location")
        body = _text(_get(message, "text")) or _text(_get(message, "caption"))
        mine = bool(_get(message, "from_me", default=False))
        sender = _get(message, "sender_id")

        out = {
            "message_id": str(message.id),  # رشته؛ عددش از دقت جاوااسکریپت بیشتر است
            "text": body,
            "type": "Text",
            "time": int(_get(message, "timestamp", default=0) or 0),
            "is_mine": mine,
            "author_object_guid": "me" if mine else _text(sender),
            "is_edited": bool(_get(message, "edited", "is_edited",
                                   default=False)),
        }

        if attachment is not None or _get(message, "has_attachment"):
            out["type"] = "File"
            out["file_inline"] = {
                "type": self._file_type(kind, attachment),
                "file_name": _text(_get(attachment, "file_name", "name",
                                        "filename")),
                "size": int(_get(attachment, "size", "file_size", default=0)
                            or 0),
                "width": _get(attachment, "width"),
                "height": _get(attachment, "height"),
            }
        elif location is not None:
            lat = _get(location, "latitude", "lat")
            lon = _get(location, "longitude", "lon", "lng")
            where = f" ({lat}, {lon})" if lat is not None and lon is not None else ""
            out["text"] = "📍 موقعیت مکانی" + where
        elif "sticker" in kind:
            out["text"] = "🙂 استیکر"

        raw = _get(message, "raw")
        replied = _get(raw, "replied_to") or _get(raw, "quoted_replied_to")
        if replied is not None:
            reply_id = _get(replied, "message_id", "id")
            if reply_id:
                out["reply_to_message_id"] = str(reply_id)
                out["reply_preview"] = {"text": _text(_get(replied, "text"))}

        if is_group and not mine:
            name = self.user_names.get(sender, "")
            out["author_name"] = name
            out["author_title"] = name

        return out

    # ---------- پیام‌ها ----------

    async def _target(self, chat_guid):
        chat_id = int(chat_guid)
        chat = self.chat_objs.get(chat_id)
        if chat is None:
            chat = await self.client.resolve(chat_id)
            self.chat_objs[chat.id] = chat
        return chat

    def get_chat_messages(self, chat_guid, before=None):
        messages = self._run(self._messages(chat_guid, before), 90)
        return {"messages": messages, "has_more": bool(messages)}

    async def _messages(self, chat_guid, before_id):
        chat = await self._target(chat_guid)
        kwargs = {}

        if before_id:
            anchor = self.msg_cache.get(chat.id, {}).get(str(before_id))
            if anchor is None:
                return []  # بعد از ری‌استارت پیام مبنا در حافظه نیست
            kwargs["before"] = anchor.date

        items = await self.client.history(chat, PAGE_SIZE, **kwargs)
        self._remember(chat.id, items)

        is_group = bool(_get(chat, "is_group", default=False))
        if is_group:
            await self._load_names(_get(m, "sender_id") for m in items)

        converted = [self._convert(m, is_group) for m in items]
        converted.sort(key=lambda m: int(m["message_id"]))
        return converted

    def get_messages_page(self, chat_guid, min_id=None):
        """یک صفحه از قدیمی به جدید؛ برای خروجی HTML."""
        return self._run(self._export_page(chat_guid, min_id), 600)

    async def _export_page(self, chat_guid, min_id):
        chat = await self._target(chat_guid)

        if min_id is None or chat.id not in self.export_cache:
            is_group = bool(_get(chat, "is_group", default=False))
            collected = []
            try:
                async for message in self.client.iter_history(
                    chat, page_size=40
                ):
                    collected.append(message)
            except Exception as error:
                # پیام خراب یا محدودیت سرعت: آنچه تا اینجا رسیده را نگه می‌داریم
                log.warning(
                    "خواندن تاریخچه‌ی %s بعد از %d پیام قطع شد: %s: %s",
                    chat.id, len(collected), type(error).__name__,
                    str(error)[:300]
                )
                if not collected:
                    raise
            self._remember(chat.id, collected[:CACHE_PER_CHAT])

            if is_group:
                await self._load_names(_get(m, "sender_id") for m in collected)

            collected.sort(key=lambda m: _get(m, "timestamp", default=0))
            self.export_cache[chat.id] = [
                self._convert(m, is_group) for m in collected
            ]

        items = self.export_cache[chat.id]
        start = 0
        if min_id is not None:
            ids = [m["message_id"] for m in items]
            start = ids.index(str(min_id)) + 1 if str(min_id) in ids else len(ids)

        page = items[start:start + PAGE_SIZE]
        if not page:
            self.export_cache.pop(chat.id, None)

        return page

    async def _find(self, chat_guid, message_id):
        chat = await self._target(chat_guid)
        found = self.msg_cache.get(chat.id, {}).get(str(message_id))
        if found is not None:
            return found

        items = await self.client.history(chat, 100)
        self._remember(chat.id, items)
        return self.msg_cache.get(chat.id, {}).get(str(message_id))

    # ---------- ارسال / ویرایش / حذف ----------

    def send_message(self, chat_guid, text, reply_to=None):
        self._run(self._send_text(chat_guid, text, reply_to), 60)

    async def _send_text(self, chat_guid, text, reply_to):
        chat = await self._target(chat_guid)
        reply = await self._find(chat_guid, reply_to) if reply_to else None
        await self.client.send_text(chat, text, reply_to=reply)

    def edit_message(self, chat_guid, message_id, text):
        self._run(self._edit(chat_guid, message_id, text), 60)

    async def _edit(self, chat_guid, message_id, text):
        message = await self._find(chat_guid, message_id)
        if message is None:
            raise UserFacingError("این پیام پیدا نشد.")
        await self.client.edit_text(message, text)

    def delete_message(self, chat_guid, message_id, for_everyone):
        self._run(self._delete(chat_guid, message_id, for_everyone), 60)

    async def _delete(self, chat_guid, message_id, for_everyone):
        message = await self._find(chat_guid, message_id)
        if message is None:
            raise UserFacingError("این پیام پیدا نشد.")
        await self.client.delete_messages([message], just_me=not for_everyone)

    def send_file(self, chat_guid, file_path, file_name, file_type,
                  caption="", reply_to=None):
        self._run(
            self._send_file(chat_guid, file_path, file_name, file_type,
                            caption, reply_to),
            600
        )

    async def _send_file(self, chat_guid, path, file_name, file_type,
                         caption, reply_to):
        chat = await self._target(chat_guid)
        reply = await self._find(chat_guid, reply_to) if reply_to else None
        caption = caption.strip() if caption and caption.strip() else None

        if file_type == "Image":
            await self.client.send_photo(
                chat, str(path), caption=caption, reply_to=reply
            )
        else:
            await self.client.send_file(
                chat, str(path), kind=FileKind.DOCUMENT, caption=caption,
                reply_to=reply, file_name=file_name
            )

    # ---------- دانلود فایل ----------

    def download_message_file(self, chat_guid, message_id):
        return self._run(self._download(chat_guid, message_id), 600)

    async def _download(self, chat_guid, message_id):
        message = await self._find(chat_guid, message_id)
        attachment = _get(message, "attachment") if message else None
        if attachment is None:
            return None

        stream = await self.client.download(attachment)
        if stream is None:
            return None

        try:
            content = stream.read()
        finally:
            try:
                stream.close()
            except Exception:
                pass

        info = self._convert(message, False).get("file_inline") or {}
        return content, info

    # ---------- مخاطبین ----------

    def get_contacts(self, with_phone=False):
        return self._run(self._contacts(with_phone), 90)

    async def _contacts(self, with_phone):
        users = await self.client.contacts()
        result = []

        for user in users:
            guid = _get(user, "id", "user_id")
            if guid is None:
                continue
            first, last, username = _person(user)
            result.append({
                "user_guid": str(guid),
                "first_name": first,
                "last_name": last,
                "username": username,
                "phone": _text(_get(user, "phone", "phone_number"))
                if with_phone else "",
            })

        return {"users": result}
