"""Bot yadrosi: rol aniqlash, /start, ro'yxatdan o'tish, menyu. Hammasi chat ichida ishlaydi."""
import logging

from aiogram import BaseMiddleware, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo)
from sqlalchemy import select

from . import bot_admin, bot_booking, config, services
from .auth import User, resolve_role
from .botui import CANCEL, HOME, TEXT_INPUT, kb, menu_for, session
from .models import Patient
from .services import ClinicError

log = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type == "private")


class Register(StatesGroup):
    name = State()
    consent = State()


class RoleMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is not None:
            with session() as db:
                data["me"] = resolve_role(db, user.id)
        return await handler(event, data)


def app_markup(me: User) -> InlineKeyboardMarkup | None:
    # initData faqat inline web_app tugmasida keladi
    if not config.WEBAPP_URL.startswith("https://"):
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🏥  MediFlow ilovasini ochish  ➜", web_app=WebAppInfo(url=config.WEBAPP_URL))]])


WELCOME = {
    "admin": "🩺 MediFlow boshqaruv markazi\n\nKlinikaning bugungi ritmi sizning qo'lingizda.\n👇 Bo'limni tanlang.",
    "doctor": "👨‍⚕️ Xayrli ish kuni, doktor!\n\nBemorlaringiz va bugungi qabullar tayyor.\n👇 Boshlaymizmi?",
    "patient": "💙 Sizni yana ko'rganimizdan xursandmiz!\n\nSog'lig'ingizga vaqt ajratish bir necha tugma narida.\n👇 Qabulga yoziling.",
    "guest": ("💙 MediFlow'ga xush kelibsiz!\n\nNavbat kutmang, o'zingizga qulay vaqtni tanlang.\n\n"
              "1️⃣ Ro'yxatdan o'ting\n2️⃣ Shifokorni tanlang\n3️⃣ Qulay vaqtga yoziling\n\n"
              "👇 «📱 Raqamimni yuborish» orqali telefon raqamingizni tasdiqlang."),
}


async def show_menu(message: Message, me: User, text: str | None = None) -> None:
    await message.answer(text or WELCOME[me.role], reply_markup=menu_for(me))
    markup = app_markup(me)
    if markup:
        await message.answer("📲 MediFlow ilovasi: hammasi bitta joyda, qulay va tez.\n👇 Pastdagi tugmani bosing", reply_markup=markup)


@router.message(CommandStart())
@router.message(Command("menu"))
async def start(message: Message, state: FSMContext, me: User):
    await state.clear()
    await show_menu(message, me)


@router.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext, me: User):
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=menu_for(me))


@router.message(Command("id"))
async def my_id(message: Message):
    await message.answer(f"Telegram ID: {message.from_user.id}")


@router.callback_query(F.data == "m")
async def menu_cb(cb: CallbackQuery, state: FSMContext, me: User):
    await state.clear()
    if cb.message:
        await cb.message.answer("Asosiy menyu:", reply_markup=menu_for(me))
    await cb.answer()


@router.callback_query(F.data == "x")
async def cancel_cb(cb: CallbackQuery, state: FSMContext, me: User):
    await state.clear()
    if cb.message:
        await cb.message.answer("Bekor qilindi.", reply_markup=menu_for(me))
    await cb.answer()


# ---------- kontakt va ro'yxatdan o'tish ----------
@router.message(F.contact)
async def contact(message: Message, state: FSMContext, me: User):
    if message.contact.user_id != message.from_user.id:
        return await message.answer("Iltimos, tugma orqali o'z raqamingizni yuboring.")
    if me.role != "guest":
        return await message.answer("Siz allaqachon ro'yxatdasiz.", reply_markup=menu_for(me))
    try:
        phone = services.normalize_phone(message.contact.phone_number)
    except ClinicError:
        return await message.answer("Raqamni o'qib bo'lmadi.")
    with session() as db:
        found = db.scalars(select(Patient).where(Patient.phone == phone, Patient.telegram_id.is_(None))).all()
        for p in found:  # klinikada oldindan yozilgan bemor: ulaymiz
            p.telegram_id = message.from_user.id
        if found:
            db.commit()
            me2 = resolve_role(db, message.from_user.id)
            return await show_menu(message, me2, "✅ Raqamingiz tasdiqlandi. Menyudan foydalaning.")
    await state.set_state(Register.name)
    await state.update_data(phone=phone)
    await message.answer("Ro'yxatdan o'tamiz. Ism-familiyangizni yozing:", reply_markup=kb(CANCEL))


@router.message(Register.name, TEXT_INPUT)
async def reg_name(message: Message, state: FSMContext, me: User):
    if me.role != "guest":
        await state.clear()
        return await show_menu(message, me)
    name = " ".join(message.text.split())
    if not 2 <= len(name) <= 80:
        return await message.answer("Ism 2–80 belgidan iborat bo'lsin. Qayta yozing:")
    await state.update_data(name=name)
    await state.set_state(Register.consent)
    await message.answer(
        f"{name}\nMa'lumotlaringiz (ism, telefon) faqat qabulni tashkil qilish uchun saqlanadi. Rozimisiz?",
        reply_markup=kb([("✅ Roziman", "rg:yes")], CANCEL))


@router.callback_query(F.data == "rg:yes", Register.consent)
async def reg_done(cb: CallbackQuery, state: FSMContext, me: User):
    if me.role != "guest":
        await state.clear()
        return await cb.answer("Siz allaqachon ro'yxatdasiz. /menu", show_alert=True)
    data = await state.get_data()
    await state.clear()
    with session() as db:
        try:
            p = services.save_patient(db, cb.from_user.id,
                                      {"name": data["name"], "phone": data["phone"], "consent": True})
        except ClinicError:
            # Shu ism+raqam bor, lekin boshqa akkauntga ulangan bo'lishi mumkin
            p = db.scalar(select(Patient).where(Patient.phone == data["phone"],
                                                Patient.name_key == data["name"].casefold()))
            if p is None or p.telegram_id not in (None, cb.from_user.id):
                return await cb.message.answer("Ro'yxatdan o'tib bo'lmadi. Klinika administratoriga murojaat qiling.")
        p.telegram_id = cb.from_user.id
        db.commit()
        me = resolve_role(db, cb.from_user.id)
    await cb.message.answer("✅ Ro'yxatdan o'tdingiz!", reply_markup=menu_for(me))
    await cb.answer()


# ---------- eskirgan tugmalar uchun ----------
@router.callback_query()
async def stale(cb: CallbackQuery):
    await cb.answer("Bu tugma eskirgan. /menu ni bosing.", show_alert=True)


def make_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp.update.outer_middleware(RoleMiddleware())
    dp.include_router(bot_admin.router)
    dp.include_router(bot_booking.router)
    dp.include_router(router)
    return dp