# DataChat — ساخته شده توسط KW Parsa
import atexit
import io
import mimetypes
import os
import re
import secrets
import tempfile
import threading
from datetime import datetime

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from flask import (
    Flask, abort, jsonify, render_template, request, send_file
)

from export_html import chat_name, render_export
from messenger_client import (
    AccountError, MessengerClient, NotLoggedIn, UserFacingError
)


APP_NAME = "DataChat"
APP_AUTHOR = "KW Parsa"
VERSION = "1.1.0"

# فقط روی همین کامپیوتر در دسترس است؛ پورت با DATACHAT_PORT قابل تغییر است
HOST = "127.0.0.1"
PORT = int(os.environ.get("DATACHAT_PORT", "5000"))
ALLOWED_HOSTS = {f"{HOST}:{PORT}", f"localhost:{PORT}"}
ALLOWED_ORIGINS = {f"http://{h}" for h in ALLOWED_HOSTS}

# حداکثر حجم فایل ارسالی
MAX_UPLOAD_MB = 200

# endpointهای ساختاری فقط وقتی فعال می‌شوند که DATACHAT_DEBUG=1 باشد
DEBUG_ENDPOINTS = os.environ.get("DATACHAT_DEBUG") == "1"

ID_PATTERN = re.compile(r"^[\w\-]{1,80}$")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
messenger = MessengerClient()
atexit.register(messenger.close)


@app.before_request
def check_request_origin():
    # جلوگیری از DNS rebinding: فقط درخواست‌های لوکال پذیرفته می‌شوند
    if request.host not in ALLOWED_HOSTS:
        abort(403)

    # جلوگیری از CSRF: فرم یا سایت دیگری نباید بتواند از مرورگر تو
    # پیام بفرستد یا چیزی را حذف کند (آپلود فایل JSON نیست و preflight ندارد)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("Origin") not in ALLOWED_ORIGINS:
            abort(403)


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def too_large(_error):
    return jsonify({
        "error": f"حجم فایل بیشتر از {MAX_UPLOAD_MB} مگابایت است."
    }), 413


def server_error(error):
    # حساب فعالی نیست → مرورگر پنجره‌ی ورود را نشان می‌دهد
    if isinstance(error, NotLoggedIn):
        return jsonify({
            "error": "ابتدا وارد یک حساب شو.",
            "code": "no_account"
        }), 401

    # خطاهایی که پیامشان برای نمایش به کاربر نوشته شده
    if isinstance(error, (AccountError, UserFacingError)):
        return jsonify({"error": str(error)}), 400

    app.logger.exception("خطا در پردازش درخواست: %s", error)
    return jsonify({"error": "ارتباط با سرور پیام‌رسان با خطا مواجه شد."}), 500


def bad_request(message):
    return jsonify({"error": message}), 400


def valid_id(value):
    return isinstance(value, (str, int)) and bool(ID_PATTERN.match(str(value)))


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/chats")
def chats():
    try:
        return jsonify(messenger.get_chats())
    except Exception as e:
        return server_error(e)


# ---------- مخاطبین ----------

def normalize_contacts(data):
    """خروجی را به لیست ساده‌ی {user_guid, first_name, last_name} تبدیل می‌کند.

    ساختار دقیق پاسخ شاد با اشکال‌یابی (DATACHAT_DEBUG=1 و
    /api/contacts/structure) قابل بررسی است؛ این تابع چند حالت
    رایج را پوشش می‌دهد.
    """
    items = data.get("users") or data.get("contacts")

    if not isinstance(items, list):
        items = next(
            (v for v in data.values()
             if isinstance(v, list) and v and isinstance(v[0], dict)),
            []
        )

    result = []

    for item in items:
        if not isinstance(item, dict):
            continue

        info = item.get("abs_object") if isinstance(
            item.get("abs_object"), dict) else item

        guid = (
            item.get("user_guid")
            or item.get("object_guid")
            or info.get("user_guid")
            or info.get("object_guid")
        )
        if not guid:
            continue

        result.append({
            "user_guid": guid,
            "first_name": info.get("first_name") or "",
            "last_name": info.get("last_name") or "",
            "username": info.get("username") or "",
            "phone": str(info.get("phone") or ""),
        })

    return result


@app.route("/api/contacts")
def contacts():
    try:
        items = normalize_contacts(messenger.get_contacts())
        for item in items:
            item.pop("phone", None)  # شماره فقط در خروجی اکسل می‌آید
        return jsonify({"contacts": items})
    except Exception as e:
        return server_error(e)


def build_excel(rows, with_phone):
    book = Workbook()
    sheet = book.active
    sheet.title = "مخاطبین"
    sheet.sheet_view.rightToLeft = True

    sheet.append(
        ["ردیف", "نام", "نام کاربری"] + (["شماره تلفن"] if with_phone else [])
    )

    for i, row in enumerate(rows, 1):
        name = " ".join(filter(None, [row["first_name"], row["last_name"]]))
        values = [name, row["username"]] + (
            [row["phone"]] if with_phone else []
        )

        sheet.cell(i + 1, 1, i)
        for column, value in enumerate(values, 2):
            cell = sheet.cell(i + 1, column, ILLEGAL_CHARACTERS_RE.sub("", value))
            cell.data_type = "s"  # متن بماند، نه فرمول

    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F6F5F")
        cell.alignment = Alignment(horizontal="center")

    for letter, width in zip("ABCD", (8, 34, 28, 20)):
        sheet.column_dimensions[letter].width = width

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions

    out = io.BytesIO()
    book.save(out)
    out.seek(0)
    return out


@app.route("/api/contacts/export")
def export_contacts():
    try:
        with_phone = request.args.get("phone") == "1"

        rows = normalize_contacts(messenger.get_contacts(with_phone=with_phone))
        rows.sort(key=lambda r: (r["first_name"] + r["last_name"]).lower())

        if not rows:
            return bad_request("مخاطبی برای ذخیره پیدا نشد.")

        return send_file(
            build_excel(rows, with_phone),
            mimetype="application/vnd.openxmlformats-officedocument."
                     "spreadsheetml.sheet",
            as_attachment=True,
            download_name="shad_contacts.xlsx"
        )
    except Exception as e:
        return server_error(e)


# ---------- پیام‌ها ----------

@app.route("/api/messages/<path:chat_guid>")
def chat_messages(chat_guid):
    try:
        before = request.args.get("before")
        if before and not valid_id(before):
            return bad_request("شناسه پیام معتبر نیست.")
        return jsonify(messenger.get_chat_messages(chat_guid, before))
    except Exception as e:
        return server_error(e)


@app.route("/api/messages/send", methods=["POST"])
def send_message():
    try:
        body = request.get_json(silent=True) or {}

        chat_guid = body.get("chat_guid", "")
        message_text = body.get("text", "")

        if not chat_guid or not isinstance(chat_guid, str):
            return bad_request("شناسه گفتگو معتبر نیست.")

        if not isinstance(message_text, str) or not message_text.strip():
            return bad_request("متن پیام خالی است.")

        reply_to = body.get("reply_to")
        if reply_to and not valid_id(reply_to):
            return bad_request("شناسه پیام معتبر نیست.")

        messenger.send_message(
            chat_guid, message_text, str(reply_to) if reply_to else None
        )

        return jsonify({"success": True, "message": "پیام ارسال شد."})

    except Exception as e:
        return server_error(e)


@app.route("/api/messages/edit", methods=["POST"])
def edit_message():
    try:
        body = request.get_json(silent=True) or {}

        chat_guid = body.get("chat_guid", "")
        message_id = body.get("message_id", "")
        message_text = body.get("text", "")

        if not valid_id(chat_guid):
            return bad_request("شناسه گفتگو معتبر نیست.")

        if not valid_id(message_id):
            return bad_request("شناسه پیام معتبر نیست.")

        if not isinstance(message_text, str) or not message_text.strip():
            return bad_request("متن پیام خالی است.")

        messenger.edit_message(chat_guid, str(message_id), message_text)

        return jsonify({"success": True})

    except Exception as e:
        return server_error(e)


@app.route("/api/messages/delete", methods=["POST"])
def delete_message():
    try:
        body = request.get_json(silent=True) or {}

        chat_guid = body.get("chat_guid", "")
        message_id = body.get("message_id", "")
        for_everyone = body.get("for_everyone") is True

        if not valid_id(chat_guid):
            return bad_request("شناسه گفتگو معتبر نیست.")

        if not valid_id(message_id):
            return bad_request("شناسه پیام معتبر نیست.")

        messenger.delete_message(chat_guid, str(message_id), for_everyone)

        return jsonify({"success": True})

    except Exception as e:
        return server_error(e)


# ---------- ارسال فایل و عکس ----------

def sniff_image(head):
    """نوع عکس را از محتوای فایل (نه پسوند) تشخیص می‌دهد."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def clean_filename(name):
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f<>:\"|?*]", "", name).strip(" .")
    return name[:120] or "file"


@app.route("/api/messages/send-file", methods=["POST"])
def send_file_message():
    try:
        chat_guid = request.form.get("chat_guid", "")
        caption = request.form.get("text", "")
        upload = request.files.get("file")
        reply_to = request.form.get("reply_to") or None

        if reply_to and not valid_id(reply_to):
            return bad_request("شناسه پیام معتبر نیست.")

        if not valid_id(chat_guid):
            return bad_request("شناسه گفتگو معتبر نیست.")

        if upload is None or not upload.filename:
            return bad_request("فایلی انتخاب نشده است.")

        if len(caption) > 2000:
            return bad_request("توضیح فایل بیش از حد طولانی است.")

        file_name = clean_filename(upload.filename)

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, file_name)
            upload.save(path)

            size = os.path.getsize(path)
            if size == 0:
                return bad_request("فایل خالی است.")

            with open(path, "rb") as f:
                head = f.read(16)

            # عکس‌های رایج به‌صورت عکس فرستاده می‌شوند، بقیه (و GIF) فایل
            sniffed = sniff_image(head)
            is_image = sniffed in ("image/jpeg", "image/png", "image/webp")

            messenger.send_file(
                chat_guid,
                path,
                file_name,
                "Image" if is_image else "File",
                caption,
                reply_to
            )

        return jsonify({"success": True})

    except Exception as e:
        return server_error(e)


# ---------- دانلود فایل ----------

@app.route("/api/files/<chat_guid>/<message_id>")
def download_file(chat_guid, message_id):
    if not valid_id(chat_guid) or not valid_id(message_id):
        abort(400)

    try:
        result = messenger.download_message_file(chat_guid, message_id)
    except Exception as e:
        return server_error(e)

    if result is None:
        abort(404)

    content, file_inline = result

    if not isinstance(content, (bytes, bytearray)) or not content:
        return jsonify({"error": "دریافت فایل ناموفق بود."}), 502

    content = bytes(content)
    image_type = sniff_image(content[:16])

    name = clean_filename(file_inline.get("file_name") or "")
    if name == "file":
        extension = {
            "image/jpeg": ".jpg", "image/png": ".png",
            "image/webp": ".webp", "image/gif": ".gif"
        }.get(image_type, "")
        name = f"file-{message_id}{extension}"

    # فقط عکس‌ها داخل صفحه نمایش داده می‌شوند؛ بقیه همیشه دانلود می‌شوند
    show_inline = request.args.get("inline") == "1" and image_type is not None

    response = send_file(
        io.BytesIO(content),
        mimetype=image_type if show_inline else (
            mimetypes.guess_type(name)[0] or "application/octet-stream"
        ),
        as_attachment=not show_inline,
        download_name=name
    )
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


# ---------- خروجی HTML از گفتگوها ----------

MAX_EXPORT_CHATS = 2000
export_lock = threading.Lock()
export_job = None  # فقط یک خروجی هم‌زمان؛ آخرین نتیجه در حافظه می‌ماند


def fetch_all_messages(chat_guid, job):
    """همه‌ی پیام‌های یک گفتگو، صفحه به صفحه و از قدیمی به جدید."""
    messages = []
    seen = set()
    cursor = None

    for _ in range(100000):
        if job["cancel"]:
            break

        page = messenger.get_messages_page(chat_guid, cursor)

        fresh = []
        for message in page:
            key = str(message.get("message_id"))
            if key not in seen:
                seen.add(key)
                fresh.append(message)

        if not fresh:
            break

        messages.extend(fresh)
        job["messages_done"] = len(messages)
        cursor = fresh[-1].get("message_id")

    return messages


def run_export(job, guids):
    try:
        known = {
            c.get("object_guid"): c
            for c in messenger.get_chats().get("chats", [])
        }

        collected = []

        for index, guid in enumerate(guids):
            if job["cancel"]:
                break

            chat = known.get(guid) or {"object_guid": guid, "abs_object": {}}

            job["chat_index"] = index + 1
            job["chat_name"] = chat_name(chat)
            job["messages_done"] = 0

            collected.append((chat, fetch_all_messages(guid, job)))

        if job["cancel"]:
            job["status"] = "cancelled"
            return

        content = render_export(
            collected, messenger.my_guid, platform_label=messenger.platform_label
        )
        job["result"] = content.encode("utf-8")
        job["filename"] = (
            clean_filename(chat_name(collected[0][0])) + ".html"
            if len(collected) == 1
            else f"{messenger.platform_id}_chats_{datetime.now():%Y%m%d}.html"
        )
        job["status"] = "done"

    except Exception as e:
        app.logger.exception("خطا در خروجی گرفتن: %s", e)
        job["status"] = "error"
        job["error"] = (
            str(e) if isinstance(e, UserFacingError)
            else "گرفتن خروجی با خطا مواجه شد (%s)." % type(e).__name__
        )


@app.route("/api/export", methods=["POST"])
def export_start():
    global export_job

    body = request.get_json(silent=True) or {}
    guids = body.get("chat_guids")

    if (
        not isinstance(guids, list)
        or not guids
        or len(guids) > MAX_EXPORT_CHATS
        or not all(valid_id(g) for g in guids)
    ):
        return bad_request("گفتگویی برای خروجی انتخاب نشده است.")

    guids = list(dict.fromkeys(str(g) for g in guids))

    with export_lock:
        if export_job and export_job["status"] == "running":
            return jsonify({"error": "یک خروجی دیگر در حال انجام است."}), 409

        export_job = {
            "id": secrets.token_urlsafe(12),
            "status": "running",
            "cancel": False,
            "total_chats": len(guids),
            "chat_index": 0,
            "chat_name": "",
            "messages_done": 0,
            "error": "",
            "result": None,
            "filename": "",
        }
        job = export_job

    threading.Thread(target=run_export, args=(job, guids), daemon=True).start()

    return jsonify({"job_id": job["id"]})


# ---------- حساب‌ها: جابجایی، ورود، خروج ----------
# شماره، کد تأیید و رمز فقط از همین درخواست‌ها رد می‌شوند و هیچ‌جا لاگ یا ذخیره نمی‌شوند.

def export_is_running():
    return bool(export_job and export_job["status"] == "running")


def clear_export_result():
    """نتیجه‌ی خروجی حساب قبلی نباید برای حساب بعدی قابل دانلود بماند."""
    global export_job
    export_job = None


@app.route("/api/accounts")
def accounts_list():
    return jsonify(messenger.accounts_view())


@app.route("/api/accounts/switch", methods=["POST"])
def accounts_switch():
    body = request.get_json(silent=True) or {}
    account_id = body.get("id")

    if not valid_id(account_id):
        return bad_request("شناسه‌ی حساب معتبر نیست.")

    try:
        with export_lock:
            if export_is_running():
                return jsonify({
                    "error": "تا پایان خروجی گرفتن (یا لغو آن) نمی‌شود حساب را عوض کرد."
                }), 409

            messenger.switch(str(account_id))
            clear_export_result()

        return jsonify({"success": True, **messenger.accounts_view()})
    except Exception as e:
        return server_error(e)


@app.route("/api/accounts/login/start", methods=["POST"])
def accounts_login_start():
    body = request.get_json(silent=True) or {}
    phone = body.get("phone", "")
    platform = body.get("platform") or "shad"

    if not isinstance(phone, str) or len(phone) > 30:
        return bad_request("شماره تلفن معتبر نیست.")

    if not isinstance(platform, str) or len(platform) > 20:
        return bad_request("پیام‌رسان انتخاب‌شده معتبر نیست.")

    try:
        token, info = messenger.login_start(phone, platform)
        return jsonify({"token": token, **info})
    except Exception as e:
        return server_error(e)


@app.route("/api/accounts/login/password", methods=["POST"])
def accounts_login_password():
    body = request.get_json(silent=True) or {}
    token = body.get("token", "")
    password = body.get("password", "")

    if not isinstance(token, str) or not isinstance(password, str) \
            or len(password) > 200:
        return bad_request("اطلاعات واردشده معتبر نیست.")

    try:
        with export_lock:
            if export_is_running():
                return jsonify({
                    "error": "تا پایان خروجی گرفتن نمی‌شود حساب جدید اضافه کرد."
                }), 409

            result = messenger.login_password(token, password)

            # بله: بعد از رمز، ورود کامل می‌شود (در شاد/روبیکا مرحله‌ی کد می‌آید)
            if "account_id" in result:
                clear_export_result()
                return jsonify(
                    {"success": True, **result, **messenger.accounts_view()}
                )

        return jsonify(result)
    except Exception as e:
        return server_error(e)


@app.route("/api/accounts/login/code", methods=["POST"])
def accounts_login_code():
    body = request.get_json(silent=True) or {}
    token = body.get("token", "")
    code = body.get("code", "")

    if not isinstance(token, str) or not isinstance(code, str) \
            or len(code) > 20:
        return bad_request("اطلاعات واردشده معتبر نیست.")

    try:
        with export_lock:
            if export_is_running():
                return jsonify({
                    "error": "تا پایان خروجی گرفتن نمی‌شود حساب جدید اضافه کرد."
                }), 409

            result = messenger.login_code(token, code)

            # بله: حساب رمز دومرحله‌ای دارد؛ مرورگر مرحله‌ی رمز را نشان می‌دهد
            if result.get("step") == "password":
                return jsonify(result)

            clear_export_result()

        return jsonify({"success": True, **result, **messenger.accounts_view()})
    except Exception as e:
        return server_error(e)


@app.route("/api/accounts/login/cancel", methods=["POST"])
def accounts_login_cancel():
    body = request.get_json(silent=True) or {}
    token = body.get("token", "")

    if isinstance(token, str):
        messenger.login_cancel(token)

    return jsonify({"success": True})


@app.route("/api/accounts/logout", methods=["POST"])
def accounts_logout():
    body = request.get_json(silent=True) or {}
    account_id = body.get("id")
    terminate = body.get("terminate") is not False

    if not valid_id(account_id):
        return bad_request("شناسه‌ی حساب معتبر نیست.")

    try:
        with export_lock:
            if export_is_running():
                return jsonify({
                    "error": "تا پایان خروجی گرفتن (یا لغو آن) نمی‌شود از حساب خارج شد."
                }), 409

            result = messenger.logout(str(account_id), terminate)
            clear_export_result()

        return jsonify({"success": True, **result, **messenger.accounts_view()})
    except Exception as e:
        return server_error(e)


def find_job(job_id):
    if export_job and export_job["id"] == job_id:
        return export_job
    abort(404)


@app.route("/api/export/<job_id>")
def export_status(job_id):
    job = find_job(job_id)
    return jsonify({
        key: job[key] for key in (
            "status", "total_chats", "chat_index",
            "chat_name", "messages_done", "error"
        )
    })


@app.route("/api/export/<job_id>/cancel", methods=["POST"])
def export_cancel(job_id):
    find_job(job_id)["cancel"] = True
    return jsonify({"success": True})


@app.route("/api/export/<job_id>/download")
def export_download(job_id):
    job = find_job(job_id)

    if job["status"] != "done" or not job["result"]:
        abort(404)

    return send_file(
        io.BytesIO(job["result"]),
        mimetype="text/html",
        as_attachment=True,
        download_name=job["filename"]
    )


if DEBUG_ENDPOINTS:

    def describe(value):
        return type(value).__name__

    @app.route("/api/me/structure")
    def me_structure():
        try:
            return jsonify(messenger.get_me_structure())
        except Exception as e:
            return server_error(e)

    @app.route("/api/contacts/structure")
    def contacts_structure():
        try:
            data = messenger.get_contacts()
            fields = {}
            for key, value in data.items():
                if isinstance(value, list):
                    first = value[0] if value else None
                    fields[key] = {
                        "count": len(value),
                        "first_item_keys": list(first.keys())
                            if isinstance(first, dict) else []
                    }
                else:
                    fields[key] = describe(value)
            return jsonify({"top_level_keys": list(data.keys()),
                            "fields": fields})
        except Exception as e:
            return server_error(e)

    @app.route("/api/chats/structure")
    def chats_structure():
        try:
            data = messenger.get_chats()
            chats = data.get("chats", [])

            if not chats:
                return jsonify({
                    "message": "هیچ چتی پیدا نشد",
                    "top_level_keys": list(data.keys())
                })

            first = chats[0]
            abs_object = first.get("abs_object", {})
            last_message = first.get("last_message", {})

            return jsonify({
                "chats_count": len(chats),
                "chat_keys": list(first.keys()),
                "last_message_keys": list(last_message.keys())
                    if isinstance(last_message, dict) else [],
                "last_message_field_types": {
                    k: describe(v) for k, v in last_message.items()
                } if isinstance(last_message, dict) else {},
                "abs_object_keys": list(abs_object.keys())
                    if isinstance(abs_object, dict) else []
            })
        except Exception as e:
            return server_error(e)

    @app.route("/api/messages/structure")
    def messages_structure():
        try:
            chats = messenger.get_chats().get("chats", [])

            if not chats:
                return jsonify({"error": "No chats found"})

            data = messenger.get_chat_messages(chats[0]["object_guid"])

            fields = {}
            for key, value in data.items():
                if isinstance(value, list):
                    first = value[0] if value else None
                    info = {
                        "count": len(value),
                        "first_item_type": describe(first)
                    }
                    if isinstance(first, dict):
                        info["first_item_keys"] = list(first.keys())
                        info["first_item_types"] = {
                            k: describe(v) for k, v in first.items()
                        }
                    fields[key] = info
                else:
                    fields[key] = describe(value)

            return jsonify({
                "top_level_keys": list(data.keys()),
                "fields": fields
            })
        except Exception as e:
            return server_error(e)


if __name__ == "__main__":
    print(f"{APP_NAME} v{VERSION} - made by {APP_AUTHOR}")
    print(f"Open in your browser: http://{HOST}:{PORT}")
    app.run(host=HOST, port=PORT, debug=False)
