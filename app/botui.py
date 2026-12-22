"""Bot uchun umumiy yordamchilar: tugmalar, formatlash, ruxsat filtri."""
from datetime import date, datetime, timedelta

from aiogram import F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Filter
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
                           ReplyKeyboardMarkup)

from . import config
from . import db as database
from . import services
from .auth import User
from .models import Appointment

DAYS = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]
ICON = {"booked": "⏳", "done": "✅", "cancelled": "❌", "no_show": "🚫"}
STATUS = {"booked": "⏳ Kutilmoqda", "done": "✅ Yakunlandi", "cancelled": "❌ Bekor qilindi", "no_show": "🚫 Kelmadi"}

BTN_NEW = "➕ Yangi qabul"
BTN_APPTS = "📅 Qabullar"
BTN_PATIENTS = "👤 Bemorlar"
BTN_DOCTORS = "🩺 Shifokorlar"
BTN_REPORT = "📊 Hisobot"
BTN_AUDIT = "📜 Tarix"
BTN_MY_DAY = "🗓 Bugungi qabullar"
BTN_MY_PATIENTS = "👥 Bemorlarim"
BTN_BOOK = "➕ Qabulga yozilish"
BTN_MINE = "📋 Qabullarim"
BTN_DOCLIST = "👨‍⚕️ Shifokorlar"
BTN_CONTACT = "📱 Raqamimni yuborish"
ALL_BUTTONS = {BTN_NEW, BTN_APPTS, BTN_PATIENTS, BTN_DOCTORS, BTN_REPORT, BTN_AUDIT, BTN_MY_DAY,
               BTN_MY_PATIENTS, BTN_BOOK, BTN_MINE, BTN_DOCLIST, BTN_CONTACT}

# Matnli kiritish: menyu tugmalari va /buyruqlar bundan mustasno
TEXT_INPUT = F.text & ~F.text.in_(ALL_BUTTONS) & ~F.text.startswith("/")


def session():
    return database.SessionLocal()


def kb(*rows) -> InlineKeyboardMarkup:
    """Qatorlar: [(matn, callback_data), ...]. Bo'sh qatorlar tashlab yuboriladi."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows if row])


HOME = [("🏠 Menyu", "m")]
CANCEL = [("❌ Bekor qilish", "x")]


def menu_for(me: User) -> ReplyKeyboardMarkup:
    layouts = {
        "admin": [[BTN_NEW, BTN_APPTS], [BTN_PATIENTS, BTN_DOCTORS], [BTN_REPORT, BTN_AUDIT]],
        "doctor": [[BTN_MY_DAY, BTN_MY_PATIENTS]],
        "patient": [[BTN_BOOK, BTN_MINE], [BTN_DOCLIST]],
    }
    if me.role in layouts:
        rows = [[KeyboardButton(text=t) for t in row] for row in layouts[me.role]]
    else:
        rows = [[KeyboardButton(text=BTN_CONTACT, request_contact=True)], [KeyboardButton(text=BTN_DOCLIST)]]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


class RoleFilter(Filter):
    def __init__(self, *roles: str):
        self.roles = roles

    async def __call__(self, event, me: User | None = None) -> bool:
        return me is not None and me.role in self.roles


async def edit(cb: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    if cb.message is None:
        return
    try:
        await cb.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as error:
        if "not modified" in str(error):
            return
        await cb.message.answer(text, reply_markup=markup)


async def deny(cb: CallbackQuery) -> None:
    await cb.answer("Ruxsat yo'q", show_alert=True)


def fmt_dt(value: datetime) -> str:
    return f"{value:%d.%m.%Y} {value:%H:%M}"


def day_title(day: date) -> str:
    return f"{DAYS[day.weekday()]} {day:%d.%m.%Y}"


def ymd(day: date) -> str:
    return f"{day:%Y%m%d}"


def parse_ymd(text: str) -> date:
    return datetime.strptime(text, "%Y%m%d").date()


def parse_start(day_text: str, time_text: str) -> datetime:
    return datetime.strptime(day_text + time_text, "%Y%m%d%H%M")


def parse_date(text: str) -> date | None:
    try:
        return datetime.strptime(text.strip(), "%d.%m.%Y").date()
    except ValueError:
        return None


def appt_text(a: Appointment, phone: bool = True) -> str:
    who = a.patient.name + (f" · {a.patient.phone}" if phone else "")
    return f"🗓 {fmt_dt(a.start_at)}\n👨‍⚕️ {a.doctor.name} ({a.doctor.specialty})\n👤 {who}\n{STATUS[a.status]}"


def day_rows(db, doctor_id: int, offset: int, make_day, make_more, span: int = 14, horizon: int = 60):
    """Bo'sh vaqti bor kunlar tugmalari. (qatorlar, navigatsiya, kun_bormi)."""
    today = config.now().date()
    buttons = []
    for i in range(offset, min(offset + span, horizon)):
        day = today + timedelta(days=i)
        if services.free_slots(db, doctor_id, day):
            buttons.append((f"{DAYS[day.weekday()]} {day:%d.%m}", make_day(day)))
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    nav = []
    if offset > 0:
        nav.append(("⬅️ Oldingi kunlar", make_more(max(0, offset - span))))
    if offset + span < horizon:
        nav.append(("Keyingi kunlar ➡️", make_more(offset + span)))
    return rows, nav, bool(buttons)


def slot_rows(slots: list[str], make_slot):
    buttons = [(s, make_slot(s)) for s in slots]
    return [buttons[i:i + 4] for i in range(0, len(buttons), 4)]