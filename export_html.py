"""ساخت فایل HTML مستقل (بدون وابستگی به اینترنت) از گفتگوهای شاد/روبیکا.

DataChat — ساخته شده توسط KW Parsa
"""
import html
import re
from datetime import datetime

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

MONTHS = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
]

FILE_KIND_LABELS = {
    "Image": "🖼 عکس",
    "Video": "🎬 ویدیو",
    "VideoMessage": "🎬 ویدیو",
    "Voice": "🎤 پیام صوتی",
    "Music": "🎵 موسیقی",
    "Gif": "GIF",
    "File": "📎 فایل",
}

THUMB_PREFIXES = {
    "/9j/": "image/jpeg",
    "iVBOR": "image/png",
    "UklGR": "image/webp",
}
BASE64_RE = re.compile(r"^[A-Za-z0-9+/=\s]+$")


def fa(value):
    return str(value).translate(PERSIAN_DIGITS)


def esc(value):
    return html.escape(str(value), quote=True)


def gregorian_to_jalali(gy, gm, gd):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100
            + (gy2 + 399) // 400 + gd + g_d_m[gm - 1])
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def to_datetime(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    if number > 1e12:  # میلی‌ثانیه
        number /= 1000

    try:
        return datetime.fromtimestamp(number)
    except (OverflowError, OSError, ValueError):
        return None


def format_day(moment):
    jy, jm, jd = gregorian_to_jalali(moment.year, moment.month, moment.day)
    return fa(f"{jd} {MONTHS[jm - 1]} {jy}")


def format_clock(moment):
    return fa(moment.strftime("%H:%M"))


def format_size(size):
    try:
        value = float(size)
    except (TypeError, ValueError):
        return ""

    if value <= 0:
        return ""

    units = ["بایت", "کیلوبایت", "مگابایت", "گیگابایت"]
    unit = 0
    while value >= 1024 and unit < len(units) - 1:
        value /= 1024
        unit += 1

    number = f"{value:.0f}" if unit == 0 else f"{value:.1f}"
    return fa(number) + " " + units[unit]


def chat_name(chat):
    obj = chat.get("abs_object") or {}

    if obj.get("title"):
        return obj["title"]

    full = " ".join(filter(None, [obj.get("first_name"), obj.get("last_name")]))
    if full.strip():
        return full.strip()

    return "حساب حذف‌شده" if obj.get("is_deleted") else "گفتگوی بدون نام"


def is_system(message):
    return message.get("type") == "NotMessage" or (
        message.get("type") == "Other" and not message.get("author_object_guid")
    )


def describe(message):
    """متن قابل‌نمایش پیام‌های بدون فایل."""
    text = message.get("text") or ""

    if message.get("sticker"):
        return "🙂 استیکر"

    if (
        message.get("type") == "Other"
        and not message.get("file_inline")
        and not is_system(message)
        and re.search(r"\.[A-Za-z0-9]{1,6}$", text)
    ):
        return "📎 " + text

    if text:
        return text

    kind = message.get("type")
    return f"پیام {kind}" if kind and kind != "Text" else "پیام غیرمتنی"


def thumb_src(file_inline):
    """پیش‌نمایش کوچک عکس (اگر شاد فرستاده باشد) به‌صورت data URI امن."""
    thumb = file_inline.get("thumb_inline")

    if not isinstance(thumb, str) or not thumb or len(thumb) > 200_000:
        return None

    if not BASE64_RE.match(thumb):
        return None

    for prefix, mime in THUMB_PREFIXES.items():
        if thumb.startswith(prefix):
            return f"data:{mime};base64,{thumb.strip()}"

    return None


def render_message(message, my_guid, is_group, lookup, show_day_for):
    if is_system(message):
        return f'<div class="notice">{esc(describe(message))}</div>'

    mine = message.get("author_object_guid") == my_guid
    sender = (
        "شما" if mine
        else message.get("author_title") or ("کاربر" if is_group else "")
    )

    parts = [f'<div class="msg {"out" if mine else "in"}">']

    if is_group and sender:
        parts.append(f'<div class="sender">{esc(sender)}</div>')

    if message.get("forwarded_from"):
        parts.append('<div class="note">↪ پیام فوروارد شده</div>')

    reply_id = message.get("reply_to_message_id")
    if reply_id:
        original = lookup.get(str(reply_id))
        snippet = describe(original)[:80] if original else "پیام"
        parts.append(f'<div class="note">↩ {esc(snippet)}</div>')

    file_inline = message.get("file_inline")
    caption = (message.get("text") or "").strip()

    if file_inline and not message.get("sticker"):
        kind = FILE_KIND_LABELS.get(file_inline.get("type"), "📎 فایل")
        name = file_inline.get("file_name") or ""
        size = format_size(file_inline.get("size"))
        src = thumb_src(file_inline)

        parts.append('<div class="att">')
        if src:
            parts.append(f'<img src="{src}" alt="">')
        label = " · ".join(filter(None, [kind, name, size]))
        parts.append(f'<div class="att-label" dir="auto">{esc(label)}</div>')
        parts.append("</div>")

        text = "" if caption == name else caption
    else:
        text = describe(message)

    if text:
        parts.append(f'<div class="text" dir="auto">{esc(text)}</div>')

    moment = to_datetime(message.get("time"))
    clock = format_clock(moment) if moment else esc(message.get("time") or "")
    edited = "ویرایش‌شده · " if message.get("is_edited") else ""
    parts.append(f'<div class="meta">{edited}{clock}</div>')
    parts.append("</div>")

    return "".join(parts)


def render_chat(index, chat, messages, my_guid):
    name = chat_name(chat)
    is_group = (chat.get("abs_object") or {}).get("type") in ("Group", "Channel")
    lookup = {str(m.get("message_id")): m for m in messages}

    out = [
        f'<section class="chat" id="chat{index}" hidden>',
        '<div class="chat-head">',
        f'<h2 dir="auto">{esc(name)}</h2>',
        f'<span class="count">{esc(fa(len(messages)))} پیام</span>',
        "</div>",
        '<div class="messages">',
    ]

    last_day = None

    for message in messages:
        moment = to_datetime(message.get("time"))

        if moment:
            day = format_day(moment)
            if day != last_day:
                out.append(f'<div class="day">{esc(day)}</div>')
                last_day = day

        out.append(render_message(message, my_guid, is_group, lookup, None))

    if not messages:
        out.append('<div class="empty">پیامی در این گفتگو نبود.</div>')

    out.append("</div></section>")
    return "".join(out)


STYLE = """
:root{--bg:#eef2f0;--card:#fff;--line:#d5ded9;--text:#17231f;--muted:#6a7b74;
--in:#fff;--out:#d9f3e6;--accent:#1f6f5f}
@media(prefers-color-scheme:dark){:root{--bg:#101820;--card:#17212b;--line:#263441;
--text:#e9edef;--muted:#8fa1af;--in:#263746;--out:#075e50;--accent:#21bd98}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
font:14px/1.9 Vazirmatn,"Segoe UI",Tahoma,sans-serif}
.layout{display:flex;height:100vh}
aside{width:300px;min-width:240px;background:var(--card);border-inline-end:1px solid var(--line);
display:flex;flex-direction:column}
aside h1{font-size:15px;margin:0;padding:14px 16px 4px}
aside .sub{padding:0 16px 10px;color:var(--muted);font-size:12px}
aside input{margin:0 12px 10px;padding:8px 12px;border:1px solid var(--line);
border-radius:10px;background:var(--bg);color:var(--text);font:inherit}
#list{overflow:auto;flex:1}
#list button{display:flex;width:100%;justify-content:space-between;gap:8px;
padding:10px 16px;border:0;border-bottom:1px solid var(--line);background:none;
color:var(--text);font:inherit;text-align:start;cursor:pointer}
#list button:hover{background:var(--bg)}
#list button.active{background:var(--bg);color:var(--accent);font-weight:700}
#list .n{color:var(--muted);font-size:12px;white-space:nowrap}
main{flex:1;display:flex;flex-direction:column;min-width:0}
.chat{display:flex;flex-direction:column;height:100%}
.chat[hidden]{display:none}
.chat-head{display:flex;align-items:center;justify-content:space-between;gap:10px;
padding:12px 20px;background:var(--card);border-bottom:1px solid var(--line)}
.chat-head h2{margin:0;font-size:16px}
.count{color:var(--muted);font-size:12px}
.tools{padding:8px 20px;background:var(--card);border-bottom:1px solid var(--line)}
.tools input{width:100%;padding:7px 12px;border:1px solid var(--line);border-radius:10px;
background:var(--bg);color:var(--text);font:inherit}
.messages{flex:1;overflow:auto;padding:18px 22px;display:flex;flex-direction:column;gap:8px}
.msg{max-width:min(75%,560px);padding:8px 12px;border-radius:13px;background:var(--in);
box-shadow:0 1px 3px rgba(0,0,0,.1);align-self:flex-start;border-end-start-radius:3px}
.msg.out{align-self:flex-end;background:var(--out);border-end-start-radius:13px;border-end-end-radius:3px}
.sender{font-size:12px;font-weight:700;color:var(--accent);margin-bottom:2px}
.note{font-size:12px;color:var(--muted);border-inline-start:3px solid var(--accent);
padding-inline-start:6px;margin-bottom:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.text{white-space:pre-wrap;overflow-wrap:anywhere}
.att{margin-bottom:4px}
.att img{display:block;max-width:240px;max-height:200px;border-radius:9px;margin-bottom:4px}
.att-label{font-size:12px;color:var(--muted)}
.meta{font-size:11px;color:var(--muted);margin-top:3px}
.day{align-self:center;margin:10px 0 4px;padding:2px 14px;border-radius:12px;
background:rgba(127,127,127,.18);font-size:12px;color:var(--muted)}
.notice{align-self:center;padding:3px 12px;border-radius:12px;font-size:12px;
background:rgba(127,127,127,.15);color:var(--muted)}
.empty,#none{padding:30px;text-align:center;color:var(--muted)}
.hit{outline:2px solid var(--accent)}
[hidden]{display:none!important}
.credit{position:fixed;bottom:4px;inset-inline-start:10px;font-size:10px;color:var(--muted);opacity:.7;pointer-events:none}
@media(max-width:700px){.layout{flex-direction:column}aside{width:100%;height:38vh}}
@media print{aside,.tools{display:none}.layout{display:block;height:auto}
.messages{overflow:visible}.chat[hidden]{display:flex!important}}
"""

SCRIPT = """
const sections=[...document.querySelectorAll('.chat')];
const buttons=[...document.querySelectorAll('#list button')];
function show(i){
  sections.forEach((s,n)=>s.hidden=n!==i);
  buttons.forEach((b,n)=>b.classList.toggle('active',n===i));
  const box=document.querySelector('#chat'+i+' .search'); if(box) box.value='';
  filterMessages(i,'');
}
function filterMessages(i,q){
  q=q.trim().toLowerCase();
  document.querySelectorAll('#chat'+i+' .msg').forEach(m=>{
    m.hidden=q&&!m.textContent.toLowerCase().includes(q);
  });
}
buttons.forEach((b,i)=>b.onclick=()=>show(i));
document.querySelectorAll('.search').forEach(box=>{
  box.oninput=()=>filterMessages(+box.dataset.i,box.value);
});
const side=document.getElementById('find');
if(side) side.oninput=()=>{
  const q=side.value.trim().toLowerCase();
  buttons.forEach(b=>b.hidden=q&&!b.textContent.toLowerCase().includes(q));
};
show(0);
"""


def render_export(chats_data, my_guid, exported_at=None, platform_label="شاد"):
    """chats_data: لیست (chat, messages)."""
    title = f"خروجی گفتگوهای {platform_label}"
    exported_at = exported_at or datetime.now()
    stamp = f"{format_day(exported_at)} - {format_clock(exported_at)}"
    total = sum(len(messages) for _, messages in chats_data)

    sidebar = ""
    if len(chats_data) > 1:
        items = "".join(
            f'<button type="button"><span dir="auto">{esc(chat_name(chat))}</span>'
            f'<span class="n">{esc(fa(len(messages)))}</span></button>'
            for chat, messages in chats_data
        )
        sidebar = (
            f"<aside><h1>{esc(title)}</h1>"
            f'<div class="sub">{esc(fa(len(chats_data)))} گفتگو · '
            f'{esc(fa(total))} پیام · {esc(stamp)}</div>'
            '<input id="find" type="search" placeholder="جستجوی گفتگو...">'
            f'<div id="list">{items}</div></aside>'
        )

    sections = []
    for index, (chat, messages) in enumerate(chats_data):
        section = render_chat(index, chat, messages, my_guid)
        search = (
            f'<div class="tools"><input class="search" data-i="{index}" '
            'type="search" placeholder="جستجو در پیام‌های این گفتگو..."></div>'
        )
        sections.append(section.replace(
            '<div class="messages">', search + '<div class="messages">', 1
        ))

    return (
        '<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title>"
        f"<style>{STYLE}</style></head><body>"
        f'<div class="layout">{sidebar}<main>{"".join(sections)}</main></div>'
        '<div class="credit">خروجی DataChat · ساخته شده توسط KW Parsa</div>'
        f"<script>{SCRIPT}</script></body></html>"
    )
