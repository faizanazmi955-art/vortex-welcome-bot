"""
╔══════════════════════════════════════════════════════════╗
║   ULTIMATE TELEGRAM WELCOME & MANAGEMENT BOT (aiogram 3)   ║
║   + 15 KHATARNAK CARDS + TAGALL + AUTO-RESTART + STICKER  ║
╚══════════════════════════════════════════════════════════╝
"""

import asyncio
import io
import json
import logging
import os
import re
import sqlite3
import unicodedata
from datetime import timedelta
from html import escape
from types import SimpleNamespace

from aiohttp import web
from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart, Filter
from aiogram.types import (
    BufferedInputFile,
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    CallbackQuery,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

try:  # optional: .env file support
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ═════════════════════════ CONFIG ═════════════════════════
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
# OWNER_ID me comma se multiple IDs bhi de sakte ho: OWNER_ID=111,222,333
OWNER_IDS = {int(x) for x in re.split(r"[,\s]+", os.getenv("OWNER_ID", "")) if x.strip().lstrip("-").isdigit()}
OWNER_ID  = min(OWNER_IDS) if OWNER_IDS else 0  # primary owner (kabhi remove nahi hoga)

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN missing. .env file me BOT_TOKEN set karo (.env.example dekho).")

GROUP_URL   = "https://t.me/+OZ-t8bMZXQQxODBl"
CHANNEL_URL = "https://t.me/+LdqCDQcklOAyZTI1"
BOT_URL     = "https://t.me/VORTEX_OTP_STOREBOT"
OWNER_URL   = "https://t.me/vishu_1_2"

TAGLINE = "FREE OTP"
# ═══════════════════════════════════════════════════════════

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("vortex-bot")
router = Router()

# GROUP FILTER DEFINITION
GROUP = F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP})

# ═════════════════════════ DATABASE ═════════════════════════
db = sqlite3.connect(os.getenv("DB_PATH", "welcome_vortex.db"), check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS chats (chat_id INTEGER PRIMARY KEY, data TEXT)")
db.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY)")
db.execute("CREATE TABLE IF NOT EXISTS bot_admins (user_id INTEGER PRIMARY KEY)")
try:
    db.execute("ALTER TABLE bot_admins ADD COLUMN name TEXT DEFAULT ''")
except sqlite3.OperationalError:
    pass
db.execute("CREATE TABLE IF NOT EXISTS seen (username TEXT PRIMARY KEY, user_id INTEGER)")
db.execute("CREATE TABLE IF NOT EXISTS warns (chat_id INTEGER, user_id INTEGER, count INTEGER, PRIMARY KEY(chat_id, user_id))")
db.execute("CREATE TABLE IF NOT EXISTS filters (chat_id INTEGER, keyword TEXT, ftype TEXT, file_id TEXT, text TEXT, PRIMARY KEY(chat_id, keyword))")
db.execute("""
    CREATE TABLE IF NOT EXISTS force_join (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id  INTEGER NOT NULL,
        fj_id    INTEGER NOT NULL,
        fj_type  TEXT    NOT NULL,
        fj_link  TEXT    NOT NULL,
        fj_name  TEXT    NOT NULL DEFAULT '',
        UNIQUE(chat_id, fj_id)
    )
""")
db.execute("""
    CREATE TABLE IF NOT EXISTS fj_pending (
        user_id  INTEGER NOT NULL,
        chat_id  INTEGER NOT NULL,
        msg_id   INTEGER NOT NULL,
        PRIMARY KEY(user_id, chat_id)
    )
""")
db.commit()

DEFAULTS = {
    "welcome": True,
    "image": True,
    "goodbye": False,
    "clean_service": True,
    "clean_old": True,
    "delete_after": 0,
    "warn_limit": 3,
    "warn_action": "ban",
    "title": "",
    "greeting": "Welcome to the Family",
    "tagline": TAGLINE,
    "custom_text": "",
    "theme": 0,
    "font": 1,
    "code_style": False,
    "premium_emoji": True,
    "card": 0,
    "fj_btn_color": "danger",
    "b1_text": "👥 Group",   "b1_url": GROUP_URL,   "b1_color": "primary",
    "b2_text": "📢 Channel", "b2_url": CHANNEL_URL, "b2_color": "success",
    "b3_text": "🤖 Bot",     "b3_url": BOT_URL,     "b3_color": "danger",
    "b4_text": "👑 Owner",   "b4_url": OWNER_URL,   "b4_color": "primary",
}

LAST_WELCOME: dict[int, int] = {}
PENDING: dict[int, dict]     = {}


def strip_premium(text: str) -> str:
    return re.sub(r"<tg-emoji emoji-id='[0-9]+'>(.*?)</tg-emoji>", r"\1", str(text))


def get_s(chat_id: int) -> dict:
    row = db.execute("SELECT data FROM chats WHERE chat_id=?", (chat_id,)).fetchone()
    s = dict(DEFAULTS)
    if row:
        s.update(json.loads(row[0]))
    for n in (1, 2, 3, 4):
        k = f"b{n}_text"
        if "<tg-emoji" in str(s.get(k, "")):
            s[k] = strip_premium(s[k])
    return s


def save_s(chat_id: int, s: dict):
    db.execute(
        "INSERT INTO chats(chat_id,data) VALUES(?,?) "
        "ON CONFLICT(chat_id) DO UPDATE SET data=excluded.data",
        (chat_id, json.dumps(s)),
    )
    db.commit()


def add_user(uid: int):
    db.execute("INSERT OR IGNORE INTO users(user_id) VALUES(?)", (uid,))
    db.commit()


def is_owner(uid: int) -> bool:
    if uid in OWNER_IDS:
        return True
    return bool(db.execute("SELECT 1 FROM bot_admins WHERE user_id=?", (uid,)).fetchone())


def is_bot_admin(uid: int) -> bool:
    return is_owner(uid)


def add_owner(uid: int, name: str = ""):
    db.execute(
        "INSERT INTO bot_admins(user_id,name) VALUES(?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET name=excluded.name",
        (uid, name or ""),
    )
    db.commit()


def remove_owner(uid: int) -> bool:
    if uid in OWNER_IDS:
        return False
    db.execute("DELETE FROM bot_admins WHERE user_id=?", (uid,))
    db.commit()
    return True


class OwnerFilter(Filter):
    async def __call__(self, event) -> bool:
        u = getattr(event, "from_user", None)
        return bool(u and is_owner(u.id))


OWNER = OwnerFilter()


# ═════════════════════════ PREMIUM EMOJIS ═════════════════════════
PREMIUM_MAP = {
    "✅":  "5870509845911702494", "✍️": "5470060791883374114",
    "✏️": "5334673106202010226", "✖️": "5460956582202332943",
    "✨":  "5388747637811856685", "❄️": "5449449325434266744",
    "❌":  "5161208387957950108", "🔥":  "6307636391639519250",
    "➕":  "5226945370684140473", "⬅️": "5375149865842001926",
    "⬇️": "5406745015365943482", "🆔":  "6325655265504923619",
    "🎨":  "5197213863304503976", "🎭":  "5836956814071041476",
    "🎯":  "5350460637182993292", "👁":  "5837145801221999845",
    "👇":  "5371101850575589959", "👑":  "5470177992950946662",
    "👢":  "5472055112702629499", "💀":  "5947488849700588212",
    "📂":  "6269426709011895930", "📋":  "5431721976769027887",
    "📌":  "5028746137645876535", "📢":  "5802921654971536563",
    "🔑":  "5388632425314140043", "🔒":  "5330115548900501467",
    "🔤":  "6181496797043629857", "🖼":  "5375074927252621134",
    "😅":  "5445267414562389170", "😎":  "5373015670822804395",
    "🚫":  "5371073319107827779", "🛡":  "5251203410396458957",
    "🧩":  "5372981976804366741", "🧹":  "5204072642608381541",
}
_PE = {e: f"<tg-emoji emoji-id='{eid}'>{e}</tg-emoji>" for e, eid in PREMIUM_MAP.items()}


def apply_premium(text: str, s: dict) -> str:
    if not s.get("premium_emoji", True):
        return strip_premium(text)
    clean = strip_premium(text)
    for emoji_char, tag in _PE.items():
        clean = clean.replace(emoji_char, tag)
    return clean


# ═════════════════════════ FONT STYLES ═════════════════════════
_SC = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ")


def _mk(up, lo, dg=None, exc=None):
    m = {}
    for i in range(26):
        m[ord("A") + i] = chr(up + i)
        m[ord("a") + i] = chr(lo + i)
    if dg:
        for i in range(10):
            m[ord("0") + i] = chr(dg + i)
    for k, v in (exc or {}).items():
        m[ord(k)] = v
    return m


FONT_STYLES = [
    ("Normal",     None),
    ("Small Caps", "sc"),
    ("Bold",       _mk(0x1D5D4, 0x1D5EE, 0x1D7EC)),
    ("Italic",     _mk(0x1D608, 0x1D622)),
    ("Bold Italic",_mk(0x1D63C, 0x1D656)),
    ("Mono (Code)",_mk(0x1D670, 0x1D68A, 0x1D7F6)),
]


def fx(text: str, idx: int, label: bool = False) -> str:
    kind = FONT_STYLES[idx][1]
    if kind is None:
        return text
    if kind == "sc":
        if label and text:
            return " ".join(w[0] + w[1:].lower().translate(_SC) for w in text.split())
        return text.lower().translate(_SC)
    return text.translate(kind)


def clean_card_text(text: str, fallback: str = "WELCOME") -> str:
    if not text:
        return fallback
    norm = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in norm if 32 <= ord(ch) <= 126).strip()
    return ascii_only if ascii_only else fallback


GREETINGS = [
    "Welcome to the Family",
    "Welcome to",
    "Aapka Dil Se Swagat Hai",
    "Swagat Hai Aapka",
    "Hey Legend, Welcome to",
    "Welcome Aboard",
]

THEME_NAMES = ["Neon", "Royal", "Minimal", "Fire"]
THEMES = [
    "──── <b>{title}</b> ────\n{greeting}\n<b>{tagline}</b>\n▰▰▰▰▰▰▰▰▰▰▰▰▰\n➤ {L_name}  <b>{mention}</b>\n➤ {L_id}  <code>{id}</code>\n➤ {L_user}  {username}\n➤ {L_total}  <b>{count}</b>\n▰▰▰▰▰▰▰▰▰▰▰▰▰\n──────────",
    "👑 ━━━━━━━━━━━━━ 👑\n      <b>{greeting}</b>\n      <b>✦ {title} ✦</b>\n👑 ━━━━━━━━━━━━━ 👑\n\n🌟 {L_name} : {mention}\n🆔 {L_id} : <code>{id}</code>\n🔖 {L_user} : {username}\n👥 {L_total} : <b>{count}</b>\n\n💎 <i>{tagline}</i>",
    "✨ <b>{greeting}</b>\n<b>{title}</b>\n\n┌ {L_name}  {mention}\n├ {L_id}  <code>{id}</code>\n├ {L_user}  {username}\n└ {L_total}  {count}\n\n<i>{tagline}</i>",
    "🔥🔥 <b>{greeting}</b> 🔥🔥\n⚡ <b>{title}</b> ⚡\n━━━━━━━━━━━━━━━\n💀 {L_name} ➜ {mention}\n🆔 {L_id} ➜ <code>{id}</code>\n🎯 {L_user} ➜ {username}\n🚀 {L_total} ➜ <b>{count}</b>\n━━━━━━━━━━━━━━━\n😎 <b>{tagline}</b> • Enjoy &amp; Stay Active!",
]

SAMPLE = SimpleNamespace(id=7934841047, username="Lolrobin", full_name="Robinn")


def render(s: dict, title: str, user, count: int) -> str:
    uname = f"@{user.username}" if user.username else "No Username"
    f = s["font"]
    vals = {
        "title":    escape(title),
        "name":     escape(user.full_name),
        "mention":  f'<a href="tg://user?id={user.id}">{escape(user.full_name)}</a>',
        "id":       str(user.id),
        "username": escape(uname),
        "count":    str(count),
        "greeting": escape(fx(s["greeting"], f)),
        "tagline":  escape(s["tagline"]),
        "L_name":   fx("Name",          f, True),
        "L_id":     fx("ID",            f, True),
        "L_user":   fx("Username",      f, True),
        "L_total":  fx("Total Members", f, True),
    }
    text = s["custom_text"] or THEMES[s["theme"] % len(THEMES)]
    if s["code_style"] and not s["custom_text"]:
        text = re.sub(r"</?[bi]>|</?code>", "", text)
        text = re.sub(r"\{(title|greeting|tagline|count|username|id|L_\w+)\}", r"<code>{\1}</code>", text)
    return re.sub(r"\{(\w+)\}", lambda m: vals.get(m.group(1), m.group(0)), text)


# ═════════════════════════ BUTTONS ═════════════════════════
COLOR_ORDER = ["primary", "success", "danger", "default"]
COLOR_LABEL = {"primary": "🔵 Blue", "success": "🟢 Green", "danger": "🔴 Red", "default": "⚪ Default"}


def btn(text, url=None, cb=None, style=None) -> InlineKeyboardButton:
    clean_text = strip_premium(text)
    kw = {"text": clean_text}
    if url:
        kw["url"] = url
    if cb:
        kw["callback_data"] = cb
    if style and style != "default":
        try:
            return InlineKeyboardButton(**kw, style=style)
        except Exception:
            pass
    return InlineKeyboardButton(**kw)


def welcome_kb(s: dict):
    items = []
    for n in (1, 2, 3, 4):
        if s[f"b{n}_url"] and s[f"b{n}_text"]:
            items.append(btn(s[f"b{n}_text"], url=s[f"b{n}_url"], style=s[f"b{n}_color"]))
    rows = [items[i:i + 2] for i in range(0, len(items), 2)]
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


# ═════════════════════════ 15 KHATARNAK CARD PALETTES ═════════════════════════
FONT_PATHS = [
    "arial.ttf", "Arial.ttf", "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]
BOLD_PATHS = [
    "arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]
WHITE = (255, 255, 255)

PALETTES = [
    ("Neon Cyber",    (255, 40, 90),   (0, 225, 255),   (160, 80, 255)),
    ("Royal Gold",    (255, 170, 0),   (255, 70, 40),   (255, 225, 120)),
    ("Toxic Hazard",  (60, 255, 120),  (0, 200, 255),   (170, 255, 0)),
    ("Ice Storm",     (80, 160, 255),  (160, 240, 255), (130, 100, 255)),
    ("Blood Red",     (255, 20, 20),   (255, 100, 0),   (180, 0, 50)),
    ("Matrix Green",  (0, 255, 65),    (50, 205, 50),   (0, 128, 0)),
    ("Sunset Flame",  (255, 69, 0),    (255, 140, 0),   (255, 215, 0)),
    ("Deep Ocean",    (0, 119, 182),   (0, 180, 216),   (144, 224, 239)),
    ("Vortex Purple", (157, 78, 221),  (199, 125, 255), (114, 9, 183)),
    ("Carbon Dark",   (100, 100, 110), (200, 200, 210), (255, 255, 255)),
    ("Cyberpunk Pink",(255, 0, 127),   (255, 105, 180), (0, 255, 255)),
    ("Electric Cyan", (0, 255, 255),   (30, 144, 255),  (138, 43, 226)),
    ("Emerald Matrix",(46, 139, 87),   (0, 255, 127),   (144, 238, 144)),
    ("Solar Flare",   (255, 140, 0),   (255, 69, 0),    (255, 215, 0)),
    ("Mystic Violet", (138, 43, 226),  (186, 85, 211),  (221, 160, 221)),
]


def font(size: int, bold: bool = False):
    for p in (BOLD_PATHS if bold else FONT_PATHS):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default(size=size)


def fit_text(d, text, size, max_w, bold=False):
    min_size = max(22, int(size * 0.5))
    while size > min_size:
        f = font(size, bold)
        if d.textlength(text, font=f) <= max_w:
            return text, f
        size -= 4
    f = font(min_size, bold)
    while d.textlength(text, font=f) > max_w and len(text) > 3:
        text = text[:-1].rstrip()
        if d.textlength(text + "...", font=f) <= max_w:
            return text + "...", f
    return text, f


def add_glow(base, draw_fn, blur=20, strength=1, sharp=True):
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer))
    glow = layer.filter(ImageFilter.GaussianBlur(blur))
    for _ in range(strength):
        base.alpha_composite(glow)
    if sharp:
        base.alpha_composite(layer)


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def ring_color(a, pal):
    c1, c2, c3 = pal
    t = (a % 360) / 120
    if t < 1:
        return lerp(c1, c3, t)
    if t < 2:
        return lerp(c3, c2, t - 1)
    return lerp(c2, c1, t - 2)


def make_card(title, name, uid, username, avatar, count=None, tagline="FREE OTP",
              greeting="Welcome to", pal=PALETTES[0][1:]) -> bytes:
    import random, math

    safe_title    = clean_card_text(title, "GROUP").upper()
    safe_greeting = clean_card_text(greeting, "WELCOME TO").upper()
    safe_name     = clean_card_text(name, "Member")
    safe_tagline  = clean_card_text(tagline, "WELCOME").upper()
    safe_username = clean_card_text(username, "No Username")

    c1, c2, c3 = pal
    W, H = 1280, 720
    img = Image.new("RGBA", (W, H), (5, 5, 15, 255))
    d   = ImageDraw.Draw(img)

    for y in range(H):
        t = y / H
        r  = int(lerp((5, 0, 0),   c1, t * 0.18)[0])
        g_ = int(lerp((5, 0, 20),  c3, t * 0.10)[1])
        b  = int(10 + 35 * t)
        d.line([(0, y), (W, y)], fill=(r, g_, b, 255))

    cx, cy, size = 970, 290, 348
    add_glow(img, lambda g: g.ellipse((cx-400, cy-380, cx+400, cy+380), fill=c1+(100,)), blur=130, sharp=False)
    add_glow(img, lambda g: g.ellipse((-200, 350, 520, 950),            fill=c2+(80,)),  blur=140, sharp=False)
    add_glow(img, lambda g: g.ellipse((420, -300, 1000, 160),           fill=c3+(80,)),  blur=120, sharp=False)
    add_glow(img, lambda g: g.ellipse((200, 180, 760, 560),             fill=c1+(40,)),  blur=90,  sharp=False)

    over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od   = ImageDraw.Draw(over)
    for x in range(0, W, 50):
        od.line([(x, 0), (x, H)], fill=(255, 255, 255, 7))
    for y in range(0, H, 50):
        od.line([(0, y), (W, y)], fill=(255, 255, 255, 7))

    slash_data = [(720, 55, 50), (800, 16, 80), (845, 80, 28), (1020, 28, 48)]
    for i, (x0, w, a) in enumerate(slash_data):
        col = c1 if i % 2 == 0 else c2
        od.polygon([(x0+180, 0), (x0+180+w, 0), (x0-220+w, H), (x0-220, H)], fill=col+(a,))
    img.alpha_composite(over)

    rnd = random.Random(42)
    for _ in range(90):
        x, y = rnd.randint(30, W-30), rnd.randint(30, H-30)
        r    = rnd.choice([1, 1, 1, 2, 2, 3])
        alpha = rnd.randint(80, 230)
        col  = rnd.choice([c1, c2, c3, WHITE])
        d.ellipse((x-r, y-r, x+r, y+r), fill=col+(alpha,))

    mg, cut = 30, 52
    pts = [(mg+cut, mg), (W-mg, mg), (W-mg, H-mg-cut), (W-mg-cut, H-mg), (mg, H-mg), (mg, mg+cut)]
    add_glow(img, lambda g: g.line(pts+[pts[0]], fill=c1+(255,), width=8), blur=14, strength=3)
    d.line(pts+[pts[0]], fill=lerp(c1, WHITE, 0.5), width=3)
    mg2, cut2 = mg+16, cut
    pts2 = [(mg2+cut2, mg2), (W-mg2, mg2), (W-mg2, H-mg2-cut2), (W-mg2-cut2, H-mg2), (mg2, H-mg2), (mg2, mg2+cut2)]
    d.line(pts2+[pts2[0]], fill=c2+(120,), width=1)
    for px, py in [(mg, mg+cut), (mg+cut, mg), (W-mg, mg), (mg, H-mg)]:
        d.rectangle((px-4, py-4, px+4, py+4), fill=c3)

    tx, text_w = 85, 630

    def text_glow(xy, txt, fnt, fill, glow_col, blur=14, strength=2):
        add_glow(img, lambda g: g.text(xy, txt, font=fnt, fill=glow_col+(255,)), blur=blur, strength=strength)
        d.text(xy, txt, font=fnt, fill=fill)

    badge_x1, badge_y1, badge_x2, badge_y2 = tx, 72, tx+350, 116
    for bx in range(badge_x1, badge_x2):
        t2 = (bx - badge_x1) / (badge_x2 - badge_x1)
        d.line([(bx, badge_y1), (bx, badge_y2)], fill=lerp(c1, c2, t2)+(255,))
    d.rounded_rectangle((badge_x1, badge_y1, badge_x2, badge_y2), radius=8, outline=WHITE, width=1)
    lum = 0.3*c1[0] + 0.59*c1[1] + 0.11*c1[2]
    badge_txt_col = (8, 8, 20) if lum > 140 else WHITE
    d.text((tx+175, 94), "*  NEW MEMBER ALERT  *", font=font(22, True), fill=badge_txt_col, anchor="mm")

    g_txt, gf = fit_text(d, safe_greeting, 50, text_w, True)
    text_glow((tx, 130), g_txt, gf, WHITE, c3, blur=16)

    t_txt, tf = fit_text(d, safe_title, 102, text_w, True)
    text_glow((tx, 192), t_txt, tf, c2, c2, blur=22, strength=3)

    for i in range(360):
        t3 = i / 360
        d.rectangle((tx+i, 335, tx+i+2, 339), fill=lerp(c1, c2, t3)+(200,))

    n_txt, nf = fit_text(d, safe_name, 60, text_w, True)
    text_glow((tx, 352), n_txt, nf, WHITE, c1, blur=16)

    def pill(y, icon, label, value, color):
        bx1, by1, bx2, by2 = tx, y, tx+text_w-20, y+60
        for px in range(bx1, bx2):
            tp = (px-bx1) / (bx2-bx1)
            pill_col = lerp((14, 14, 35), lerp(color, (14, 14, 35), 0.6), tp)
            d.line([(px, by1+1), (px, by2-1)], fill=pill_col+(220,))
        d.rounded_rectangle((bx1, by1, bx2, by2), radius=30, outline=color, width=2)
        d.ellipse((bx1+6, by1+6, bx1+48, by2-6), fill=color+(200,))
        d.text((bx1+27, by1+30), icon, font=font(20, True), fill=(10, 10, 20), anchor="mm")
        d.text((bx1+70, by1+30), label, font=font(22, True), fill=color, anchor="lm")
        v, vf = fit_text(d, value, 30, text_w-260, True)
        d.text((bx1+190, by1+30), v, font=vf, fill=WHITE, anchor="lm")

    pill(438, "#", "ID",      str(uid),      c2)
    pill(512, "@", "USER",    safe_username, c1)
    if count:
        pill(586, "+", "MEMBERS", f"#{count}", c3)

    for fx_ in range(W):
        t4 = fx_ / W
        footer_col = lerp(c1, c2, t4)
        d.line([(fx_, H-72), (fx_, H-72)], fill=footer_col+(180,))
    d.rounded_rectangle((tx, H-68, W-tx, H-36), radius=10, fill=(10, 10, 28, 210), outline=c3, width=1)
    tag, tf2 = fit_text(d, f"*  {safe_tagline}  -  ENJOY YOUR STAY  *", 26, W-tx*2-20, True)
    d.text((W//2, H-52), tag, font=tf2, fill=lerp(c3, WHITE, 0.4), anchor="mm")

    r_out = size // 2 + 24
    bbox  = (cx-r_out, cy-r_out, cx+r_out, cy+r_out)

    def ring_outer(gd):
        for a in range(0, 360, 2):
            gd.arc(bbox, a, a+4, fill=ring_color(a, pal)+(255,), width=16)
    add_glow(img, ring_outer, blur=18, strength=2)

    r_in  = size // 2 + 8
    bbox2 = (cx-r_in, cy-r_in, cx+r_in, cy+r_in)
    d.arc(bbox2, 0, 360, fill=lerp(c3, WHITE, 0.3)+(160,), width=2)

    if avatar:
        av = ImageOps.fit(Image.open(io.BytesIO(avatar)).convert("RGB"), (size, size))
    else:
        av = Image.new("RGB", (size, size))
        ad = ImageDraw.Draw(av)
        for yy in range(size):
            ad.line([(0, yy), (size, yy)], fill=lerp((50, 10, 80), (10, 50, 100), yy/size))
        init = (safe_name or "M")[0].upper()
        ad.text((size/2, size/2), init, font=font(190, True), fill=(255,255,255,60), anchor="mm")
        ad.text((size/2, size/2), init, font=font(180, True), fill=WHITE, anchor="mm")

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    img.paste(av, (cx-size//2, cy-size//2), mask)

    for angle_deg in range(0, 360, 30):
        angle  = math.radians(angle_deg)
        dx     = int((r_out+10) * math.cos(angle))
        dy     = int((r_out+10) * math.sin(angle))
        dot_col = ring_color(angle_deg, pal)
        d.ellipse((cx+dx-3, cy+dy-3, cx+dx+3, cy+dy+3), fill=dot_col+(200,))

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG")
    return out.getvalue()


async def get_avatar(bot: Bot, uid: int):
    try:
        photos = await bot.get_user_profile_photos(uid, limit=1)
        if photos.total_count:
            f   = await bot.get_file(photos.photos[0][-1].file_id)
            buf = io.BytesIO()
            await bot.download_file(f.file_path, buf)
            return buf.getvalue()
    except Exception as e:
        log.warning("avatar fail: %s", e)
    return None


# ═════════════════════════ HELPERS ═════════════════════════
async def is_admin(bot: Bot, chat_id: int, uid: int) -> bool:
    if is_bot_admin(uid):
        return True
    try:
        m = await bot.get_chat_member(chat_id, uid)
        return m.status in ("creator", "administrator")
    except Exception:
        return False


async def delete_later(bot: Bot, chat_id: int, msg_id: int, sec: int):
    await asyncio.sleep(sec)
    try:
        await bot.delete_message(chat_id, msg_id)
    except Exception:
        pass


async def group_title(bot: Bot, chat_id: int, s: dict) -> str:
    if s["title"]:
        return s["title"]
    try:
        return (await bot.get_chat(chat_id)).title or "Group"
    except Exception:
        return "Group"


async def send_welcome(bot: Bot, dest: int, group_id: int, user, s: dict, title: str):
    count = await bot.get_chat_member_count(group_id)
    text  = apply_premium(render(s, title, user, count), s)
    kb    = welcome_kb(s)
    uname = f"@{user.username}" if user.username else "No Username"
    msg   = None

    if s["image"]:
        try:
            av  = await get_avatar(bot, user.id)
            pal = PALETTES[s["card"] % len(PALETTES)][1:]
            card = await asyncio.to_thread(
                make_card, title, user.full_name, user.id, uname, av, count,
                s["tagline"], s["greeting"], pal,
            )
            msg = await bot.send_photo(dest, BufferedInputFile(card, "welcome.png"),
                                       caption=text, reply_markup=kb)
        except Exception as e:
            log.warning("photo welcome failed: %s", e)

    if msg is None:
        try:
            msg = await bot.send_message(dest, text, reply_markup=kb)
        except Exception as e:
            log.warning("text welcome failed: %s", e)
            msg = await bot.send_message(dest, strip_premium(text), parse_mode=None)
    return msg


# ═════════════════════════ FORCE JOIN HELPERS ═════════════════════════
def get_fj_channels(chat_id: int) -> list[dict]:
    rows = db.execute(
        "SELECT fj_id, fj_type, fj_link, fj_name FROM force_join WHERE chat_id=?",
        (chat_id,)
    ).fetchall()
    return [{"id": r[0], "type": r[1], "link": r[2], "name": r[3]} for r in rows]


async def check_not_joined(bot: Bot, user_id: int, channels: list[dict]) -> list[dict]:
    not_joined = []
    for ch in channels:
        try:
            member = await bot.get_chat_member(ch["id"], user_id)
            if member.status in ("left", "kicked", "banned"):
                not_joined.append(ch)
        except Exception:
            not_joined.append(ch)
    return not_joined


def fj_keyboard(not_joined: list[dict], chat_id: int) -> InlineKeyboardMarkup:
    s         = get_s(chat_id)
    btn_color = s.get("fj_btn_color", "danger")
    rows      = []
    for ch in not_joined:
        icon  = "📢" if ch["type"] == "channel" else "👥"
        label = ch["name"] or ch["type"].title()
        rows.append([InlineKeyboardButton(text=f"{icon} {label}", url=ch["link"])])
    rows.append([btn("Maine Join Kar Liya ✅", cb=f"fj_check:{chat_id}", style=btn_color)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def restrict_user(bot: Bot, chat_id: int, user_id: int):
    await bot.restrict_chat_member(
        chat_id, user_id,
        permissions=ChatPermissions(
            can_send_messages=False,
            can_send_other_messages=False,
            can_add_web_page_previews=False,
        )
    )


async def unrestrict_user(bot: Bot, chat_id: int, user_id: int):
    await bot.restrict_chat_member(
        chat_id, user_id,
        permissions=ChatPermissions(
            can_send_messages=True,
            can_send_polls=True,
            can_send_other_messages=True,
            can_add_web_page_previews=True,
            can_change_info=False,
            can_invite_users=True,
            can_pin_messages=False,
        )
    )


async def _do_welcome(bot: Bot, chat_id: int, user, s: dict):
    if not s["welcome"]:
        return
    title = await group_title(bot, chat_id, s)
    if s["clean_old"] and chat_id in LAST_WELCOME:
        try:
            await bot.delete_message(chat_id, LAST_WELCOME[chat_id])
        except Exception:
            pass
    msg = await send_welcome(bot, chat_id, chat_id, user, s, title)
    LAST_WELCOME[chat_id] = msg.message_id
    if s["delete_after"]:
        asyncio.create_task(delete_later(bot, chat_id, msg.message_id, s["delete_after"]))


# ═════════════════════════ JOIN / LEAVE ═════════════════════════
@router.message(F.new_chat_members)
async def on_join(m: Message, bot: Bot):
    s = get_s(m.chat.id)
    save_s(m.chat.id, s)

    if s["clean_service"]:
        try:
            await m.delete()
        except Exception:
            pass

    channels = get_fj_channels(m.chat.id)

    for u in m.new_chat_members:
        if u.is_bot:
            continue

        if channels:
            not_joined = await check_not_joined(bot, u.id, channels)
            if not_joined:
                try:
                    await restrict_user(bot, m.chat.id, u.id)
                except Exception as e:
                    log.warning("restrict failed: %s", e)

                fj_text = (
                    f"👋 <b>{escape(u.full_name)}</b>, group me message karne se pehle\n"
                    f"neeche diye channels/groups join karo:\n\n"
                    + "\n".join(f"• <b>{escape(ch['name'] or ch['type'])}</b>" for ch in not_joined)
                    + "\n\nJoin karne ke baad <b>Maine Join Kar Liya ✅</b> dabao."
                )
                try:
                    fj_msg = await bot.send_message(
                        m.chat.id, fj_text,
                        reply_markup=fj_keyboard(not_joined, m.chat.id)
                    )
                    db.execute(
                        "INSERT OR REPLACE INTO fj_pending(user_id,chat_id,msg_id) VALUES(?,?,?)",
                        (u.id, m.chat.id, fj_msg.message_id)
                    )
                    db.commit()
                except Exception as e:
                    log.warning("fj msg failed: %s", e)
                continue

        await _do_welcome(bot, m.chat.id, u, s)


@router.message(F.left_chat_member)
async def on_leave(m: Message, bot: Bot):
    s = get_s(m.chat.id)
    if s["clean_service"]:
        try:
            await m.delete()
        except Exception:
            pass
    u = m.left_chat_member
    if s["goodbye"] and not u.is_bot:
        msg = await bot.send_message(m.chat.id, f"👋 <b>{escape(u.full_name)}</b> ne group chhod diya. Bye!")
        if s["delete_after"]:
            asyncio.create_task(delete_later(bot, m.chat.id, msg.message_id, s["delete_after"]))


# ═════════════════════════ FORCE JOIN CALLBACK ═════════════════════════
@router.callback_query(F.data.startswith("fj_check:"))
async def fj_verify(c: CallbackQuery, bot: Bot):
    _, chat_id_str = c.data.split(":", 1)
    chat_id = int(chat_id_str)
    user    = c.from_user

    pending = db.execute(
        "SELECT msg_id FROM fj_pending WHERE user_id=? AND chat_id=?",
        (user.id, chat_id)
    ).fetchone()

    if not pending:
        return await c.answer("Yeh button tumhare liye nahi hai.", show_alert=True)

    channels   = get_fj_channels(chat_id)
    not_joined = await check_not_joined(bot, user.id, channels)

    if not_joined:
        names = ", ".join(escape(ch["name"] or ch["type"]) for ch in not_joined)
        return await c.answer(f"Abhi bhi yeh join nahi kiye:\n{names}", show_alert=True)

    try:
        await unrestrict_user(bot, chat_id, user.id)
    except Exception as e:
        log.warning("unrestrict failed: %s", e)

    db.execute("DELETE FROM fj_pending WHERE user_id=? AND chat_id=?", (user.id, chat_id))
    db.commit()

    try:
        await bot.delete_message(chat_id, pending[0])
    except Exception:
        pass

    await c.answer("✅ Verified! Welcome!", show_alert=False)

    s = get_s(chat_id)
    await _do_welcome(bot, chat_id, user, s)


# ═════════════════════════ FORCE JOIN COMMANDS ═════════════════════════
@router.message(Command("addfj"), GROUP)
async def addfj_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await is_admin(bot, m.chat.id, m.from_user.id):
        return await m.reply("❌ Sirf admins.")
    args = (command.args or "").strip()
    if not args:
        return await m.reply(
            "<b>Usage:</b>\n"
            "<code>/addfj @channel_username</code>\n"
            "<code>/addfj https://t.me/channel</code>\n\n"
            "⚠️ Bot ko us channel/group ka admin hona chahiye."
        )
    if args.startswith("@"):
        link     = f"https://t.me/{args[1:]}"
        username = args[1:]
    elif args.startswith(("https://t.me/", "http://t.me/")):
        link     = args
        username = args.split("t.me/")[-1].split("/")[0].split("?")[0]
    else:
        return await m.reply("❌ @username ya https://t.me/... do.")
    try:
        chat    = await bot.get_chat(f"@{username}")
        fj_id   = chat.id
        fj_type = "channel" if chat.type == "channel" else "group"
        fj_name = chat.title or username
    except Exception as e:
        return await m.reply(f"❌ Chat nahi mila: {e}\n\nBot ko us chat ka member hona chahiye.")
    try:
        db.execute(
            "INSERT OR REPLACE INTO force_join(chat_id,fj_id,fj_type,fj_link,fj_name) VALUES(?,?,?,?,?)",
            (m.chat.id, fj_id, fj_type, link, fj_name)
        )
        db.commit()
    except Exception as e:
        return await m.reply(f"❌ DB error: {e}")
    total = db.execute("SELECT COUNT(*) FROM force_join WHERE chat_id=?", (m.chat.id,)).fetchone()[0]
    await m.reply(
        f"✅ Force join add ho gaya!\n"
        f"{'📢' if fj_type == 'channel' else '👥'} <b>{escape(fj_name)}</b>\n\n"
        f"Total force-join: <b>{total}</b>\n"
        f"/listfj se puri list dekho."
    )


@router.message(Command("removefj"), GROUP)
async def removefj_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await is_admin(bot, m.chat.id, m.from_user.id):
        return await m.reply("❌ Sirf admins.")
    args = (command.args or "").strip()
    if not args:
        return await m.reply(
            "<b>Usage:</b>\n"
            "<code>/removefj 1</code> — number /listfj se dekho\n"
            "<code>/removefj @username</code>"
        )
    channels = get_fj_channels(m.chat.id)
    if not channels:
        return await m.reply("Is group me koi force-join set nahi hai.")
    target = None
    if args.isdigit():
        idx = int(args) - 1
        if 0 <= idx < len(channels):
            target = channels[idx]
    else:
        uname = args.lstrip("@").lower()
        for ch in channels:
            if uname in ch["link"].lower() or uname in ch["name"].lower():
                target = ch
                break
    if not target:
        return await m.reply("❌ Nahi mila. /listfj se list dekho.")
    db.execute("DELETE FROM force_join WHERE chat_id=? AND fj_id=?", (m.chat.id, target["id"]))
    db.commit()
    await m.reply(f"✅ <b>{escape(target['name'])}</b> force-join se hata diya.")


@router.message(Command("listfj"), GROUP)
async def listfj_cmd(m: Message, bot: Bot):
    if not await is_admin(bot, m.chat.id, m.from_user.id):
        return await m.reply("❌ Sirf admins.")
    channels = get_fj_channels(m.chat.id)
    if not channels:
        return await m.reply(
            "Is group me abhi koi force-join nahi hai.\n"
            "/addfj @channel se add karo."
        )
    lines = []
    for i, ch in enumerate(channels, 1):
        icon = "📢" if ch["type"] == "channel" else "👥"
        lines.append(f"{i}. {icon} <b>{escape(ch['name'])}</b> — <a href='{ch['link']}'>{ch['link']}</a>")
    await m.reply(
        f"<b>Force Join List</b> ({len(channels)} total)\n\n"
        + "\n".join(lines)
        + "\n\n<code>/removefj 1</code> se remove karo."
    )


# ═════════════════════════ TEXT INPUT ═════════════════════════
TEXT_KEYS = {"title", "greeting", "tagline", "custom_text"}
LIMITS    = {"title": 40, "greeting": 40, "tagline": 40}
PROMPTS   = {
    "owner_add":   "👑 <b>Naya Owner</b> add karo.\nUser ka <b>ID</b>, <b>@username</b> bhejo, ya uska koi message <b>forward</b> karo.",
    "title":       "✏️ <b>Banner / Group naam</b> bhejo.\nJaise: <i>FREE OTP HUB</i>",
    "greeting":    "✏️ <b>Greeting line</b> bhejo.\nJaise: <i>Aapka Dil Se Swagat Hai</i>",
    "tagline":     "✏️ <b>Tagline</b> bhejo.\nJaise: <i>FREE OTP</i>",
    "custom_text": (
        "📝 <b>Poora welcome text</b> bhejo.\n\n"
        "• Telegram Bold/Italic/Mono formatting use kar sakte ho\n"
        "• Placeholders: <code>{name}</code> <code>{mention}</code> <code>{id}</code> "
        "<code>{username}</code> <code>{count}</code> <code>{title}</code>\n"
        "• Max ~700 characters"
    ),
}


def pending_filter(m: Message) -> bool:
    if not m.from_user or m.from_user.id not in PENDING or not m.text:
        return False
    if m.chat.id != PENDING[m.from_user.id]["where"]:
        return False
    t = m.text.strip()
    return (not t.startswith("/")) or t.split()[0].split("@")[0] == "/cancel"


async def finish_input(bot: Bot, uid: int, user_msg: Message):
    p = PENDING.pop(uid, None)
    if not p:
        return
    for mid in (p["prompt_id"], user_msg.message_id):
        try:
            await bot.delete_message(p["where"], mid)
        except Exception:
            pass
    menu = "owners" if p["key"] == "owner_add" else ("text" if p["key"] in TEXT_KEYS else "btn")
    await show(bot, p["where"], p["panel_id"], p["chat"], menu)


async def resolve_owner_input(bot: Bot, m: Message):
    fo = getattr(m, "forward_origin", None)
    fu = getattr(fo, "sender_user", None) if fo else None
    if fu:
        return fu.id, fu.full_name
    raw = (m.text or "").strip().split()[0] if m.text else ""
    if raw.lstrip("-").isdigit():
        tid = int(raw)
        try:
            return tid, (await bot.get_chat(tid)).full_name or str(tid)
        except Exception:
            return tid, str(tid)
    uname = raw.lstrip("@").lower()
    if not uname:
        return None, None
    row = db.execute("SELECT user_id FROM seen WHERE username=?", (uname,)).fetchone()
    if row:
        return row[0], "@" + uname
    try:
        chat = await bot.get_chat(f"@{uname}")
        return chat.id, chat.full_name or ("@" + uname)
    except Exception:
        return None, None


@router.message(pending_filter)
async def got_input(m: Message, bot: Bot):
    uid = m.from_user.id
    p   = PENDING[uid]
    cid, key = p["chat"], p["key"]
    raw = m.text.strip()

    if raw.split()[0].split("@")[0] == "/cancel":
        return await finish_input(bot, uid, m)

    if key == "owner_add":
        if not is_owner(uid):
            return await finish_input(bot, uid, m)
        tid, tname = await resolve_owner_input(bot, m)
        if not tid:
            return await m.reply("❌ User nahi mila. Numeric ID, @username ya forwarded message bhejo.")
        add_owner(tid, tname)
        return await finish_input(bot, uid, m)

    s = get_s(cid)
    if key == "custom_text":
        val  = m.html_text
        test = dict(s, custom_text=val)
        if len(render(test, "Group Title", SAMPLE, 9999)) > 1000:
            return await m.reply("❌ Text bahut lamba hai, thoda chhota bhejo (~700 characters).")
    elif key.endswith("_url"):
        if raw.lower() in ("off", "none", "-", "hide"):
            val = ""
        elif raw.startswith("@"):
            val = "https://t.me/" + raw[1:]
        elif raw.startswith(("http://", "https://", "tg://")):
            val = raw
        else:
            return await m.reply("❌ Link <code>https://t.me/...</code> ya <code>@username</code> do.\n"
                                  "Button hide karna ho to <code>off</code> likho.")
    else:
        limit = LIMITS.get(key, 24)
        if len(raw) > limit:
            return await m.reply(f"❌ Max {limit} characters.")
        val = raw

    s[key] = val
    save_s(cid, s)
    await finish_input(bot, uid, m)


# ═════════════════════════ STICKER AUTO REPLY & GREETINGS (.gm, .gn, .ge, @all) ═════════════════════════
@router.message(F.sticker, GROUP)
async def sticker_handler(m: Message, bot: Bot):
    try:
        await m.reply_sticker(m.sticker.file_id)
    except Exception:
        pass


@router.message(Command("tagall", "all"), GROUP)
@router.message(F.text.in_({"@all", "tagall"}))
async def tagall_cmd(m: Message, bot: Bot):
    if not await is_admin(bot, m.chat.id, m.from_user.id):
        return await m.reply("❌ Sirf admins @all use kar sakte hain.")
    s = get_s(m.chat.id)
    text = apply_premium("✨ <b>ATTENTION EVERYONE!</b> 📢\n<i>Please check the group chat right now!</i> 👇", s)
    try:
        await m.reply(text)
    except Exception:
        pass


@router.message(F.text.lower().in_({".gm", "gm", "good morning"}), GROUP)
async def gm_handler(m: Message, bot: Bot):
    s = get_s(m.chat.id)
    text = apply_premium(f"☀️ <b>Good Morning!</b> ☕\n{mention(m.from_user.id, m.from_user.full_name)} ji aur sabhi members ka din shubh ho! 🚀", s)
    await m.reply(text)


@router.message(F.text.lower().in_({".gn", "gn", "good night"}), GROUP)
async def gn_handler(m: Message, bot: Bot):
    s = get_s(m.chat.id)
    text = apply_premium(f"🌙 <b>Good Night!</b> ✨\n{mention(m.from_user.id, m.from_user.full_name)} aur sabhi members ko pyari neend aaye! 💤", s)
    await m.reply(text)


@router.message(F.text.lower().in_({".ge", "ge", "good afternoon", "good evening"}), GROUP)
async def ge_handler(m: Message, bot: Bot):
    s = get_s(m.chat.id)
    text = apply_premium(f"🌅 <b>Good Evening / Afternoon!</b> 🌟\n{mention(m.from_user.id, m.from_user.full_name)} hope your day is going awesome! 🔥", s)
    await m.reply(text)


# ═════════════════════════ COMMAND LIST ═════════════════════════
CMD_SECTIONS = [
    ("🔨 Ban & Kick", "danger", [
        ("ban",   "User ko group se ban karta hai.",        ["/ban  (reply karke)", "/ban @user reason", "/ban 123456789 reason"], "Ban users"),
        ("sban",  "Silent ban.",                             ["/sban  (reply karke)"],                                             "Ban users"),
        ("unban", "Ban hataata hai.",                        ["/unban @user", "/unban 123456789"],                                  "Ban users"),
        ("kick",  "Group se nikaalta hai.",                  ["/kick  (reply karke)", "/kick @user reason"],                        "Ban users"),
    ]),
    ("🔇 Mute", "primary", [
        ("mute",   "Hamesha ke liye mute.",   ["/mute  (reply karke)", "/mute @user reason"], "Ban users"),
        ("unmute", "Mute hataata hai.",         ["/unmute @user", "/unmute  (reply karke)"],    "Ban users"),
        ("tmute",  "Kuch time ke liye mute.",  ["/tmute 30m reason", "/tmute @user 2h"],        "Ban users"),
        ("tban",   "Kuch time ke liye ban.",   ["/tban 1d reason", "/tban @user 1w"],            "Ban users"),
    ]),
    ("⚠️ Warns", "danger", [
        ("warn",         "Warn deta hai.",                    ["/warn  (reply karke)", "/warn @user reason"], "Ban users"),
        ("unwarn",       "Ek warn hataata hai.",              ["/unwarn @user"],                              "Ban users"),
        ("warns",        "User ke warns dikhata hai.",        ["/warns", "/warns @user"],                    "Sab"),
        ("resetwarns",   "Saare warns zero.",                 ["/resetwarns @user"],                         "Ban users"),
        ("setwarnlimit", "Kitne warn par action (2–10).",     ["/setwarnlimit 3"],                            "Ban users"),
        ("setwarnaction","Limit poori hone par kya ho.",      ["/setwarnaction ban", "/setwarnaction mute", "/setwarnaction kick"], "Ban users"),
    ]),
    ("👑 Admin", "success", [
        ("promote", "User ko admin banata hai.", ["/promote  (reply karke)", "/promote @user Boss"], "Add new admins"),
        ("demote",  "Admin se hataata hai.",     ["/demote @user"],                                   "Add new admins"),
        ("tagall",  "Sabko tag karta hai (@all).",["/tagall"],                                          "Admin"),
    ]),
    ("📌 Messages", "primary", [
        ("pin",   "Message pin karta hai.",          ["/pin  (reply karke)"],                                      "Pin messages"),
        ("unpin", "Pin hataata hai.",                 ["/unpin", "/unpin  (reply karke)"],                          "Pin messages"),
        ("del",   "Reply wala message delete.",       ["/del  (reply karke)"],                                      "Delete messages"),
        ("purge", "Ek se aakhir tak sab delete.",     ["/purge  (shuru wale message ko reply karke)"],              "Delete messages"),
    ]),
    ("🧩 Filters", "success", [
        ("filter",  "Keyword par auto-reply.", ["/filter hello Namaste {first}!", "/filter \"good morning\" Gm!"], "Change group info"),
        ("stop",    "Filter hataata hai.", ["/stop hello"],    "Change group info"),
        ("filters", "Saare filters.",      ["/filters"],        "Sab"),
    ]),
    ("🔗 Force Join", "primary", [
        ("addfj",    "Force-join channel/group add karta hai.",   ["/addfj @channel"], "Admin"),
        ("removefj", "Force-join remove karta hai.",              ["/removefj 1"],     "Admin"),
        ("listfj",   "Force-join list dikhata hai.",              ["/listfj"],         "Admin"),
    ]),
    ("ℹ️ Info", "primary", [
        ("id",     "Chat ID aur user ID.",       ["/id"],  "Sab"),
        ("admins", "Group ke admins ki list.",    ["/admins"], "Sab"),
        ("help",   "Moderation commands.",        ["/help"],   "Sab"),
        ("start",  "Bot ka intro (private).",     ["/start"],  "Sab"),
    ]),
    ("⚙️ Welcome Setup", "primary", [
        ("admin",      "Admin panel.",                       ["/admin"],         "Admin"),
        ("settitle",   "Banner ka group naam.",              ["/settitle HUB"],  "Admin"),
        ("setgroup",   "Button 1 (Group) link.",             ["/setgroup https://t.me/xxx"], "Admin"),
        ("setchannel", "Button 2 (Channel) link.",           ["/setchannel @xxx"],           "Admin"),
        ("setbot",     "Button 3 (Bot) link.",               ["/setbot @xxx"],               "Admin"),
        ("setowner",   "Button 4 (Owner) link.",             ["/setowner @xxx"],             "Admin"),
        ("setwelcome", "Custom welcome text.",               ["/setwelcome Hi"],             "Admin"),
        ("cancel",     "Text-input cancel karta hai.",       ["/cancel"],                    "Admin"),
    ]),
    ("🔒 Owner", "danger", [
        ("stats",        "Bot ke groups / users.",           ["/stats"],         "Sirf Owner"),
        ("addbotadmin",  "Global bot admin add karein.",     ["/addbotadmin @user"], "Sirf Owner"),
        ("removebotadmin","Global bot admin remove karein.", ["/removebotadmin @user"], "Sirf Owner"),
        ("broadcast",    "Sabko message bhejta hai.",        ["/broadcast"],     "Sirf Owner"),
    ]),
]
CMD_INDEX       = {n: (d, u, p) for _t, _s, items in CMD_SECTIONS for n, d, u, p in items}
ADMIN_MENU_CMDS = ["ban","unban","kick","mute","unmute","tmute","tban","warn","unwarn","warns",
                   "resetwarns","promote","demote","pin","unpin","del","purge","filter","stop",
                   "filters","addfj","removefj","listfj","admin","id","admins","help","tagall"]


def cmd_menu_text(cid_title: str) -> str:
    return (
        "╔══════════════════════════╗\n"
        "       📖  <b>COMMANDS</b>\n"
        "╚══════════════════════════╝\n"
        f"📌 <b>{escape(cid_title)}</b>\n\n"
        "Kisi bhi command button par tap karo — detail aur usage dikhega."
    )


def cmd_detail(name: str) -> str:
    desc, usage, perm = CMD_INDEX[name]
    use = "\n".join(f"  ➤ <code>{escape(u)}</code>" for u in usage)
    return (
        f"┌─────────────────────────\n"
        f"│  📌 <b>/{name}</b>\n"
        f"└─────────────────────────\n\n"
        f"📝 <b>Kya karta hai?</b>\n{escape(desc)}\n\n"
        f"💡 <b>Use kaise karein</b>\n{use}\n\n"
        f"🔑 <b>Permission:</b>  <i>{escape(perm)}</i>"
    )


MOD_HELP = (
    "╔══════════════════════════╗\n"
    "    🛡  <b>MODERATION COMMANDS</b>\n"
    "╚══════════════════════════╝\n"
    "<i>User ko reply karo, ya @username / ID do</i>\n\n"
    "🔨 <b>Ban & Kick</b>\n"
    "  <code>/ban</code>  <code>/sban</code>  <code>/unban</code>  <code>/kick</code>\n\n"
    "🔇 <b>Mute & Tagall</b>\n"
    "  <code>/mute</code>  <code>/unmute</code>  <code>/tagall (@all)</code>\n\n"
    "⚠️ <b>Warns</b>\n"
    "  <code>/warn</code>  <code>/unwarn</code>  <code>/warns</code>  <code>/resetwarns</code>\n\n"
    "👑 <b>Admin & Promote</b>\n"
    "  <code>/promote</code>  <code>/demote</code>\n\n"
    "📌 <b>Messages</b>\n"
    "  <code>/pin</code>  <code>/unpin</code>  <code>/del</code>  <code>/purge</code>\n\n"
    "🧩 <b>Filters & Force Join</b>\n"
    "  <code>/filter</code>  <code>/stop</code>  <code>/addfj</code>  <code>/listfj</code>"
)


def onoff(v):
    return "ON ✅" if v else "OFF ❌"


def tog(cid, key, label, s, menu="main"):
    return btn(f"{label}: {onoff(s[key])}", cb=f"t:{cid}:{key}:{menu}",
               style="success" if s[key] else "danger")


def back(cid):
    return [btn("⬅️ Back", cb=f"m:{cid}:main")]


def build(menu: str, cid: int, s: dict, title: str):
    name = f"<b>{escape(title)}</b>"

    if menu == "text":
        text = (
            f"✏️ <b>Text Edit</b> — {name}\n\n"
            f"• Banner Title: <code>{escape(s['title'] or '(auto: group naam)')}</code>\n"
            f"• Greeting: <code>{escape(s['greeting'])}</code>\n"
            f"• Tagline: <code>{escape(s['tagline'])}</code>\n"
            f"• Full custom text: <b>{'Haan' if s['custom_text'] else 'Nahi (theme use ho raha)'}</b>"
        )
        kb = [
            [btn("✏️ Banner Name", cb=f"e:{cid}:title",       style="primary"),
             btn("✏️ Greeting",    cb=f"e:{cid}:greeting",    style="primary")],
            [btn("✏️ Tagline",     cb=f"e:{cid}:tagline",     style="primary"),
             btn("📝 Full Text",   cb=f"e:{cid}:custom_text", style="success")],
            [btn("🎲 Greeting Preset", cb=f"gp:{cid}")],
            [btn("🗑 Custom Text Hatao", cb=f"t:{cid}:custom_text:text", style="danger")],
            back(cid),
        ]

    elif menu == "btn":
        lines = []
        kb    = []
        for n in (1, 2, 3, 4):
            lines.append(
                f"<b>Button {n}</b>: {escape(s[f'b{n}_text'])} — "
                f"{COLOR_LABEL[s[f'b{n}_color']]} — {escape(s[f'b{n}_url'] or 'HIDDEN')}"
            )
            kb.append([btn(f"▶ {s[f'b{n}_text']}", cb="noop", style=s[f"b{n}_color"])])
            kb.append([
                btn("✏️ Naam", cb=f"e:{cid}:b{n}_text"),
                btn("🔗 Link",    cb=f"e:{cid}:b{n}_url"),
                btn(f"🎨 {COLOR_LABEL[s[f'b{n}_color']]}", cb=f"c:{cid}:{n}"),
            ])
        kb.append(back(cid))
        text = (
            f"🎨 <b>Buttons</b> — {name}\n\n"
            + "\n".join(lines)
            + "\n\n🎨 dabane par color badalta hai: Blue → Green → Red → Default"
        )

    elif menu == "look":
        sample = render(s, title, SAMPLE, 78)
        text = (
            f"🎭 <b>Look &amp; Font</b> — {name}\n"
            f"Theme: <b>{THEME_NAMES[s['theme']]}</b> • Font: <b>{FONT_STYLES[s['font']][0]}</b> • "
            f"Code Style: <b>{'ON' if s['code_style'] else 'OFF'}</b>\n\n"
            f"<b>Sample:</b>\n{sample}"
        )
        kb = [
            [btn(f"🎭 Theme: {THEME_NAMES[s['theme']]} ▶", cb=f"th:{cid}", style="primary"),
             btn("🔤 Font Style ▶", cb=f"m:{cid}:font", style="primary")],
            [tog(cid, "code_style", "💻 Code Style", s, "look")],
            [btn("🎲 Greeting Preset", cb=f"gp:{cid}", style="success")],
            back(cid),
        ]

    elif menu == "font":
        sample = render(s, title, SAMPLE, 78)
        text = (
            f"🔤 <b>Font Style</b> — {name}\n"
            f"Abhi: <b>{FONT_STYLES[s['font']][0]}</b> • Code Style: <b>{'ON' if s['code_style'] else 'OFF'}</b>\n\n"
            f"<b>Sample:</b>\n{sample}"
        )
        row = []
        kb  = []
        for i, (fname, _k) in enumerate(FONT_STYLES):
            mark = "✅ " if s["font"] == i else ""
            row.append(btn(f"{mark}{fx('Welcome', i, True)}", cb=f"fs:{cid}:{i}",
                           style="success" if s["font"] == i else "primary"))
            if len(row) == 2:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        kb.append([tog(cid, "code_style", "💻 Code Style (monospace)", s, "font")])
        kb.append([btn("⬅️ Back", cb=f"m:{cid}:look")])

    elif menu == "cmds":
        text = cmd_menu_text(title)
        kb   = []
        for sec_title, sec_style, items in CMD_SECTIONS:
            kb.append([btn(f"━━ {sec_title} ━━", cb="noop")])
            row = []
            for n, *_r in items:
                row.append(btn(f"/{n}", cb=f"m:{cid}:cmd_{n}", style=sec_style))
                if len(row) == 3:
                    kb.append(row)
                    row = []
            if row:
                kb.append(row)
        kb.append(back(cid))

    elif menu.startswith("cmd_") and menu[4:] in CMD_INDEX:
        text = cmd_detail(menu[4:])
        kb   = [[btn("⬅️ Commands", cb=f"m:{cid}:cmds", style="primary"),
                 btn("🏠 Panel", cb=f"m:{cid}:main")]]

    elif menu == "card":
        current_card_name = PALETTES[s['card'] % len(PALETTES)][0]
        text = f"🌈 <b>Card Style / Theme (15 Khatarnak Cards)</b> — {name}\nAbhi chuna hua style: <b>{current_card_name}</b>\nNeeche se koi bhi khatarnak card style chuno, phir Preview dekho!"
        styles = ["danger", "success", "danger", "primary", "danger", "success", "primary", "success", "danger", "primary", "success", "danger", "primary", "success", "danger"]
        icons  = ["🔥", "👑", "☣️", "❄️", "💀", "🟢", "⚡", "🌊", "🔮", "💎", "💖", "⚡", "🌿", "☀️", "💜"]
        row = []
        kb = []
        for i, (pn, *_c) in enumerate(PALETTES):
            mark = "✅ " if s["card"] == i else ""
            row.append(btn(f"{mark}{icons[i]} {pn}", cb=f"cc:{cid}:{i}", style=styles[i % len(styles)]))
            if len(row) == 2:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        kb.append([btn("👁 Preview Card", cb=f"p:{cid}", style="success")])
        kb.append(back(cid))

    elif menu == "clean":
        da   = s["delete_after"]
        text = f"🧹 <b>Cleanup</b> — {name}"
        kb   = [
            [tog(cid, "goodbye",       "Goodbye msg",           s, "clean")],
            [tog(cid, "clean_service", "Join/Left msg delete",  s, "clean")],
            [tog(cid, "clean_old",     "Purana welcome delete", s, "clean")],
            [btn(f"⏱ Auto-delete: {'OFF' if not da else str(da)+'s'}", cb=f"d:{cid}", style="primary")],
            back(cid),
        ]

    elif menu == "fj":
        channels = get_fj_channels(cid)
        fj_color = s.get("fj_btn_color", "danger")
        lines    = []
        for i, ch in enumerate(channels, 1):
            icon = "📢" if ch["type"] == "channel" else "👥"
            lines.append(f"{i}. {icon} <b>{escape(ch['name'])}</b>")
        text = (
            f"🔗 <b>Force Join</b> — {name}\n\n"
            f"Verify button color: <b>{COLOR_LABEL[fj_color]}</b>\n"
            f"Total entries: <b>{len(channels)}</b>\n\n"
            + ("\n".join(lines) if lines else "<i>Koi entry nahi</i>")
            + "\n\n<code>/addfj @channel</code> — add karo\n<code>/removefj 1</code> — remove karo"
        )
        kb = [
            [btn(f"🎨 Verify Button: {COLOR_LABEL[fj_color]}", cb=f"fjc:{cid}", style=fj_color)],
            back(cid),
        ]

    elif menu == "mod":
        nf   = db.execute("SELECT COUNT(*) FROM filters WHERE chat_id=?", (cid,)).fetchone()[0]
        text = (
            f"🛡 <b>Moderation</b> — {name}\n\n"
            f"⚠️ Warn limit: <b>{s['warn_limit']}</b>\n"
            f"🔨 Limit poori hone par: <b>{s['warn_action'].upper()}</b>\n"
            f"🧩 Filters: <b>{nf}</b>\n\n" + MOD_HELP
        )
        kb = [
            [btn(f"⚠️ Warn limit: {s['warn_limit']}", cb=f"wl:{cid}", style="primary"),
             btn(f"🔨 Action: {s['warn_action'].upper()}", cb=f"wa:{cid}", style="danger")],
            back(cid),
        ]

    elif menu == "owners":
        extra = db.execute("SELECT user_id, name FROM bot_admins").fetchall()
        lines = [f"🔒 <code>{i}</code> — Primary" for i in sorted(OWNER_IDS)]
        kb = []
        for uid_, nm in extra:
            if uid_ in OWNER_IDS:
                continue
            lines.append(f"👑 <code>{uid_}</code> — {escape(nm or 'Owner')}")
            kb.append([btn(f"❌ Remove {(nm or str(uid_))[:20]}", cb=f"ow:{cid}:del:{uid_}", style="danger")])
        text = (
            f"👑 <b>Owners</b> — {name}\n\n"
            "Owners ke paas bot ke saare powers hote hain (har group me admin panel, "
            "/broadcast, /stats). Jitne chaho add kar sakte ho.\n\n"
            + "\n".join(lines)
        )
        kb.insert(0, [btn("➕ Add Owner", cb=f"e:{cid}:owner_add", style="success")])
        kb.append(back(cid))

    elif menu == "reset":
        text = f"♻️ <b>Reset</b> — {name}\nSab settings default ho jayengi. Pakka?"
        kb   = [[btn("✅ Haan, reset", cb=f"r:{cid}:yes", style="danger"),
                 btn("❌ Nahi", cb=f"m:{cid}:main", style="success")]]

    else:  # main
        da   = s["delete_after"]
        pe_on = s.get("premium_emoji", True)
        welcome_st = "✅ ON" if s["welcome"] else "❌ OFF"
        image_st   = "✅ ON" if s["image"]   else "❌ OFF"
        pe_st      = "💎 ON" if pe_on        else "⚪ OFF"
        text = (
            "╔══════════════════════════╗\n"
            "✨ ⚙️  <b>VORTEX ADMIN PANEL</b>  ⚙️ ✨\n"
            "╚══════════════════════════╝\n"
            f"📌 Group: {name}\n\n"
            f"┌ 🎭 Theme   »  <b>{THEME_NAMES[s['theme']]}</b>\n"
            f"├ 🔤 Font    »  <b>{FONT_STYLES[s['font']][0]}</b>\n"
            f"├ 🌈 Card    »  <b>{PALETTES[s['card'] % len(PALETTES)][0]}</b>\n"
            f"├ ⏱ Delete  »  <b>{'OFF' if not da else str(da)+'s'}</b>\n"
            f"├ 👋 Welcome »  <b>{welcome_st}</b>\n"
            f"├ 🖼 Image   »  <b>{image_st}</b>\n"
            f"└ 💎 Pr.Emoji»  <b>{pe_st}</b>"
        )

        kb = [
            [tog(cid, "welcome", "👋 Welcome", s),
             tog(cid, "image",   "🖼 Image", s)],
            [tog(cid, "premium_emoji", "💎 Premium Emojis", s)],
            [btn("✏️ Text & Banner Edit", cb=f"m:{cid}:text",  style="primary"),
             btn("🎨 Buttons",            cb=f"m:{cid}:btn",   style="primary")],
            [btn("🎭 Look & Font",        cb=f"m:{cid}:look",  style="primary"),
             btn("🌈 Card Style (15+)",   cb=f"m:{cid}:card",  style="primary")],
            [btn("🧹 Cleanup",            cb=f"m:{cid}:clean", style="primary"),
             btn("🛡 Moderation",         cb=f"m:{cid}:mod",   style="primary")],
            [btn("🔗 Force Join",         cb=f"m:{cid}:fj",    style="primary"),
             btn("📖 All Commands",       cb=f"m:{cid}:cmds",  style="success")],
            [btn("👑 Owners",             cb=f"m:{cid}:owners", style="danger")],
            [btn("👁 Preview",            cb=f"p:{cid}",       style="success"),
             btn("♻️ Reset",              cb=f"m:{cid}:reset", style="danger"),
             btn("✖️ Close",              cb="close")],
            [btn("🔨 /ban",   cb=f"m:{cid}:cmd_ban",    style="danger"),
             btn("🔇 /mute",  cb=f"m:{cid}:cmd_mute",   style="danger"),
             btn("👢 /kick",  cb=f"m:{cid}:cmd_kick",   style="danger")],
            [btn("⚠️ /warn", cb=f"m:{cid}:cmd_warn",   style="primary"),
             btn("📌 /pin",  cb=f"m:{cid}:cmd_pin",    style="primary"),
             btn("🗑 /purge", cb=f"m:{cid}:cmd_purge",  style="primary")],
        ]

    text = apply_premium(text, s)
    return text, InlineKeyboardMarkup(inline_keyboard=kb)


async def show(bot: Bot, chat_id: int, msg_id: int, cid: int, menu: str):
    s     = get_s(cid)
    title = await group_title(bot, cid, s)
    text, kb = build(menu, cid, s, title)
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            log.warning("panel edit: %s", e)


@router.message(Command("admin"), GROUP)
async def admin_group(m: Message, bot: Bot):
    if not await is_admin(bot, m.chat.id, m.from_user.id):
        return await m.reply("❌ Sirf admins use kar sakte hain.")
    s = get_s(m.chat.id)
    save_s(m.chat.id, s)
    text, kb = build("main", m.chat.id, s, await group_title(bot, m.chat.id, s))
    await m.answer(text, reply_markup=kb)


@router.message(Command("admin"), F.chat.type == ChatType.PRIVATE)
async def admin_dm(m: Message, bot: Bot):
    add_user(m.from_user.id)
    rows = []
    for (cid,) in db.execute("SELECT chat_id FROM chats").fetchall():
        if len(rows) >= 20:
            break
        if not await is_admin(bot, cid, m.from_user.id):
            continue
        try:
            ch = await bot.get_chat(cid)
        except Exception:
            continue
        rows.append([btn(f"📂 {(ch.title or str(cid))[:30]}", cb=f"o:{cid}", style="primary")])

    if not rows:
        if not is_bot_admin(m.from_user.id):
            return
        return await m.answer(
            "Abhi koi group register nahi hai.\n"
            "Bot ko group me add + admin banao, wahan ek baar /admin likho."
        )

    await m.answer(
        "📂 <b>Kaunsa group manage karna hai?</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data == "noop")
async def cb_noop(c: CallbackQuery):
    await c.answer("🙂")


@router.callback_query(F.data == "close")
async def cb_close(c: CallbackQuery):
    try:
        await c.message.delete()
    except Exception:
        pass


TOGGLES = {"welcome", "image", "goodbye", "clean_service", "clean_old", "code_style", "premium_emoji"}


@router.callback_query(F.data.regexp(r"^(m|t|c|e|f|fs|th|cc|gp|d|p|r|o|wl|wa|fjc|ow):"))
async def cb_panel(c: CallbackQuery, bot: Bot):
    parts = c.data.split(":")
    act, cid = parts[0], int(parts[1])
    if not await is_admin(bot, cid, c.from_user.id):
        return await c.answer("Sirf admins!", show_alert=True)

    s    = get_s(cid)
    menu = "main"

    if (act == "ow" or (act == "m" and parts[2] == "owners")
            or (act == "e" and parts[2] == "owner_add")) and not is_owner(c.from_user.id):
        return await c.answer("Sirf Owners ke liye!", show_alert=True)

    if act == "ow":
        if parts[2] == "del":
            if not remove_owner(int(parts[3])):
                return await c.answer("Primary owner remove nahi ho sakta.", show_alert=True)
            await c.answer("✅ Owner hata diya")
        menu = "owners"
        await show(bot, c.message.chat.id, c.message.message_id, cid, menu)
        return

    if act == "e":
        key = parts[2]
        if key.endswith("_url"):
            hint = ("🔗 <b>Button ka link</b> bhejo.\n"
                    "<code>https://t.me/...</code> ya <code>@username</code>\n"
                    "Button hide karna ho to <code>off</code> likho.")
        elif key.endswith("_text"):
            hint = "✏️ <b>Button ka naam</b> bhejo (emoji bhi, max 24 chars)."
        else:
            hint = PROMPTS[key]
        msg = await bot.send_message(c.message.chat.id, hint + "\n\n❌ Cancel: /cancel")
        PENDING[c.from_user.id] = {
            "chat": cid, "key": key, "where": c.message.chat.id,
            "panel_id": c.message.message_id, "prompt_id": msg.message_id,
        }
        return await c.answer("Ab apna message bhejo ✍️")

    if act == "p":
        title = await group_title(bot, cid, s)
        msg   = await send_welcome(bot, c.message.chat.id, cid, c.from_user, s, title)
        asyncio.create_task(delete_later(bot, c.message.chat.id, msg.message_id, 25))
        return await c.answer("👁 Preview 25 sec me delete ho jayega")

    if act == "m":
        menu = parts[2]
    elif act == "o":
        menu = "main"
    elif act == "t":
        key = parts[2]
        if key in TOGGLES:
            s[key] = not s[key]
        elif key == "custom_text":
            s["custom_text"] = ""
        menu = parts[3] if len(parts) > 3 else "main"
    elif act == "c":
        k     = f"b{parts[2]}_color"
        s[k]  = COLOR_ORDER[(COLOR_ORDER.index(s[k]) + 1) % len(COLOR_ORDER)]
        menu  = "btn"
    elif act == "f":
        s["font"] = (s["font"] + 1) % len(FONT_STYLES)
        menu = "look"
    elif act == "fs":
        s["font"] = int(parts[2]) % len(FONT_STYLES)
        menu = "font"
    elif act == "th":
        s["theme"]       = (s["theme"] + 1) % len(THEMES)
        s["custom_text"] = ""
        menu = "look"
    elif act == "gp":
        i            = GREETINGS.index(s["greeting"]) if s["greeting"] in GREETINGS else -1
        s["greeting"]= GREETINGS[(i + 1) % len(GREETINGS)]
        menu = "look"
    elif act == "cc":
        s["card"] = int(parts[2]) % len(PALETTES)
        menu = "card"
    elif act == "d":
        cycle        = [0, 30, 60, 300, 600]
        i            = cycle.index(s["delete_after"]) if s["delete_after"] in cycle else -1
        s["delete_after"] = cycle[(i + 1) % len(cycle)]
        menu = "clean"
    elif act == "wl":
        s["warn_limit"] = s["warn_limit"] + 1 if s["warn_limit"] < 10 else 2
        menu = "mod"
    elif act == "wa":
        order           = ["ban", "mute", "kick"]
        s["warn_action"]= order[(order.index(s["warn_action"]) + 1) % 3]
        menu = "mod"
    elif act == "fjc":
        s["fj_btn_color"] = COLOR_ORDER[(COLOR_ORDER.index(s.get("fj_btn_color","danger")) + 1) % len(COLOR_ORDER)]
        menu = "fj"
    elif act == "r":
        if len(parts) > 2 and parts[2] == "yes":
            s = dict(DEFAULTS)
            await c.answer("Reset ho gaya ✅")
        else:
            menu = "reset"

    save_s(cid, s)
    await show(bot, c.message.chat.id, c.message.message_id, cid, menu)
    try:
        await c.answer()
    except Exception:
        pass


# ═════════════════════════ QUICK SET COMMANDS ═════════════════════════
SET_KEYS = {
    "settitle":   "title",
    "setgroup":   "b1_url",
    "setchannel": "b2_url",
    "setbot":     "b3_url",
    "setowner":   "b4_url",
    "setwelcome": "custom_text",
}


@router.message(Command(*SET_KEYS.keys()), GROUP)
async def set_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await is_admin(bot, m.chat.id, m.from_user.id):
        return await m.reply("❌ Sirf admins.")
    if not command.args:
        return await m.reply(f"Usage: /{command.command} &lt;value&gt;\nYa /admin use karo.")
    key = SET_KEYS[command.command]
    val = command.args.strip()
    if key.endswith("_url") and not val.startswith(("http://", "https://", "tg://")):
        if val.startswith("@"):
            val = "https://t.me/" + val[1:]
        else:
            return await m.reply("❌ Valid link do (https://t.me/...) ya @username.")
    s      = get_s(m.chat.id)
    s[key] = val
    save_s(m.chat.id, s)
    await m.reply("✅ Updated! /admin → Preview se dekh lo.")


# ═════════════════════════ /start (ULTRA DESIGNED & VORTEX PROMO) ═════════════════════════
@router.message(CommandStart(), F.chat.type == ChatType.PRIVATE)
async def start(m: Message, bot: Bot):
    add_user(m.from_user.id)
    me = await bot.get_me()
    
    intro_text = (
        "✨ 🌟 **VORTEX WELCOME & MANAGEMENT SYSTEM** 🌟 ✨\n\n"
        "╔══════════════════════════════════╗\n"
        "║  🚀 <b>ULTIMATE GROUP AUTOMATION</b>  🚀  ║\n"
        "╚══════════════════════════════════╝\n\n"
        "👋 Hello <b>{name}</b>! Welcome to the most powerful, high-speed and feature-rich Telegram Management Bot.\n\n"
        "🔥 <b>SPONSOR & POWERED BY:</b>\n"
        "💎 <b><a href='https://t.me/VORTEX_OTP_STOREBOT'>@VORTEX_OTP_STOREBOT</a></b> 💎\n"
        "<i>Looking for lightning-fast, 100% secure, and best-rate OTP verification services? Check out <a href='https://t.me/VORTEX_OTP_STOREBOT'>@VORTEX_OTP_STOREBOT</a> — India's No.1 trusted digital store with instant automated delivery & 24/7 active support!</i> ⚡\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "🛠 <b>HOW TO DEPLOY IN YOUR GROUP:</b>\n"
        "1️⃣ Add me to your group with full administrator privileges.\n"
        "2️⃣ Give me <b>Delete Messages</b> & <b>Ban Users</b> permissions.\n"
        "3️⃣ Type <code>/admin</code> inside your group to launch the fully customizable Control Panel!\n\n"
        "✨ <b>EXOTIC FEATURES LOADED:</b>\n"
        "• 🎨 <b>15+ Khatarnak Neon/Cyber Image Card Themes</b>\n"
        "• ✏️ Fully customizable card banner title, greeting & tagline\n"
        "• 🛡 Advanced Rose-style group moderation & force-join system\n"
        "• 👑 Global Bot Admin & Group Promote/Demote control\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    ).format(name=escape(m.from_user.full_name))

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [btn("⚡ Visit @VORTEX_OTP_STOREBOT ⚡", url=BOT_URL, style="success")],
        [btn("➕ Add Me To Your Group", url=f"https://t.me/{me.username}?startgroup=true", style="primary")],
        [btn("📢 Official Channel", url=CHANNEL_URL, style="primary"),
         btn("👑 Contact Owner",   url=OWNER_URL,   style="danger")],
    ])
    
    msg = await m.answer("⚡ <i>Establishing secure connection with Vortex Network...</i>")
    await asyncio.sleep(0.3)
    await bot.edit_message_text(intro_text, chat_id=m.chat.id, message_id=msg.message_id, reply_markup=kb, disable_web_page_preview=True)


# ═════════════════════════ OWNER & BOT ADMIN COMMANDS ═════════════════════════
@router.message(Command("addbotadmin", "addowner"), OWNER)
async def add_bot_admin(m: Message, command: CommandObject, bot: Bot):
    uid, name, _ = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("❌ Kise bot admin banana hai? User ko reply karo ya @username/ID do.")
    add_owner(uid, name or "")
    await m.reply(f"👑 Success! <b>{escape(name or str(uid))}</b> ab Owner ban chuka hai.")


@router.message(Command("removebotadmin", "removeowner"), OWNER)
async def remove_bot_admin(m: Message, command: CommandObject, bot: Bot):
    uid, name, _ = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("❌ Kise bot admin se hatana hai? User ko reply karo ya @username/ID do.")
    if not remove_owner(uid):
        return await m.reply("❌ Primary owner (.env wala) ko remove nahi kar sakte.")
    await m.reply(f"✅ Success! <b>{escape(name or str(uid))}</b> ab Owner nahi raha.")


@router.message(Command("stats"), OWNER)
async def stats(m: Message):
    g = db.execute("SELECT COUNT(*) FROM chats").fetchone()[0]
    u = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    f = db.execute("SELECT COUNT(*) FROM force_join").fetchone()[0]
    ba = db.execute("SELECT COUNT(*) FROM bot_admins").fetchone()[0]
    await m.answer(f"📊 <b>Bot Global Stats</b>\nGroups Managed: <b>{g}</b>\nPrivate Users: <b>{u}</b>\nForce Join Rules: <b>{f}</b>\nGlobal Bot Admins: <b>{ba}</b>")


@router.message(Command("broadcast"), OWNER)
async def broadcast(m: Message):
    if not m.reply_to_message:
        return await m.reply("Kisi message par reply karke /broadcast likho.")
    ids  = [r[0] for r in db.execute("SELECT chat_id FROM chats")]
    ids += [r[0] for r in db.execute("SELECT user_id FROM users")]
    ok = fail = 0
    for i in set(ids):
        try:
            await m.reply_to_message.copy_to(i)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.04)
    await m.answer(f"✅ Broadcast Sent: {ok}\n❌ Failed: {fail}")


# ═════════════════════════ MODERATION ═════════════════════════
class SeenMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        try:
            if event.chat.type in ("group", "supergroup"):
                users = [event.from_user]
                if event.reply_to_message:
                    users.append(event.reply_to_message.from_user)
                users += list(event.new_chat_members or [])
                for u in users:
                    if u and u.username:
                        db.execute("INSERT OR REPLACE INTO seen(username,user_id) VALUES(?,?)",
                                   (u.username.lower(), u.id))
                db.commit()
        except Exception:
            pass
        return await handler(event, data)


router.message.outer_middleware(SeenMiddleware())


def mention(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={uid}">{escape(name)}</a>'


def err(e: TelegramBadRequest) -> str:
    return f"❌ {escape(str(e))}"


async def has_right(bot: Bot, chat_id: int, uid: int, right: str) -> bool:
    if is_bot_admin(uid):
        return True
    try:
        m = await bot.get_chat_member(chat_id, uid)
        if m.status == "creator":
            return True
        return bool(getattr(m, right, False))
    except Exception:
        return False


async def resolve_target(bot: Bot, m: Message, args: str | None):
    if m.reply_to_message and m.reply_to_message.from_user:
        u    = m.reply_to_message.from_user
        rest = args or ""
        return u.id, u.full_name, rest
    if args:
        parts = args.split(None, 1)
        target = parts[0]
        rest   = parts[1] if len(parts) > 1 else ""
        if target.lstrip("-").isdigit():
            uid = int(target)
            return uid, str(uid), rest
        uname = target.lstrip("@").lower()
        row   = db.execute("SELECT user_id FROM seen WHERE username=?", (uname,)).fetchone()
        if row:
            return row[0], target, rest
        try:
            chat = await bot.get_chat(f"@{uname}")
            return chat.id, chat.full_name or target, rest
        except Exception:
            pass
    return None, None, args or ""


@router.message(Command("promote"), GROUP)
async def promote_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_promote_members"):
        return await m.reply("❌ Permission nahi.")
    uid, name, title = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("Kise promote karna hai? Reply karo ya @username/ID do.")
    try:
        await bot.promote_chat_member(
            m.chat.id, uid,
            can_delete_messages=True, can_restrict_members=True,
            can_pin_messages=True,    can_change_info=True,
            can_invite_users=True,    can_manage_chat=True,
        )
        if title:
            try:
                await bot.set_chat_administrator_custom_title(m.chat.id, uid, title[:16])
            except Exception:
                pass
        await m.reply(f"👑 {mention(uid, name or str(uid))} ab group me Admin ban gaya hai!"
                      + (f" (<i>{escape(title)}</i>)" if title else ""))
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("demote"), GROUP)
async def demote_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_promote_members"):
        return await m.reply("❌ Permission nahi.")
    uid, name, _ = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("Kise demote karna hai? Reply karo ya @username/ID do.")
    try:
        await bot.promote_chat_member(m.chat.id, uid)
        await m.reply(f"✅ {mention(uid, name or str(uid))} ko Admin se hata diya gaya hai (Demoted).")
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("ban"), GROUP)
async def ban_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_restrict_members"):
        return await m.reply("❌ Permission nahi.")
    uid, name, reason = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("Kise ban karna hai?")
    try:
        await bot.ban_chat_member(m.chat.id, uid)
        await m.reply(f"🔨 {mention(uid, name or str(uid))} ban ho gaya." + (f"\nReason: {escape(reason)}" if reason else ""))
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("unban"), GROUP)
async def unban_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_restrict_members"):
        return await m.reply("❌ Permission nahi.")
    uid, name, _ = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("Kise unban karna hai?")
    try:
        await bot.unban_chat_member(m.chat.id, uid, only_if_banned=True)
        await m.reply(f"✅ {mention(uid, name or str(uid))} unban ho gaya.")
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("kick"), GROUP)
async def kick_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_restrict_members"):
        return await m.reply("❌ Permission nahi.")
    uid, name, reason = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("Kise kick karna hai?")
    try:
        await bot.ban_chat_member(m.chat.id, uid)
        await bot.unban_chat_member(m.chat.id, uid)
        await m.reply(f"👢 {mention(uid, name or str(uid))} kick ho gaya." + (f"\nReason: {escape(reason)}" if reason else ""))
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("mute"), GROUP)
async def mute_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_restrict_members"):
        return await m.reply("❌ Permission nahi.")
    uid, name, reason = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("Kise mute karna hai?")
    try:
        await bot.restrict_chat_member(m.chat.id, uid, ChatPermissions())
        await m.reply(f"🔇 {mention(uid, name or str(uid))} mute ho gaya." + (f"\nReason: {escape(reason)}" if reason else ""))
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("unmute"), GROUP)
async def unmute_cmd(m: Message, command: CommandObject, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_restrict_members"):
        return await m.reply("❌ Permission nahi.")
    uid, name, _ = await resolve_target(bot, m, command.args)
    if not uid:
        return await m.reply("Kise unmute karna hai?")
    try:
        await bot.restrict_chat_member(
            m.chat.id, uid,
            ChatPermissions(can_send_messages=True, can_send_other_messages=True, can_send_polls=True, can_add_web_page_previews=True, can_invite_users=True)
        )
        await m.reply(f"✅ {mention(uid, name or str(uid))} unmute ho gaya.")
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("pin"), GROUP)
async def pin_cmd(m: Message, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_pin_messages"):
        return await m.reply("❌ Permission nahi.")
    if not m.reply_to_message:
        return await m.reply("Pin karne ke liye message ko reply karo.")
    try:
        await bot.pin_chat_message(m.chat.id, m.reply_to_message.message_id, disable_notification=True)
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("unpin"), GROUP)
async def unpin_cmd(m: Message, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_pin_messages"):
        return await m.reply("❌ Permission nahi.")
    try:
        if m.reply_to_message:
            await bot.unpin_chat_message(m.chat.id, m.reply_to_message.message_id)
        else:
            await bot.unpin_chat_message(m.chat.id)
    except TelegramBadRequest as e:
        await m.reply(err(e))


@router.message(Command("del"), GROUP)
async def del_cmd(m: Message, bot: Bot):
    if not await has_right(bot, m.chat.id, m.from_user.id, "can_delete_messages"):
        return await m.reply("❌ Permission nahi.")
    if not m.reply_to_message:
        return await m.reply("Delete karne ke liye message ko reply karo.")
    for mid in (m.reply_to_message.message_id, m.message_id):
        try:
            await bot.delete_message(m.chat.id, mid)
        except Exception:
            pass


@router.message(Command("id"))
async def id_cmd(m: Message):
    lines = [f"🆔 Chat ID: <code>{m.chat.id}</code>"]
    if m.reply_to_message and m.reply_to_message.from_user:
        u = m.reply_to_message.from_user
        lines.append(f"👤 {escape(u.full_name)}: <code>{u.id}</code>")
    elif m.from_user:
        lines.append(f"👤 Tumhara ID: <code>{m.from_user.id}</code>")
    await m.reply("\n".join(lines))


@router.message(Command("admins"), GROUP)
async def admins_cmd(m: Message, bot: Bot):
    admins = await bot.get_chat_administrators(m.chat.id)
    lines  = [
        ("👑 " if a.status == "creator" else "🛡 ")
        + escape(a.user.full_name)
        for a in admins if not a.user.is_bot
    ]
    await m.reply("<b>Group Admins</b>\n" + "\n".join(lines))


@router.message(Command("help"))
async def help_cmd(m: Message):
    await m.reply(MOD_HELP)


# ═════════════════════════ AUTO-RESTART & RUN ═════════════════════════
async def set_commands(bot: Bot):
    def cmds(names):
        return [BotCommand(command=n, description=CMD_INDEX[n][0].split("\n")[0][:200])
                for n in names if n in CMD_INDEX]
    try:
        await bot.set_my_commands(cmds(["start","admin","help","id"]), scope=BotCommandScopeAllPrivateChats())
        await bot.set_my_commands(cmds(["id","help","warns","filters","admins","listfj","tagall"]), scope=BotCommandScopeAllGroupChats())
        await bot.set_my_commands(cmds(ADMIN_MENU_CMDS), scope=BotCommandScopeAllChatAdministrators())
    except Exception as e:
        log.warning("set_my_commands failed: %s", e)


async def start_web_server():
    """Render free Web Service ke liye chhota health server (PORT par)."""
    port = int(os.getenv("PORT", "0") or 0)
    if not port:
        return None

    async def alive(_request):
        return web.Response(text="Bot is running")

    app = web.Application()
    app.router.add_get("/", alive)
    app.router.add_get("/health", alive)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("Health server listening on port %s", port)
    return runner


async def main():
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp  = Dispatcher()
    dp.include_router(router)
    await bot.delete_webhook(drop_pending_updates=True)
    me = await bot.get_me()
    await set_commands(bot)
    log.info("Started @%s with Auto-Restart System", me.username)
    runner = await start_web_server()
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    while True:
        try:
            asyncio.run(main())
        except Exception as e:
            log.error(f"Bot crashed with error: {e}. Auto-restarting in 3 seconds...")
            import time
            time.sleep(3)
