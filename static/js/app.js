/* DataChat — ساخته شده توسط KW Parsa */
const chatList = document.getElementById("chatList");
const chatCount = document.getElementById("chatCount");
const searchInput = document.getElementById("searchInput");
const listTitle = document.getElementById("listTitle");
const tabButtons = document.querySelectorAll(".tab");
const contactsTools = document.getElementById("contactsTools");
const chatsTools = document.getElementById("chatsTools");
const exportButton = document.getElementById("exportContacts");
const exportWithPhone = document.getElementById("exportWithPhone");

const MESSAGE_POLL_MS = 4000;
const CHAT_LIST_POLL_MS = 15000;
const MAX_UPLOAD_BYTES = 200 * 1024 * 1024; // با MAX_UPLOAD_MB در app.py یکی باشد

const conversationEl = document.querySelector(".conversation");
const welcomeHTML = conversationEl.innerHTML; // برای بازگشت به صفحه‌ی خوش‌آمد
const accountsToggle = document.getElementById("accountsToggle");
const accountsFooter = document.getElementById("accountsFooter");
const accountLabel = document.getElementById("accountLabel");
const brandSub = document.getElementById("brandSub");

let accounts = [];
let platforms = [
    { id: "shad", label: "شاد" },
    { id: "rubika", label: "روبیکا" },
    { id: "bale", label: "بله" }
];
let activeAccountId = null;
let accountEpoch = 0;       // با هر جابجایی زیاد می‌شود؛ پاسخ‌های کهنه دور ریخته می‌شوند
let accountBusy = false;
let accountPanel = null;
let loginDialogOpen = false;
let noAccountShown = false; // تا پنل/پنجره‌ی ورود با هر polling تکرار نشود

let chats = [];
let chatsStatus = "loading"; // loading | ready | error
let contacts = [];
let contactsStatus = "idle"; // idle | loading | ready | error
let activeTab = "chats";
let chatFilter = "";
let selectedChat = null;

// گفتگوی بازِ فعلی (برای polling و جلوگیری از پاسخ‌های کهنه)
let activeView = null;
let messagePollTimer = null;

/* ---------- کمکی‌ها ---------- */

function getChatName(chat) {
    const obj = chat.abs_object || {};

    // گروه‌ها و سرویس‌ها title دارند؛ کاربرها first_name و last_name
    if (obj.title) return obj.title;

    const fullName = [obj.first_name, obj.last_name]
        .filter(Boolean)
        .join(" ")
        .trim();

    if (fullName) return fullName;

    return obj.is_deleted ? "حساب حذف‌شده" : "گفتگوی بدون نام";
}

function getContactName(contact) {
    const fullName = [contact.first_name, contact.last_name]
        .filter(Boolean)
        .join(" ")
        .trim();

    return fullName || contact.username || "مخاطب بدون نام";
}

function getPreview(chat) {
    const message = chat.last_message;

    if (!message) return "هنوز پیامی وجود ندارد";

    let text = describeMessage(message).replace(/\s*\n\s*/g, " ");

    if (isSystemMessage(message)) return text;

    // در گروه‌ها نام فرستنده هم نشان داده می‌شود (برای پیام خودت "شما")
    if (message.author_title && chat.abs_object?.type === "Group") {
        return message.author_title + ": " + text;
    }

    if (message.is_mine) {
        text = "شما: " + text;
    }

    return text;
}

function getInitial(name) {
    return [...name][0] || "?";
}

// timestamp (ثانیه یا میلی‌ثانیه) یا رشته‌ی آماده را به ساعت فارسی تبدیل می‌کند
function formatTime(value) {
    if (value === undefined || value === null || value === "") return "";

    const number = Number(value);
    if (Number.isNaN(number)) return String(value);

    const date = new Date(number > 1e12 ? number : number * 1000);
    if (Number.isNaN(date.getTime())) return String(value);

    return date.toLocaleTimeString("fa-IR", {
        hour: "2-digit",
        minute: "2-digit"
    });
}

function formatSize(bytes) {
    const size = Number(bytes);
    if (!size || size < 0) return "";

    const units = ["بایت", "کیلوبایت", "مگابایت", "گیگابایت"];
    let value = size;
    let unit = 0;

    while (value >= 1024 && unit < units.length - 1) {
        value /= 1024;
        unit++;
    }

    return value.toLocaleString("fa-IR", {
        maximumFractionDigits: unit === 0 ? 0 : 1
    }) + " " + units[unit];
}

// پیام‌های سیستمی مثل «عضو جدید افزوده شد» یا «تاریخچه پاک شد»:
// type برابر NotMessage است، یا Other بدون فرستنده
function isSystemMessage(message) {
    return message.type === "NotMessage" ||
        (message.type === "Other" && !message.author_object_guid);
}

const FILE_KIND_LABELS = {
    Image: "🖼 عکس",
    Video: "🎬 ویدیو",
    VideoMessage: "🎬 ویدیو",
    Voice: "🎤 پیام صوتی",
    Music: "🎵 موسیقی",
    Gif: "GIF",
    File: "📎 فایل"
};

// متن قابل‌نمایش یک پیام را بر اساس نوع آن می‌سازد
// نام فیلدها (file_inline, sticker, ...) فرض شده‌اند؛ بعد از دیدن
// خروجی واقعی /api/messages/structure اگر لازم بود اصلاح می‌شوند
function describeMessage(message) {
    const text = message.text || "";

    if (message.sticker) return "🙂 استیکر";

    // پیام فایل در شاد گاهی type=Other است و text همان نام فایل
    if (
        message.type === "Other" &&
        !message.file_inline &&
        !isSystemMessage(message) &&
        /\.[A-Za-z0-9]{1,6}$/.test(text)
    ) {
        return "📎 " + text;
    }

    const file = message.file_inline;
    let label = "";

    if (file) {
        label = FILE_KIND_LABELS[file.type] || "📎 فایل";

        if (file.file_name && (file.type === "File" || file.type === "Music")) {
            label += " " + file.file_name;
        }
    } else if (!text && message.type && message.type !== "Text") {
        label = "پیام " + message.type;
    }

    if (label && text) return label + "\n" + text;

    return label || text || "پیام غیرمتنی";
}

function getMessageKey(message) {
    return message.message_id ?? `${message.time}-${message.text}`;
}

// ویرایش و حذف باید در امضا باشند تا لیست دوباره رسم شود
function getMessageSignature(message) {
    return getMessageKey(message) + "~" +
        (message.text || "") + "~" +
        (message.is_edited ? 1 : 0);
}

function showToast(text, ok = false) {
    const toast = document.createElement("div");
    toast.textContent = text;

    Object.assign(toast.style, {
        position: "fixed",
        bottom: "24px",
        left: "50%",
        transform: "translateX(-50%)",
        background: ok ? "#1e8e6e" : "#c0392b",
        color: "#fff",
        padding: "10px 18px",
        borderRadius: "10px",
        zIndex: "1000",
        fontSize: "14px",
        boxShadow: "0 4px 14px rgba(0,0,0,0.25)"
    });

    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 3500);
}

function isNearBottom(element) {
    return element.scrollHeight - element.scrollTop - element.clientHeight < 80;
}

function scrollToBottom(element) {
    element.scrollTop = element.scrollHeight;
}

async function postJSON(url, payload, fallbackError) {
    const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
    });

    let result = {};
    try {
        result = await response.json();
    } catch (_) { /* پاسخ JSON نبود */ }

    if (!response.ok) {
        throw new Error(result.error || fallbackError);
    }

    return result;
}

/* ---------- لیست‌ها (گفتگوها و مخاطبین) ---------- */

function createListItem({ name, preview, time, active, onClick, badge }) {
    const item = document.createElement("div");
    item.className = "chat-item";
    if (active) item.classList.add("active");

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = getInitial(name);

    const info = document.createElement("div");
    info.className = "chat-info";

    const top = document.createElement("div");
    top.className = "chat-top";

    const title = document.createElement("div");
    title.className = "chat-name";
    title.textContent = name;
    top.appendChild(title);

    if (time) {
        const timeEl = document.createElement("span");
        timeEl.className = "chat-time";
        timeEl.textContent = time;
        top.appendChild(timeEl);
    }

    const bottom = document.createElement("div");
    bottom.className = "chat-bottom";

    const previewEl = document.createElement("div");
    previewEl.className = "chat-preview";
    previewEl.dir = "auto";
    previewEl.textContent = preview;
    bottom.appendChild(previewEl);

    if (badge) bottom.appendChild(badge);

    info.append(top, bottom);
    item.append(avatar, info);
    item.addEventListener("click", onClick);

    return item;
}

function renderChats(list) {
    chatList.innerHTML = "";

    if (chatsStatus === "error" && !chats.length) {
        chatList.innerHTML =
            '<div class="empty">دریافت گفتگوها ناموفق بود.</div>';
        return;
    }

    if (chatsStatus === "loading" && !chats.length) {
        chatList.innerHTML =
            '<div class="loading">در حال دریافت گفتگوها...</div>';
        return;
    }

    if (!list.length) {
        chatList.innerHTML =
            '<div class="empty">گفتگویی پیدا نشد.</div>';
        return;
    }

    list.forEach(chat => {
        let badge = null;

        if (chat.count_unseen > 0) {
            badge = document.createElement("span");
            badge.className = "unread";
            badge.textContent = chat.count_unseen;
        } else if (chat.is_pinned) {
            badge = document.createElement("span");
            badge.className = "pin";
            badge.textContent = "📌";
        }

        chatList.appendChild(createListItem({
            name: getChatName(chat),
            preview: getPreview(chat),
            time: formatTime(chat.last_message?.time ?? chat.time),
            active: selectedChat === chat.object_guid,
            badge,
            onClick: () => {
                if (selectedChat === chat.object_guid) return;

                selectedChat = chat.object_guid;
                renderList();
                openChat(chat);
            }
        }));
    });
}

function renderContacts(list) {
    chatList.innerHTML = "";

    if (contactsStatus === "loading" && !contacts.length) {
        chatList.innerHTML =
            '<div class="loading">در حال دریافت مخاطبین...</div>';
        return;
    }

    if (contactsStatus === "error" && !contacts.length) {
        chatList.innerHTML =
            '<div class="empty">دریافت مخاطبین ناموفق بود.</div>';
        return;
    }

    if (!list.length) {
        chatList.innerHTML = '<div class="empty">مخاطبی پیدا نشد.</div>';
        return;
    }

    list.forEach(contact => {
        chatList.appendChild(createListItem({
            name: getContactName(contact),
            preview: contact.username ? "@" + contact.username : "مخاطب",
            active: selectedChat === contact.user_guid,
            onClick: () => openContact(contact)
        }));
    });
}

function filterChats(query) {
    const value = query.trim().toLowerCase();

    const types = chatFilter.split(",");

    return chats.filter(chat => {
        if (chatFilter && !types.includes(chat.abs_object?.type)) return false;

        const name = getChatName(chat).toLowerCase();
        const preview = getPreview(chat).toLowerCase();

        return name.includes(value) || preview.includes(value);
    });
}

function filterContacts(query) {
    const value = query.trim().toLowerCase();

    return contacts.filter(contact =>
        getContactName(contact).toLowerCase().includes(value) ||
        (contact.username || "").toLowerCase().includes(value)
    );
}

function renderList() {
    if (activeTab === "chats") {
        renderChats(filterChats(searchInput.value));
    } else {
        renderContacts(filterContacts(searchInput.value));
    }
}

function updateCount() {
    if (activeTab === "chats") {
        chatCount.textContent =
            chatsStatus === "error" ? "خطا" :
            chatsStatus === "loading" ? "در حال دریافت..." :
            chats.length + " گفتگو";
    } else {
        chatCount.textContent =
            contactsStatus === "error" ? "خطا" :
            contactsStatus === "ready" ? contacts.length + " مخاطب" :
            "در حال دریافت...";
    }
}

function setTab(tab) {
    activeTab = tab;

    tabButtons.forEach(button => {
        button.classList.toggle("active", button.dataset.tab === tab);
    });

    const isChats = tab === "chats";
    listTitle.textContent = isChats ? "همه‌ی گفتگوها" : "همه‌ی مخاطبین";
    searchInput.placeholder = isChats
        ? "جستجو در گفتگوها..."
        : "جستجو در مخاطبین...";

    contactsTools.hidden = isChats;
    chatsTools.hidden = !isChats;
    document.getElementById("chatFilters").hidden = !isChats;

    if (!isChats) loadContacts();

    renderList();
    updateCount();
}

// با کلیک روی مخاطب، گفتگوی موجود با او باز می‌شود (یا گفتگوی تازه)
function openContact(contact) {
    if (selectedChat === contact.user_guid) return;

    const existing = chats.find(c => c.object_guid === contact.user_guid);

    const chat = existing || {
        object_guid: contact.user_guid,
        abs_object: {
            first_name: contact.first_name,
            last_name: contact.last_name,
            username: contact.username
        }
    };

    selectedChat = chat.object_guid;
    renderList();
    openChat(chat);
}

/* ---------- منوی پیام و پنجره‌ی تأیید ---------- */

let menuElement = null;

function closeMenu() {
    if (menuElement) {
        menuElement.remove();
        menuElement = null;
    }
}

function openMenu(x, y, items) {
    closeMenu();

    const menu = document.createElement("div");
    menu.className = "msg-menu";

    items.forEach(({ label, danger, action }) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        if (danger) button.classList.add("danger");

        button.addEventListener("click", (event) => {
            event.stopPropagation();
            closeMenu();
            action();
        });

        menu.appendChild(button);
    });

    document.body.appendChild(menu);

    const rect = menu.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(x, innerWidth - rect.width - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(y, innerHeight - rect.height - 8)) + "px";

    menuElement = menu;
}

document.addEventListener("click", (event) => {
    if (menuElement && !menuElement.contains(event.target)) closeMenu();
});
document.addEventListener("scroll", closeMenu, true);

// «all» = حذف برای همه، «me» = حذف برای خودم، null = انصراف
function askDeleteChoice(isMine) {
    return new Promise(resolve => {
        const overlay = document.createElement("div");
        overlay.className = "modal-overlay";

        const box = document.createElement("div");
        box.className = "modal";

        const text = document.createElement("p");
        text.textContent = "این پیام حذف شود؟";

        const actions = document.createElement("div");
        actions.className = "modal-actions";

        const finish = (value) => {
            document.removeEventListener("keydown", onKey);
            overlay.remove();
            resolve(value);
        };

        const onKey = (event) => {
            if (event.key === "Escape") finish(null);
        };

        const addButton = (label, value, danger = false) => {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = label;
            if (danger) button.classList.add("danger");
            button.addEventListener("click", () => finish(value));
            actions.appendChild(button);
        };

        if (isMine) addButton("حذف برای همه", "all", true);
        addButton("حذف برای خودم", "me", true);
        addButton("انصراف", null);

        overlay.addEventListener("click", (event) => {
            if (event.target === overlay) finish(null);
        });
        document.addEventListener("keydown", onKey);

        box.append(text, actions);
        overlay.appendChild(box);
        document.body.appendChild(overlay);
    });
}

/* ---------- فایل: نمایش و دانلود ---------- */

function getFileUrl(chatGuid, message, inline = false) {
    return "/api/files/" +
        encodeURIComponent(chatGuid) + "/" +
        encodeURIComponent(message.message_id) +
        (inline ? "?inline=1" : "");
}

function filenameFromResponse(response) {
    const header = response.headers.get("Content-Disposition") || "";

    const encoded = header.match(/filename\*=UTF-8''([^;]+)/i);
    if (encoded) {
        try {
            return decodeURIComponent(encoded[1]);
        } catch (_) { /* ادامه */ }
    }

    const plain = header.match(/filename="?([^";]+)"?/i);
    return plain ? plain[1] : "";
}

async function downloadAttachment(url, fallbackName, button) {
    if (button) button.disabled = true;

    try {
        const response = await fetch(url);

        if (!response.ok) {
            let message = "دریافت فایل ناموفق بود.";
            try {
                message = (await response.json()).error || message;
            } catch (_) { /* پاسخ JSON نبود */ }
            throw new Error(message);
        }

        const blob = await response.blob();
        const objectUrl = URL.createObjectURL(blob);

        const link = document.createElement("a");
        link.href = objectUrl;
        link.download = filenameFromResponse(response) || fallbackName;
        document.body.appendChild(link);
        link.click();
        link.remove();

        setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);

    } catch (error) {
        showToast(error.message);
    } finally {
        if (button) button.disabled = false;
    }
}

function createFileCard(message, chatGuid) {
    const file = message.file_inline;
    const name = file.file_name || "فایل " + message.message_id;

    const card = document.createElement("div");
    card.className = "file-card";

    const icon = document.createElement("div");
    icon.className = "file-icon";
    icon.textContent =
        (FILE_KIND_LABELS[file.type] || "📎").split(" ")[0];

    const info = document.createElement("div");
    info.className = "file-info";

    const title = document.createElement("div");
    title.className = "file-name";
    title.dir = "auto";
    title.textContent = name;

    const meta = document.createElement("div");
    meta.className = "file-meta";
    meta.textContent = formatSize(file.size);

    info.append(title, meta);

    const button = document.createElement("button");
    button.type = "button";
    button.className = "file-download";
    button.title = "دانلود";
    button.textContent = "⬇";
    button.addEventListener("click", (event) => {
        event.stopPropagation();
        downloadAttachment(getFileUrl(chatGuid, message), name, button);
    });

    card.append(icon, info, button);
    return card;
}

const PLAYABLE = {
    Video: ["video", "video/mp4"],
    VideoMessage: ["video", "video/mp4"],
    Gif: ["video", "video/mp4"],
    Voice: ["audio", "audio/ogg"],
    Music: ["audio", "audio/mpeg"]
};

// فایل فقط بعد از زدن «پخش» دانلود می‌شود
function createPlayer(message, view) {
    const [tag, type] = PLAYABLE[message.file_inline.type];
    const wrapper = document.createElement("div");
    const play = makeElement("button", "play-button", "▶ پخش");
    play.type = "button";

    play.addEventListener("click", async (event) => {
        event.stopPropagation();
        play.disabled = true;
        play.textContent = "در حال دریافت...";

        try {
            const response = await fetch(getFileUrl(view.chatGuid, message));
            if (!response.ok) throw new Error("دریافت فایل ناموفق بود.");
            const blob = await response.blob();
            if (view !== activeView) return;

            const url = URL.createObjectURL(new Blob([blob], { type }));
            view.previews.set(url, url); // هنگام بستن گفتگو آزاد می‌شود

            const player = document.createElement(tag);
            player.className = "media-player";
            player.controls = true;
            player.autoplay = true;
            player.addEventListener("error", () => {
                showToast("پخش ممکن نشد؛ فایل را دانلود کن.");
            });
            player.src = url;
            play.replaceWith(player);
        } catch (error) {
            showToast(error.message);
            play.disabled = false;
            play.textContent = "▶ پخش";
        }
    });

    wrapper.append(createFileCard(message, view.chatGuid), play);
    return wrapper;
}

function createAttachment(message, view) {
    const file = message.file_inline;
    const chatGuid = view.chatGuid;

    if (PLAYABLE[file.type]) {
        return createPlayer(message, view);
    }

    if (file.type !== "Image") {
        return createFileCard(message, chatGuid);
    }

    const wrapper = document.createElement("div");
    wrapper.className = "image-attachment";

    const image = document.createElement("img");
    image.loading = "lazy";
    image.alt = file.file_name || "عکس";
    image.src = getFileUrl(chatGuid, message, true);

    const width = Number(file.width);
    const height = Number(file.height);
    if (width > 0 && height > 0) {
        image.style.aspectRatio = `${width} / ${height}`;
    }

    image.addEventListener("click", () => {
        window.open(getFileUrl(chatGuid, message, true), "_blank", "noopener");
    });

    // اگر عکس باز نشد، کارت فایل (با دکمه‌ی دانلود) نشان بده
    image.addEventListener("error", () => {
        wrapper.replaceWith(createFileCard(message, chatGuid));
    });

    const button = document.createElement("button");
    button.type = "button";
    button.className = "image-download";
    button.title = "دانلود";
    button.textContent = "⬇";
    button.addEventListener("click", (event) => {
        event.stopPropagation();
        downloadAttachment(
            getFileUrl(chatGuid, message),
            file.file_name || "image-" + message.message_id,
            button
        );
    });

    wrapper.append(image, button);
    return wrapper;
}

/* ---------- گفتگوی باز ---------- */

function stopMessagePolling() {
    if (messagePollTimer) {
        clearInterval(messagePollTimer);
        messagePollTimer = null;
    }
}

function destroyView(view) {
    if (!view) return;

    view.previews.forEach(url => URL.revokeObjectURL(url));
    view.previews.clear();
}

function createNote(text) {
    const note = document.createElement("div");
    note.textContent = text;

    Object.assign(note.style, {
        fontSize: "12px",
        opacity: "0.75",
        borderInlineStart: "3px solid currentColor",
        paddingInlineStart: "6px",
        marginBottom: "4px",
        overflow: "hidden",
        textOverflow: "ellipsis",
        whiteSpace: "nowrap"
    });
    note.dir = "auto";

    return note;
}

function buildMessageActions(message, view) {
    const items = [{
        label: "پاسخ",
        action: () => startReply(view, message)
    }];

    if (message.text) {
        items.push({
            label: "کپی متن",
            action: () => {
                navigator.clipboard.writeText(message.text)
                    .then(() => showToast("متن کپی شد.", true))
                    .catch(() => showToast("کپی متن ناموفق بود."));
            }
        });
    }

    if (message.file_inline) {
        items.push({
            label: "دانلود فایل",
            action: () => downloadAttachment(
                getFileUrl(view.chatGuid, message),
                message.file_inline.file_name || "file-" + message.message_id
            )
        });
    }

    // فقط پیام‌های متنیِ خودت قابل ویرایش‌اند
    if (message.is_mine && !message.file_inline && !message.sticker) {
        items.push({
            label: "ویرایش پیام",
            action: () => startEdit(view, message)
        });
    }

    items.push({
        label: "حذف پیام",
        danger: true,
        action: () => deleteMessage(view, message)
    });

    return items;
}

function createMessageBubble(message, pending = false, lookup = null, view = null) {
    if (isSystemMessage(message)) {
        const notice = document.createElement("div");
        notice.textContent = describeMessage(message);

        Object.assign(notice.style, {
            width: "fit-content",
            margin: "6px auto",
            padding: "4px 12px",
            fontSize: "12px",
            opacity: "0.75",
            textAlign: "center",
            background: "rgba(127,127,127,0.15)",
            borderRadius: "12px"
        });

        return notice;
    }

    const bubble = document.createElement("div");
    bubble.className = message.is_mine
        ? "message-bubble outgoing"
        : "message-bubble incoming";

    if (pending) bubble.style.opacity = "0.6";

    if (!message.is_mine && message.author_name) {
        const author = makeElement("div", "message-author", message.author_name);
        author.dir = "auto";
        bubble.appendChild(author);
    }

    // فوروارد
    if (message.forwarded_from) {
        bubble.appendChild(createNote("↪ پیام فوروارد شده"));
    }

    // ریپلای: اگر پیام اصلی بین پیام‌های بارگذاری‌شده بود، خلاصه‌اش را نشان بده
    if (message.reply_to_message_id) {
        const original = lookup?.get(String(message.reply_to_message_id))
            || message.reply_preview;

        const snippet = original
            ? describeMessage(original).replace(/\s*\n\s*/g, " ").slice(0, 60)
            : "پیام";

        bubble.appendChild(createNote("↩ " + snippet));
    }

    // فایل یا عکس (قابل‌دانلود فقط وقتی پیام شناسه دارد)
    const hasAttachment = Boolean(
        message.file_inline &&
        !message.sticker &&
        view &&
        message.message_id !== undefined
    );

    if (hasAttachment) {
        bubble.appendChild(createAttachment(message, view));
    }

    // متن؛ برای پیام فایل فقط توضیح (کپشن) نشان داده می‌شود
    const caption = (message.text || "").trim();
    const showText = hasAttachment
        ? caption && caption !== message.file_inline.file_name
        : true;

    if (showText) {
        const content = document.createElement("div");
        content.className = "message-text";
        content.dir = "auto";
        content.style.whiteSpace = "pre-wrap";
        content.textContent = hasAttachment ? caption : describeMessage(message);
        bubble.appendChild(content);
    }

    const time = document.createElement("div");
    time.className = "message-time";

    if (pending) {
        time.textContent = "در حال ارسال...";
    } else {
        const stamp = formatTime(message.time);
        time.textContent = message.is_edited ? "ویرایش‌شده · " + stamp : stamp;
    }

    bubble.appendChild(time);

    // دکمه‌ی منو (⋮) و راست‌کلیک
    if (!pending && view && message.message_id !== undefined) {
        const menuButton = document.createElement("button");
        menuButton.type = "button";
        menuButton.className = "msg-menu-button";
        menuButton.title = "گزینه‌ها";
        menuButton.textContent = "⋮";

        menuButton.addEventListener("click", (event) => {
            event.stopPropagation();
            const rect = menuButton.getBoundingClientRect();
            openMenu(rect.left, rect.bottom + 4, buildMessageActions(message, view));
        });

        bubble.appendChild(menuButton);

        bubble.addEventListener("contextmenu", (event) => {
            event.preventDefault();
            openMenu(event.clientX, event.clientY, buildMessageActions(message, view));
        });
    }

    return bubble;
}

async function fetchMessages(chatGuid, before = null) {
    const response = await fetch(
        "/api/messages/" + encodeURIComponent(chatGuid) +
        (before ? "?before=" + encodeURIComponent(before) : "")
    );

    if (!response.ok) {
        throw new Error("دریافت پیام‌ها ناموفق بود");
    }

    return response.json();
}

function byId(a, b) {
    const x = BigInt(a.message_id);
    const y = BigInt(b.message_id);
    return x < y ? -1 : x > y ? 1 : 0;
}

// فقط پیام‌های تازه یا تغییرکرده ساخته می‌شوند تا پخش ویدئو قطع نشود
function renderMessages(view) {
    const area = view.messagesArea;
    const lookup = view.history;
    const wanted = [];

    if (view.hasOlder) {
        if (!view.olderButton) {
            view.olderButton = makeElement("button", "older-button", "پیام‌های قدیمی‌تر");
            view.olderButton.type = "button";
            view.olderButton.addEventListener("click", () => loadOlder(view));
        }
        wanted.push(view.olderButton);
    }

    [...lookup.values()].sort(byId).forEach(message => {
        const id = String(message.message_id);
        const signature = getMessageSignature(message) + "~" +
            (message.author_name || "") + "~" +
            (message.reply_preview?.text || "");

        let entry = view.nodes.get(id);
        if (!entry || entry.signature !== signature) {
            entry = {
                signature,
                node: createMessageBubble(message, false, lookup, view)
            };
            view.nodes.set(id, entry);
        }
        wanted.push(entry.node);
    });

    if (!lookup.size) {
        area.textContent = "پیامی برای نمایش وجود ندارد.";
        return;
    }

    const keep = new Set(wanted);
    [...area.childNodes].forEach(node => {
        if (!keep.has(node)) node.remove();
    });

    wanted.forEach((node, index) => {
        if (area.childNodes[index] !== node) {
            area.insertBefore(node, area.childNodes[index] || null);
        }
    });
}

async function loadOlder(view) {
    if (view.loading || !view.history.size) return;

    view.loading = true;
    view.olderButton.disabled = true;

    try {
        const oldest = [...view.history.values()].sort(byId)[0];
        const data = await fetchMessages(view.chatGuid, oldest.message_id);
        if (view !== activeView) return;

        let added = 0;
        data.messages.forEach(message => {
            const id = String(message.message_id);
            if (!view.history.has(id)) added++;
            view.history.set(id, message);
        });
        view.hasOlder = data.has_more && added > 0;

        const area = view.messagesArea;
        const fromBottom = area.scrollHeight - area.scrollTop;
        renderMessages(view);
        area.scrollTop = area.scrollHeight - fromBottom;

    } catch (error) {
        showToast(error.message);
    } finally {
        view.loading = false;
        view.olderButton.disabled = false;
    }
}

// آخرین صفحه را می‌گیرد و با پیام‌های قبلاً بارگذاری‌شده ادغام می‌کند
async function refreshMessages(view, { forceScroll = false, force = false } = {}) {
    if (view.loading || view.sending) {
        if (force || forceScroll) view.pendingForce = true;
        return;
    }

    view.loading = true;

    try {
        const data = await fetchMessages(view.chatGuid);

        // اگر کاربر در این فاصله گفتگوی دیگری باز کرده، نتیجه را دور بریز
        if (view !== activeView) return;

        const latest = data.messages;
        const ids = new Set(latest.map(m => String(m.message_id)));

        // پیامی که در بازه‌ی صفحه‌ی آخر بوده و دیگر نیست، حذف شده است
        view.history.forEach((message, id) => {
            const inWindow = !latest.length || byId(message, latest[0]) >= 0;
            if (inWindow && !ids.has(id)) {
                view.history.delete(id);
                view.nodes.delete(id);
            }
        });
        latest.forEach(m => view.history.set(String(m.message_id), m));

        if (view.firstLoad) view.hasOlder = data.has_more;

        const signature = latest.map(getMessageSignature).join("|");
        if (signature === view.signature && !forceScroll && !force) return;
        view.signature = signature;

        const area = view.messagesArea;
        const stick = view.firstLoad || forceScroll || isNearBottom(area);

        closeMenu();
        renderMessages(view);

        if (stick) scrollToBottom(area);
        view.firstLoad = false;

    } catch (error) {
        if (view === activeView && view.firstLoad) {
            view.messagesArea.textContent = "خطا در دریافت پیام‌ها.";
        }
        console.error(error);
    } finally {
        view.loading = false;

        if (view.pendingForce && view === activeView) {
            view.pendingForce = false;
            refreshMessages(view, { force: true });
        }
    }
}

/* ---------- ویرایش و حذف ---------- */

function startReply(view, message) {
    if (view.editing) cancelEdit(view);
    view.replyTo = message;
    view.renderBanner();
    view.input.focus();
}

function cancelReply(view) {
    view.replyTo = null;
    view.renderBanner();
    view.input.focus();
}

function startEdit(view, message) {
    view.replyTo = null;
    // ضمیمه‌ها در حالت ویرایش کنار گذاشته می‌شوند
    clearStagedFiles(view);

    view.editing = message;
    view.input.value = message.text || "";
    view.renderBanner();
    view.input.focus();
}

function cancelEdit(view) {
    view.editing = null;
    view.input.value = "";
    view.renderBanner();
    view.input.focus();
}

async function submitEdit(view, text) {
    const original = view.editing;

    if (!text) {
        showToast("متن پیام نمی‌تواند خالی باشد.");
        return;
    }

    if (text === (original.text || "").trim()) {
        cancelEdit(view);
        return;
    }

    view.sending = true;
    view.sendButton.disabled = true;

    let success = false;

    try {
        await postJSON("/api/messages/edit", {
            chat_guid: view.chatGuid,
            message_id: String(original.message_id),
            text
        }, "ویرایش پیام ناموفق بود.");

        const stored = view.history.get(String(original.message_id));
        if (stored) Object.assign(stored, { text, is_edited: true });

        view.editing = null;
        view.input.value = "";
        view.renderBanner();
        success = true;

    } catch (error) {
        showToast(error.message);
    } finally {
        view.sending = false;
        view.sendButton.disabled = false;
        view.input.focus();
    }

    if (success) await refreshMessages(view, { force: true });
}

async function deleteMessage(view, message) {
    const choice = await askDeleteChoice(Boolean(message.is_mine));
    if (!choice) return;

    try {
        await postJSON("/api/messages/delete", {
            chat_guid: view.chatGuid,
            message_id: String(message.message_id),
            for_everyone: choice === "all"
        }, "حذف پیام ناموفق بود.");

        view.history.delete(String(message.message_id));
        view.nodes.delete(String(message.message_id));

        if (
            view.editing &&
            String(view.editing.message_id) === String(message.message_id)
        ) {
            cancelEdit(view);
        }

        await refreshMessages(view, { force: true });

    } catch (error) {
        showToast(error.message);
    }
}

/* ---------- ارسال فایل و عکس ---------- */

function stageFiles(view, fileList) {
    if (view.editing) {
        showToast("در حالت ویرایش نمی‌شود فایل ضمیمه کرد.");
        return;
    }

    for (const file of fileList) {
        if (file.size === 0) {
            showToast(`«${file.name}» خالی است.`);
            continue;
        }

        if (file.size > MAX_UPLOAD_BYTES) {
            showToast(`«${file.name}» بیشتر از ${formatSize(MAX_UPLOAD_BYTES)} است.`);
            continue;
        }

        view.files.push(file);
    }

    view.renderBanner();
    view.input.focus();
}

function removeStagedFile(view, file) {
    const index = view.files.indexOf(file);
    if (index !== -1) view.files.splice(index, 1);

    const url = view.previews.get(file);
    if (url) {
        URL.revokeObjectURL(url);
        view.previews.delete(file);
    }
}

function clearStagedFiles(view) {
    [...view.files].forEach(file => removeStagedFile(view, file));
}

function uploadFile(chatGuid, file, caption, replyTo, onProgress) {
    return new Promise((resolve, reject) => {
        const form = new FormData();
        form.append("chat_guid", chatGuid);
        form.append("text", caption || "");
        form.append("file", file, file.name);
        if (replyTo) form.append("reply_to", replyTo);

        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/messages/send-file");

        xhr.upload.onprogress = (event) => {
            if (event.lengthComputable) {
                onProgress(Math.round(event.loaded / event.total * 100));
            }
        };

        xhr.onload = () => {
            let result = {};
            try {
                result = JSON.parse(xhr.responseText);
            } catch (_) { /* پاسخ JSON نبود */ }

            if (xhr.status >= 200 && xhr.status < 300) {
                resolve(result);
            } else {
                reject(new Error(result.error || "ارسال فایل ناموفق بود."));
            }
        };

        xhr.onerror = () => reject(new Error("ارتباط با برنامه برقرار نشد."));
        xhr.send(form);
    });
}

async function submitFiles(view, text) {
    const files = [...view.files];
    let caption = text;

    view.sending = true;
    view.sendButton.disabled = true;
    view.attachButton.disabled = true;
    view.input.value = "";

    let failed = false;

    for (const file of files) {
        const bubble = createMessageBubble(
            { text: "📎 " + file.name, is_mine: true },
            true
        );
        view.messagesArea.appendChild(bubble);
        scrollToBottom(view.messagesArea);

        const timeLabel = bubble.querySelector(".message-time");

        try {
            const replyTo = view.replyTo?.message_id;
            await uploadFile(view.chatGuid, file, caption, replyTo, (percent) => {
                timeLabel.textContent = percent < 100
                    ? "در حال بارگذاری " + percent.toLocaleString("fa-IR") + "٪"
                    : "در حال ارسال...";
            });

            caption = ""; // توضیح فقط برای فایل اول است
            view.replyTo = null;
            removeStagedFile(view, file);
            bubble.remove();

        } catch (error) {
            bubble.remove();
            showToast(`«${file.name}»: ${error.message}`);
            failed = true;
            break;
        }
    }

    // اگر فایل اول ارسال نشد، توضیح نوشته‌شده از دست نرود
    if (failed && caption) view.input.value = caption;

    view.sending = false;
    view.sendButton.disabled = false;
    view.attachButton.disabled = false;
    view.renderBanner();
    view.input.focus();

    await refreshMessages(view, { forceScroll: true });
}

/* ---------- خروجی HTML از گفتگوها ---------- */

function makeElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
}

let exportDialogOpen = false;

// presetGuid: گفتگویی که از سربرگ آمده و از قبل انتخاب می‌شود
function openExportDialog(presetGuid = null) {
    if (exportDialogOpen) return;

    if (!chats.length) {
        showToast("لیست گفتگوها هنوز دریافت نشده است.");
        return;
    }

    exportDialogOpen = true;

    const overlay = makeElement("div", "modal-overlay");
    const box = makeElement("div", "modal wide");
    overlay.appendChild(box);

    const selected = new Set(presetGuid ? [presetGuid] : []);
    let mode = presetGuid ? "custom" : "all";
    let jobId = null;
    let pollTimer = null;
    let running = false;

    const close = () => {
        clearInterval(pollTimer);
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        exportDialogOpen = false;
    };

    const onKey = (event) => {
        if (event.key === "Escape" && !running) close();
    };

    document.addEventListener("keydown", onKey);
    overlay.addEventListener("click", (event) => {
        if (event.target === overlay && !running) close();
    });

    /* --- مرحله‌ی انتخاب --- */
    function renderChoice() {
        box.innerHTML = "";
        box.appendChild(makeElement("p", "", "خروجی HTML از گفتگوها"));

        const options = [
            ["all", `همه‌ی گفتگوها (${chats.length.toLocaleString("fa-IR")})`],
            ["custom", "انتخاب دلخواه"]
        ];

        const radios = makeElement("div", "radio-group");
        options.forEach(([value, label]) => {
            const row = makeElement("label", "radio-row");
            const radio = document.createElement("input");
            radio.type = "radio";
            radio.name = "exportMode";
            radio.checked = mode === value;
            radio.addEventListener("change", () => {
                mode = value;
                renderChoice();
            });
            row.append(radio, makeElement("span", "", label));
            radios.appendChild(row);
        });
        box.appendChild(radios);

        const counter = makeElement("div", "export-counter");
        const startButton = makeElement("button", "primary", "شروع");
        startButton.type = "button";

        const refreshState = () => {
            const count = mode === "all" ? chats.length : selected.size;
            counter.textContent = count.toLocaleString("fa-IR") + " گفتگو انتخاب شده";
            startButton.disabled = count === 0;
        };

        if (mode === "custom") {
            const filter = document.createElement("input");
            filter.type = "search";
            filter.className = "export-filter";
            filter.placeholder = "جستجوی گفتگو...";

            const quick = makeElement("div", "export-quick");
            const allButton = makeElement("button", "", "انتخاب همه");
            const noneButton = makeElement("button", "", "هیچ‌کدام");
            allButton.type = noneButton.type = "button";
            quick.append(allButton, noneButton);

            const list = makeElement("div", "export-list");
            const checkboxes = [];

            chats.forEach(chat => {
                const name = getChatName(chat);
                const row = makeElement("label", "export-item");
                const box_ = document.createElement("input");
                box_.type = "checkbox";
                box_.checked = selected.has(chat.object_guid);
                box_.addEventListener("change", () => {
                    box_.checked
                        ? selected.add(chat.object_guid)
                        : selected.delete(chat.object_guid);
                    refreshState();
                });
                row.append(box_, makeElement("span", "", name));
                list.appendChild(row);
                checkboxes.push({ row, box_, name: name.toLowerCase(), chat });
            });

            filter.addEventListener("input", () => {
                const query = filter.value.trim().toLowerCase();
                checkboxes.forEach(item => {
                    item.row.hidden = Boolean(query) && !item.name.includes(query);
                });
            });

            // انتخاب همه/هیچ فقط روی موارد قابل‌دیدنِ جستجو
            const setVisible = (value) => {
                checkboxes.forEach(item => {
                    if (item.row.hidden) return;
                    item.box_.checked = value;
                    value
                        ? selected.add(item.chat.object_guid)
                        : selected.delete(item.chat.object_guid);
                });
                refreshState();
            };
            allButton.addEventListener("click", () => setVisible(true));
            noneButton.addEventListener("click", () => setVisible(false));

            box.append(filter, quick, list);
        }

        box.appendChild(counter);

        const actions = makeElement("div", "modal-actions row");
        const cancelButton = makeElement("button", "", "انصراف");
        cancelButton.type = "button";
        cancelButton.addEventListener("click", close);
        startButton.addEventListener("click", startExport);
        actions.append(startButton, cancelButton);
        box.appendChild(actions);

        refreshState();
    }

    /* --- مرحله‌ی پیشرفت --- */
    function renderProgress() {
        box.innerHTML = "";
        box.appendChild(makeElement("p", "", "در حال گرفتن خروجی..."));

        const status = makeElement("div", "export-status", "در حال شروع...");
        const bar = makeElement("div", "progress-bar");
        const fill = makeElement("div", "progress-fill");
        bar.appendChild(fill);

        const note = makeElement(
            "div", "export-note",
            "گفتگوهای بزرگ زمان می‌برند. این پنجره را باز نگه دار."
        );

        const cancelButton = makeElement("button", "", "لغو");
        cancelButton.type = "button";
        cancelButton.addEventListener("click", async () => {
            cancelButton.disabled = true;
            try {
                await postJSON(`/api/export/${jobId}/cancel`, {}, "لغو ناموفق بود.");
            } catch (error) {
                showToast(error.message);
            }
        });

        const actions = makeElement("div", "modal-actions");
        actions.appendChild(cancelButton);
        box.append(status, bar, note, actions);

        return { status, fill };
    }

    async function startExport() {
        const guids = mode === "all"
            ? chats.map(chat => chat.object_guid)
            : chats.map(chat => chat.object_guid).filter(g => selected.has(g));

        running = true;
        const ui = renderProgress();

        try {
            const result = await postJSON(
                "/api/export", { chat_guids: guids }, "شروع خروجی ناموفق بود."
            );
            jobId = result.job_id;
        } catch (error) {
            showToast(error.message);
            running = false;
            close();
            return;
        }

        pollTimer = setInterval(async () => {
            try {
                const response = await fetch("/api/export/" + jobId);
                if (!response.ok) throw new Error("وضعیت خروجی در دسترس نیست.");
                const job = await response.json();

                const index = job.chat_index.toLocaleString("fa-IR");
                const total = job.total_chats.toLocaleString("fa-IR");
                ui.status.textContent =
                    `گفتگو ${index} از ${total}: ${job.chat_name} ` +
                    `(${job.messages_done.toLocaleString("fa-IR")} پیام)`;
                ui.fill.style.width =
                    Math.max(0, (job.chat_index - 1) / job.total_chats * 100) + "%";

                if (job.status === "running") return;

                clearInterval(pollTimer);
                running = false;

                if (job.status === "done") {
                    ui.fill.style.width = "100%";
                    await downloadAttachment(
                        `/api/export/${jobId}/download`, "shad_chats.html"
                    );
                    showToast("خروجی آماده و ذخیره شد.", true);
                } else if (job.status === "error") {
                    showToast(job.error || "گرفتن خروجی ناموفق بود.");
                }

                close();

            } catch (error) {
                clearInterval(pollTimer);
                running = false;
                showToast(error.message);
                close();
            }
        }, 1000);
    }

    document.body.appendChild(overlay);
    renderChoice();
}

document.getElementById("exportChats")
    .addEventListener("click", () => openExportDialog());

/* ---------- باز کردن گفتگو ---------- */

function openChat(chat) {
    stopMessagePolling();
    closeMenu();
    destroyView(activeView);

    const conversation = document.querySelector(".conversation");
    conversation.innerHTML = "";

    // سربرگ
    const header = document.createElement("div");
    header.className = "conversation-header";

    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = getInitial(getChatName(chat));

    const title = document.createElement("div");
    title.className = "conversation-title";
    title.textContent = getChatName(chat);

    const exportChatButton = document.createElement("button");
    exportChatButton.type = "button";
    exportChatButton.className = "header-button";
    exportChatButton.title = "خروجی HTML از این گفتگو";
    exportChatButton.textContent = "⬇ خروجی";
    exportChatButton.addEventListener("click", () => {
        openExportDialog(chat.object_guid);
    });

    header.append(avatar, title, exportChatButton);

    // پیام‌ها
    const messagesArea = document.createElement("div");
    messagesArea.className = "messages-area";
    messagesArea.textContent = "در حال دریافت پیام‌ها...";

    conversation.style.display = "flex";
    conversation.style.flexDirection = "column";
    conversation.style.justifyContent = "flex-start";

    // نوار ویرایش / فایل‌های انتخاب‌شده
    const banner = document.createElement("div");
    banner.className = "composer-banner";
    banner.hidden = true;

    // کادر ارسال
    const composer = document.createElement("form");
    composer.className = "message-composer";

    const attachButton = document.createElement("button");
    attachButton.type = "button";
    attachButton.className = "attach-button";
    attachButton.title = "ارسال فایل یا عکس";
    attachButton.textContent = "📎";

    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.multiple = true;
    fileInput.hidden = true;

    const input = document.createElement("input");
    input.type = "text";
    input.placeholder = "پیامت را بنویس...";
    input.autocomplete = "off";
    input.dir = "auto";

    const sendButton = document.createElement("button");
    sendButton.type = "submit";
    sendButton.textContent = "➤";

    composer.append(attachButton, fileInput, input, sendButton);
    conversation.append(header, messagesArea, banner, composer);

    const view = {
        chatGuid: chat.object_guid,
        messagesArea,
        input,
        sendButton,
        attachButton,
        signature: null,
        firstLoad: true,
        loading: false,
        sending: false,
        pendingForce: false,
        editing: null,
        replyTo: null,
        history: new Map(),
        nodes: new Map(),
        hasOlder: false,
        olderButton: null,
        files: [],
        previews: new Map(),
        renderBanner: null
    };

    view.renderBanner = () => {
        banner.innerHTML = "";
        banner.hidden = !(view.editing || view.replyTo || view.files.length);

        input.placeholder = view.editing
            ? "متن جدید پیام..."
            : view.files.length
                ? "توضیح (اختیاری)..."
                : "پیامت را بنویس...";

        if (view.editing) {
            const row = document.createElement("div");
            row.className = "banner-row";

            const label = document.createElement("div");
            label.className = "banner-label";
            label.dir = "auto";
            label.textContent = "✏️ ویرایش پیام: " +
                (view.editing.text || "").replace(/\s*\n\s*/g, " ").slice(0, 70);

            const cancel = document.createElement("button");
            cancel.type = "button";
            cancel.className = "banner-close";
            cancel.title = "انصراف";
            cancel.textContent = "✕";
            cancel.addEventListener("click", () => cancelEdit(view));

            row.append(label, cancel);
            banner.appendChild(row);
            return;
        }

        if (view.replyTo) {
            const row = makeElement("div", "banner-row");
            const label = makeElement("div", "banner-label", "↩ پاسخ به: " +
                describeMessage(view.replyTo).replace(/\s*\n\s*/g, " ").slice(0, 70));
            label.dir = "auto";

            const cancel = makeElement("button", "banner-close", "✕");
            cancel.type = "button";
            cancel.title = "انصراف";
            cancel.addEventListener("click", () => cancelReply(view));

            row.append(label, cancel);
            banner.appendChild(row);
        }

        view.files.forEach(file => {
            const chip = document.createElement("div");
            chip.className = "file-chip";

            if (file.type.startsWith("image/")) {
                let url = view.previews.get(file);
                if (!url) {
                    url = URL.createObjectURL(file);
                    view.previews.set(file, url);
                }

                const thumb = document.createElement("img");
                thumb.src = url;
                thumb.alt = "";
                chip.appendChild(thumb);
            } else {
                const icon = document.createElement("span");
                icon.className = "chip-icon";
                icon.textContent = "📎";
                chip.appendChild(icon);
            }

            const name = document.createElement("span");
            name.className = "chip-name";
            name.dir = "auto";
            name.textContent = file.name;

            const size = document.createElement("span");
            size.className = "chip-size";
            size.textContent = formatSize(file.size);

            const remove = document.createElement("button");
            remove.type = "button";
            remove.className = "banner-close";
            remove.title = "حذف از لیست";
            remove.textContent = "✕";
            remove.addEventListener("click", () => {
                if (view.sending) return;
                removeStagedFile(view, file);
                view.renderBanner();
            });

            chip.append(name, size, remove);
            banner.appendChild(chip);
        });
    };

    activeView = view;

    // انتخاب فایل
    attachButton.addEventListener("click", () => fileInput.click());

    fileInput.addEventListener("change", () => {
        stageFiles(view, [...fileInput.files]);
        fileInput.value = "";
    });

    // چسباندن عکس (Ctrl+V)
    input.addEventListener("paste", (event) => {
        const files = [...(event.clipboardData?.files || [])];
        if (!files.length) return;

        event.preventDefault();
        stageFiles(view, files);
    });

    // کشیدن و رها کردن فایل روی پیام‌ها
    messagesArea.addEventListener("dragover", (event) => {
        if (!event.dataTransfer?.types.includes("Files")) return;

        event.preventDefault();
        messagesArea.classList.add("dragging");
    });

    messagesArea.addEventListener("dragleave", (event) => {
        if (!messagesArea.contains(event.relatedTarget)) {
            messagesArea.classList.remove("dragging");
        }
    });

    messagesArea.addEventListener("drop", (event) => {
        if (!event.dataTransfer?.files.length) return;

        event.preventDefault();
        messagesArea.classList.remove("dragging");
        stageFiles(view, [...event.dataTransfer.files]);
    });

    // Esc در کادر نوشتن، ویرایش را لغو می‌کند
    input.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (view.editing) cancelEdit(view);
        else if (view.replyTo) cancelReply(view);
    });

    composer.addEventListener("submit", async (event) => {
        event.preventDefault();

        if (view.sending) return;

        const text = input.value.trim();

        if (view.editing) {
            await submitEdit(view, text);
            return;
        }

        if (view.files.length) {
            await submitFiles(view, text);
            return;
        }

        if (!text) return;

        view.sending = true;
        sendButton.disabled = true;
        input.value = "";

        // نمایش فوری پیام (optimistic)
        const pendingBubble = createMessageBubble(
            { text, is_mine: true },
            true
        );
        messagesArea.appendChild(pendingBubble);
        scrollToBottom(messagesArea);

        try {
            await postJSON("/api/messages/send", {
                chat_guid: chat.object_guid,
                text: text,
                reply_to: view.replyTo?.message_id
            }, "ارسال پیام ناموفق بود.");

            view.replyTo = null;
            view.renderBanner();

            view.sending = false;
            pendingBubble.remove();
            await refreshMessages(view, { forceScroll: true });

        } catch (error) {
            pendingBubble.remove();
            input.value = text; // متن را برگردان تا از دست نرود
            showToast(error.message);
        } finally {
            view.sending = false;
            sendButton.disabled = false;
            input.focus();
        }
    });

    refreshMessages(view);
    input.focus();

    messagePollTimer = setInterval(() => {
        if (!document.hidden) refreshMessages(view);
    }, MESSAGE_POLL_MS);
}

/* ---------- حساب‌ها: جابجایی، ورود، خروج ---------- */

function updateAccountLabel() {
    const active = accounts.find(a => a.id === activeAccountId);
    const name = active ? active.platform_label : "";

    accountLabel.textContent = active
        ? "متصل به " + name + " · " + active.label
        : "حساب فعالی وجود ندارد";

    brandSub.textContent = active ? "پیام‌رسان " + name : "شاد، روبیکا و بله";

    const status = document.getElementById("connectionStatus");
    if (status) {
        status.textContent = active
            ? "متصل به حساب " + name
            : "حساب فعالی وجود ندارد";
    }
}

async function loadAccounts() {
    try {
        const response = await fetch("/api/accounts");
        const data = await response.json();

        accounts = data.accounts || [];
        if (data.platforms && data.platforms.length) platforms = data.platforms;
        activeAccountId = data.active || null;
    } catch (error) {
        console.error(error);
    }

    updateAccountLabel();
    return accounts;
}

// همه‌ی چیزهایی که مال حساب قبلی بود پاک می‌شود
function resetAppState() {
    accountEpoch++;

    stopMessagePolling();
    closeMenu();
    destroyView(activeView);
    activeView = null;

    chats = [];
    chatsStatus = "loading";
    contacts = [];
    contactsStatus = "idle";
    selectedChat = null;

    searchInput.value = "";
    conversationEl.innerHTML = welcomeHTML;
    conversationEl.removeAttribute("style");

    setTab("chats");
}

async function afterAccountChange() {
    noAccountShown = false;
    resetAppState();
    await loadAccounts();
    loadChats();
}

function handleNoAccount() {
    chatsStatus = "error";
    renderList();
    updateCount();

    if (noAccountShown) return;
    noAccountShown = true;

    loadAccounts().then(list => {
        if (!list.length) {
            openLoginDialog({ required: true });
        } else {
            showToast("حساب فعالی نیست؛ یکی را انتخاب کن یا حساب جدید اضافه کن.");
            openAccountPanel();
        }
    });
}

async function switchAccount(id) {
    if (accountBusy || id === activeAccountId) return;

    accountBusy = true;
    closeAccountPanel();
    showToast("در حال جابجایی حساب...", true);

    try {
        await postJSON("/api/accounts/switch", { id }, "جابجایی حساب ناموفق بود.");
        await afterAccountChange();
    } catch (error) {
        showToast(error.message);
        await loadAccounts();
    } finally {
        accountBusy = false;
    }
}

// «terminate» = پایان نشست در خود پیام‌رسان، «local» = فقط حذف از این برنامه، null = انصراف
function askLogoutChoice(account) {
    return new Promise(resolve => {
        const overlay = makeElement("div", "modal-overlay");
        const box = makeElement("div", "modal wide");
        const actions = makeElement("div", "modal-actions");

        box.appendChild(makeElement("p", "", "خروج از «" + account.label + "»؟"));
        box.appendChild(makeElement(
            "div", "modal-hint",
            "«خروج کامل» نشست این برنامه را در خود " + account.platform_label +
            " هم می‌بندد. «فقط حذف از برنامه» حساب را از اینجا پاک می‌کند ولی " +
            "نشست در " + account.platform_label +
            " (بخش دستگاه‌های فعال) باز می‌ماند."
        ));

        const finish = (value) => {
            document.removeEventListener("keydown", onKey);
            overlay.remove();
            resolve(value);
        };
        const onKey = (event) => {
            if (event.key === "Escape") finish(null);
        };
        const add = (label, value, danger = false) => {
            const button = makeElement("button", danger ? "danger" : "", label);
            button.type = "button";
            button.addEventListener("click", () => finish(value));
            actions.appendChild(button);
        };

        add("خروج کامل (پایان نشست در " + account.platform_label + ")",
            "terminate", true);
        add("فقط حذف از این برنامه", "local", true);
        add("انصراف", null);

        overlay.addEventListener("click", (event) => {
            if (event.target === overlay) finish(null);
        });
        document.addEventListener("keydown", onKey);

        box.appendChild(actions);
        overlay.appendChild(box);
        document.body.appendChild(overlay);
    });
}

async function logoutAccount(account) {
    if (accountBusy) return;

    closeAccountPanel();

    const choice = await askLogoutChoice(account);
    if (!choice) return;

    accountBusy = true;

    try {
        const result = await postJSON("/api/accounts/logout", {
            id: account.id,
            terminate: choice === "terminate"
        }, "خروج از حساب ناموفق بود.");

        if (choice === "terminate" && result.terminated === false) {
            showToast(
                "از برنامه حذف شد، ولی پایان نشست در " +
                account.platform_label + " انجام نشد."
            );
        } else {
            showToast("از حساب خارج شدی.", true);
        }

        const wasActive = account.id === activeAccountId;

        if (wasActive) {
            await afterAccountChange();
        } else {
            await loadAccounts();
        }

        if (!accounts.length) openLoginDialog({ required: true });

    } catch (error) {
        showToast(error.message);
        await loadAccounts();
    } finally {
        accountBusy = false;
    }
}

/* پنل حساب‌ها */

function closeAccountPanel() {
    if (accountPanel) {
        accountPanel.remove();
        accountPanel = null;
    }
}

async function openAccountPanel() {
    if (accountPanel) {
        closeAccountPanel();
        return;
    }

    await loadAccounts();

    const panel = makeElement("div", "account-panel");
    panel.appendChild(makeElement("div", "account-panel-title", "حساب‌ها"));

    accounts.forEach(account => {
        const row = makeElement("div", "account-row");
        if (account.active) row.classList.add("active");

        row.appendChild(makeElement("div", "avatar", getInitial(account.label)));

        const info = makeElement("div", "account-info");
        const nameRow = makeElement("div", "account-name-row");
        const name = makeElement("div", "account-name", account.label);
        name.dir = "auto";
        nameRow.append(
            name,
            makeElement(
                "span", "platform-chip platform-" + account.platform,
                account.platform_label
            )
        );
        info.appendChild(nameRow);

        if (account.username) {
            const sub = makeElement("div", "account-sub", "@" + account.username);
            sub.dir = "ltr";
            info.appendChild(sub);
        }
        row.appendChild(info);

        if (account.active) {
            row.appendChild(makeElement("span", "account-check", "✓"));
        }

        const logout = makeElement("button", "account-logout", "خروج");
        logout.type = "button";
        logout.title = "خروج از این حساب";
        logout.addEventListener("click", (event) => {
            event.stopPropagation();
            logoutAccount(account);
        });
        row.appendChild(logout);

        row.addEventListener("click", () => switchAccount(account.id));
        panel.appendChild(row);
    });

    const add = makeElement("button", "account-add", "＋ افزودن حساب");
    add.type = "button";
    add.addEventListener("click", () => {
        closeAccountPanel();
        openLoginDialog();
    });
    panel.appendChild(add);

    panel.appendChild(makeElement(
        "div", "account-credit", "DataChat · ساخته شده توسط KW Parsa"
    ));

    document.querySelector(".sidebar").appendChild(panel);
    accountPanel = panel;
}

accountsToggle.addEventListener("click", (event) => {
    event.stopPropagation();
    openAccountPanel();
});

accountsFooter.addEventListener("click", (event) => {
    event.stopPropagation();
    openAccountPanel();
});

document.addEventListener("click", (event) => {
    if (accountPanel && !accountPanel.contains(event.target)) closeAccountPanel();
});

/* ---------- درباره سازنده ---------- */

const ABOUT_GITHUB = "https://github.com/kwparsaa-arch";

const ABOUT_TEXT = [
    "سلام! من KW Parsa یک علاقه‌مند به دنیای فناوری، برنامه‌نویسی و توسعه نرم‌افزار هستم.",
    "همیشه برام جذاب بوده که بدونم ابزارها و سیستم‌هایی که هر روز ازشون استفاده می‌کنیم چطور ساخته می‌شن و چه چیزی پشت عملکرد اون‌ها قرار داره.",
    "به یادگیری فناوری‌های جدید، کشف راه‌حل‌های خلاقانه و تبدیل ایده‌ها به ابزارهای کاربردی علاقه دارم. باور دارم بهترین راه یادگیری، ساختن و تجربه کردنه؛ به همین دلیل تلاش می‌کنم آموخته‌هام رو در قالب پروژه‌های واقعی به کار بگیرم.",
    "DataChat هم یکی از همین تجربه‌هاست؛ پروژه‌ای که با هدف ساخت ابزاری کاربردی برای مدیریت، استخراج و آرشیو اطلاعات پیام‌رسان‌ها توسعه دادم.",
    "برای من برنامه‌نویسی فقط نوشتن کد نیست؛ مسیری برای یادگیری، خلاقیت و ساختن چیزهاییه که می‌تونن مفید باشن.",
    "همیشه در حال یادگیری، ساختن و پیشرفت. مارا در گیت هاب دنبال کنید"
];

let aboutDialogOpen = false;

function openAboutDialog() {
    if (aboutDialogOpen) return;
    aboutDialogOpen = true;

    const overlay = makeElement("div", "modal-overlay");
    const box = makeElement("div", "modal wide about-box");

    const head = makeElement("div", "about-head");
    head.appendChild(makeElement("div", "avatar about-avatar", "KP"));

    const titles = makeElement("div", "about-titles");
    titles.appendChild(makeElement("div", "about-title", "درباره سازنده"));
    const name = makeElement("div", "about-name", "KW Parsa");
    name.dir = "ltr";
    titles.appendChild(name);
    head.appendChild(titles);
    box.appendChild(head);

    const text = makeElement("div", "about-text");
    ABOUT_TEXT.forEach(paragraph => {
        text.appendChild(makeElement("div", "about-par", paragraph));
    });
    box.appendChild(text);

    const link = document.createElement("a");
    link.className = "about-link";
    link.href = ABOUT_GITHUB;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.dir = "ltr";
    link.textContent = "GitHub · kwparsaa-arch";
    box.appendChild(link);

    box.appendChild(makeElement(
        "div", "about-version", "DataChat · ساخته شده توسط KW Parsa"
    ));

    const actions = makeElement("div", "modal-actions");
    const closeButton = makeElement("button", "", "بستن");
    closeButton.type = "button";
    actions.appendChild(closeButton);
    box.appendChild(actions);

    const close = () => {
        aboutDialogOpen = false;
        document.removeEventListener("keydown", onKey);
        overlay.remove();
    };
    const onKey = (event) => {
        if (event.key === "Escape") close();
    };

    closeButton.addEventListener("click", close);
    overlay.addEventListener("mousedown", (event) => {
        if (event.target === overlay) close();
    });
    document.addEventListener("keydown", onKey);

    overlay.appendChild(box);
    document.body.appendChild(overlay);
    closeButton.focus();
}

document.getElementById("aboutButton").addEventListener("click", (event) => {
    event.stopPropagation();
    closeAccountPanel();
    openAboutDialog();
});

document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAccountPanel();
});

/* پنجره‌ی ورود: شماره ← (رمز دومرحله‌ای) ← کد تأیید */

function openLoginDialog({ required = false } = {}) {
    if (loginDialogOpen) return;
    loginDialogOpen = true;

    const overlay = makeElement("div", "modal-overlay");
    const box = makeElement("div", "modal wide");
    overlay.appendChild(box);

    let token = null;
    let busy = false;
    let platform =
        (accounts.find(a => a.id === activeAccountId) || {}).platform || "shad";

    const cancelPending = () => {
        if (!token) return;

        fetch("/api/accounts/login/cancel", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ token })
        }).catch(() => {});

        token = null;
    };

    const close = () => {
        loginDialogOpen = false;
        document.removeEventListener("keydown", onKey);
        overlay.remove();
    };

    const dismiss = () => {
        if (required || busy) return;
        cancelPending();
        close();
    };

    const onKey = (event) => {
        if (event.key === "Escape") dismiss();
    };

    overlay.addEventListener("mousedown", (event) => {
        if (event.target === overlay) dismiss();
    });
    document.addEventListener("keydown", onKey);

    // یک مرحله را می‌سازد؛ onSubmit(مقدار) باید Promise برگرداند
    function renderStep({ title, text, label, type, placeholder, submitLabel,
                          inputMode, autocomplete, ltr, onSubmit, onBack,
                          extra }) {
        box.innerHTML = "";

        const form = makeElement("form", "login-form");
        form.noValidate = true;

        form.appendChild(makeElement("p", "", title));
        if (text) form.appendChild(makeElement("div", "modal-hint", text));
        if (extra) form.appendChild(extra());

        const field = makeElement("label", "login-field");
        field.appendChild(makeElement("span", "", label));

        const input = document.createElement("input");
        input.type = type;
        input.className = "field";
        input.placeholder = placeholder || "";
        input.autocomplete = autocomplete || "off";
        if (inputMode) input.inputMode = inputMode;
        if (ltr) input.dir = "ltr";
        field.appendChild(input);
        form.appendChild(field);

        const error = makeElement("div", "login-error");
        error.hidden = true;
        form.appendChild(error);

        const actions = makeElement("div", "modal-actions row");
        const submit = makeElement("button", "primary", submitLabel);
        submit.type = "submit";
        actions.appendChild(submit);

        if (onBack || !required) {
            const back = makeElement("button", "", onBack ? "بازگشت" : "انصراف");
            back.type = "button";
            back.addEventListener("click", () => {
                if (busy) return;
                if (onBack) onBack(); else dismiss();
            });
            actions.appendChild(back);
        }

        form.appendChild(actions);
        box.appendChild(form);

        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (busy) return;

            const value = input.value.trim();
            if (!value) {
                input.focus();
                return;
            }

            busy = true;
            submit.disabled = true;
            error.hidden = true;

            try {
                await onSubmit(value);
            } catch (failure) {
                error.textContent = failure.message;
                error.hidden = false;
                input.select();
            } finally {
                busy = false;
                submit.disabled = false;
            }
        });

        input.focus();
    }

    const platformPicker = () => {
        const wrap = makeElement("div", "platform-picker");

        platforms.forEach(item => {
            const button = makeElement(
                "button",
                "platform-option" + (item.id === platform ? " active" : ""),
                item.label
            );
            button.type = "button";
            button.addEventListener("click", () => {
                platform = item.id;
                wrap.querySelectorAll(".platform-option").forEach(other =>
                    other.classList.toggle("active", other === button)
                );
            });
            wrap.appendChild(button);
        });

        return wrap;
    };

    const phoneStep = () => renderStep({
        title: "ورود به حساب جدید",
        text: "پیام‌رسان را انتخاب کن و شماره‌ی حساب را وارد کن؛ کد تأیید " +
              "برایت فرستاده می‌شود. کد را فقط همین‌جا وارد کن و برای کسی نفرست.",
        extra: platformPicker,
        label: "شماره‌ی تلفن",
        type: "tel",
        placeholder: "+989123456789",
        inputMode: "tel",
        autocomplete: "tel",
        ltr: true,
        submitLabel: "ارسال کد",
        onSubmit: async (phone) => {
            const result = await postJSON(
                "/api/accounts/login/start", { phone, platform },
                "ارسال کد ناموفق بود."
            );
            token = result.token;
            next(result);
        }
    });

    const passwordStep = (hint) => renderStep({
        title: "رمز دومرحله‌ای",
        text: hint ? "راهنمای رمز: " + hint : "این حساب رمز دومرحله‌ای دارد.",
        label: "رمز",
        type: "password",
        autocomplete: "current-password",
        submitLabel: "ادامه",
        onBack: () => { cancelPending(); phoneStep(); },
        onSubmit: async (password) => {
            const result = await postJSON("/api/accounts/login/password", {
                token, password
            }, "تأیید رمز ناموفق بود.");

            // بله: بعد از رمز ورود کامل شده؛ در شاد/روبیکا مرحله‌ی کد می‌آید
            if (result.success) await finishLogin(result);
            else next(result);
        }
    });

    const codeStep = (via) => renderStep({
        title: "کد تأیید",
        text: "کد از طریق " + (via || "پیامک") + " ارسال شد.",
        label: "کد تأیید",
        type: "text",
        placeholder: "12345",
        inputMode: "numeric",
        autocomplete: "one-time-code",
        ltr: true,
        submitLabel: "ورود",
        onBack: () => { cancelPending(); phoneStep(); },
        onSubmit: async (code) => {
            const result = await postJSON("/api/accounts/login/code", {
                token, code
            }, "ورود ناموفق بود.");

            // بله: حساب رمز دومرحله‌ای دارد
            if (result.step === "password") {
                passwordStep(result.hint);
                return;
            }

            await finishLogin(result);
        }
    });

    async function finishLogin(result) {
        token = null;
        close();

        showToast(
            result.duplicate
                ? "این حساب از قبل اضافه شده بود؛ به آن رفتی."
                : "وارد حساب شدی.",
            true
        );
        await afterAccountChange();
    }

    function next(result) {
        if (result.step === "password") passwordStep(result.hint);
        else codeStep(result.via);
    }

    document.body.appendChild(overlay);
    phoneStep();
}

/* ---------- بارگذاری گفتگوها و مخاطبین ---------- */

async function loadChats({ silent = false } = {}) {
    const epoch = accountEpoch;

    try {
        const response = await fetch("/api/chats");

        if (epoch !== accountEpoch) return;

        if (response.status === 401) {
            handleNoAccount();
            return;
        }

        if (!response.ok) {
            throw new Error("خطا در دریافت چت‌ها");
        }

        const data = await response.json();

        if (epoch !== accountEpoch) return;

        chats = data.chats || [];
        chatsStatus = "ready";

    } catch (error) {
        console.error(error);

        if (epoch !== accountEpoch) return;

        // در رفرش خودکار، لیست موجود را خراب نکن
        if (silent && chats.length) return;

        chatsStatus = "error";
    }

    if (activeTab === "chats") {
        renderList();
        updateCount();
    }
}

async function loadContacts({ silent = false } = {}) {
    if (contactsStatus === "loading") return;

    const epoch = accountEpoch;

    if (!contacts.length) {
        contactsStatus = "loading";
        if (activeTab === "contacts") {
            renderList();
            updateCount();
        }
    }

    try {
        const response = await fetch("/api/contacts");

        if (epoch !== accountEpoch) return;

        if (response.status === 401) {
            contactsStatus = "idle";
            handleNoAccount();
            return;
        }

        if (!response.ok) {
            throw new Error("خطا در دریافت مخاطبین");
        }

        const data = await response.json();

        if (epoch !== accountEpoch) return;

        contacts = (data.contacts || []).sort((a, b) =>
            getContactName(a).localeCompare(getContactName(b), "fa")
        );
        contactsStatus = "ready";

    } catch (error) {
        console.error(error);
        if (epoch !== accountEpoch) return;
        contactsStatus = contacts.length ? "ready" : "error";
    }

    if (activeTab === "contacts") {
        renderList();
        updateCount();
    }
}

tabButtons.forEach(button => {
    button.addEventListener("click", () => setTab(button.dataset.tab));
});

exportButton.addEventListener("click", () => {
    const url = "/api/contacts/export?phone=" + (exportWithPhone.checked ? 1 : 0);
    downloadAttachment(url, "shad_contacts.xlsx", exportButton);
});

searchInput.addEventListener("input", renderList);

document.querySelectorAll("[data-filter]").forEach(button => {
    button.addEventListener("click", () => {
        chatFilter = button.dataset.filter;
        document.querySelectorAll("[data-filter]").forEach(other => {
            other.classList.toggle("active", other === button);
        });
        renderList();
    });
});

renderList();
loadAccounts();
loadChats();

setInterval(() => {
    if (!document.hidden) loadChats({ silent: true });
}, CHAT_LIST_POLL_MS);
