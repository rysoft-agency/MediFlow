"""Bot: administrator va shifokor uchun bemorlar, shifokorlar, hisobot, tarix."""
from datetime import timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from . import config, services
from .auth import User
from .botui import (BTN_AUDIT, BTN_DOCTORS, BTN_MY_PATIENTS, BTN_NEW, BTN_PATIENTS, BTN_REPORT, CANCEL, DAYS,
                    HOME, ICON, TEXT_INPUT, RoleFilter, deny, edit, fmt_dt, kb, menu_for, parse_date, session)
from .models import Appointment, AuditLog, Doctor, Patient, Vacation
from .services import ClinicError

router = Router()
router.message.filter(F.chat.type == "private")


class Find(StatesGroup):
    query = State()


class NewPatient(StatesGroup):
    name = State()
    phone = State()
    note = State()
    consent = State()


class NewDoctor(StatesGroup):
    name = State()
    specialty = State()
    hours = State()
    slot = State()
    days = State()
    tg = State()


class VacForm(StatesGroup):
    dates = State()


# ---------- bemorlar ----------
def patients_view(db, me: User, q: str, page: int):
    rows, more = services.find_patients(db, q, me.doctor_id if me.role == "doctor" else None, page)
    buttons = [[(f"{p.name} · {p.phone}", f"pt:v:{p.id}")] for p in rows]
    nav = []
    if page > 0:
        nav.append(("⬅️", f"pt:l:{page - 1}"))
    if more:
        nav.append(("➡️", f"pt:l:{page + 1}"))
    tools = [("🔎 Qidirish", "pt:f")]
    if me.role == "admin":
        tools.append(("➕ Yangi bemor", "pt:new"))
    head = "👤 Bemorlar" + (f" (qidiruv: {q})" if q else "")
    return head if rows else head + "\nHech narsa topilmadi.", kb(*buttons, nav, tools, HOME)


@router.message(F.text.in_({BTN_PATIENTS, BTN_MY_PATIENTS}), RoleFilter("admin", "doctor"))
async def patients_menu(message: Message, state: FSMContext, me: User):
    await state.clear()
    await state.update_data(q="")
    with session() as db:
        text, markup = patients_view(db, me, "", 0)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("pt:l:"), RoleFilter("admin", "doctor"))
async def patients_page(cb: CallbackQuery, state: FSMContext, me: User):
    q = (await state.get_data()).get("q", "")
    with session() as db:
        text, markup = patients_view(db, me, q, int(cb.data.split(":")[2]))
    await edit(cb, text, markup)
    await cb.answer()


@router.callback_query(F.data == "pt:f", RoleFilter("admin", "doctor"))
async def find_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Find.query)
    await state.update_data(purpose="list")
    await cb.message.answer("Ism yoki telefon raqamini yozing:", reply_markup=kb(CANCEL))
    await cb.answer()


@router.message(F.text == BTN_NEW, RoleFilter("admin"))
async def new_appt(message: Message, state: FSMContext):
    await state.set_state(Find.query)
    await state.update_data(purpose="book")
    await message.answer("Qaysi bemorga qabul yoziladi? Ism yoki telefon raqamini yozing:",
                         reply_markup=kb([("➕ Yangi bemor", "pt:new")], CANCEL))


@router.message(Find.query, TEXT_INPUT, RoleFilter("admin", "doctor"))
async def find_run(message: Message, state: FSMContext, me: User):
    data = await state.get_data()
    q = message.text.strip()[:100]
    purpose = data.get("purpose", "list")
    await state.clear()
    await state.update_data(q=q)
    with session() as db:
        if purpose == "book" and me.role == "admin":
            rows, _ = services.find_patients(db, q, None, 0)
            buttons = [[(f"{p.name} · {p.phone}", f"bk:s:{p.id}")] for p in rows]
            text = "Bemorni tanlang:" if rows else "Bemor topilmadi."
            return await message.answer(text, reply_markup=kb(*buttons, [("➕ Yangi bemor", "pt:new")], HOME))
        text, markup = patients_view(db, me, q, 0)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("pt:v:"), RoleFilter("admin", "doctor"))
async def patient_card(cb: CallbackQuery, me: User):
    pid = int(cb.data.split(":")[2])
    with session() as db:
        p = db.get(Patient, pid)
        if p is None:
            return await cb.answer("Topilmadi", show_alert=True)
        query = select(Appointment).where(Appointment.patient_id == pid)
        if me.role == "doctor":
            if not db.scalar(select(Appointment.id).where(Appointment.patient_id == pid,
                                                           Appointment.doctor_id == me.doctor_id).limit(1)):
                return await deny(cb)
            query = query.where(Appointment.doctor_id == me.doctor_id)
        last = db.scalars(query.order_by(Appointment.start_at.desc()).limit(5)).all()
        lines = [f"👤 {p.name}", f"📞 {p.phone}"]
        if p.birth_date:
            lines.append(f"🎂 {p.birth_date:%d.%m.%Y}")
        if p.note and p.consent:
            lines.append(f"📝 {p.note}")
        lines.append("🔗 Telegramga ulangan" if p.telegram_id else "🔗 Telegramga ulanmagan")
        if last:
            lines.append("\nOxirgi qabullar:")
            lines += [f"{ICON[a.status]} {fmt_dt(a.start_at)}" for a in last]
        rows = [[("➕ Qabulga yozish", f"bk:s:{pid}")]] if me.role == "admin" else []
    await edit(cb, "\n".join(lines), kb(*rows, [("⬅️ Ro'yxat", "pt:l:0")], HOME))
    await cb.answer()


# ---------- yangi bemor ----------
@router.callback_query(F.data == "pt:new", RoleFilter("admin"))
async def np_start(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(NewPatient.name)
    await cb.message.answer("Bemorning ism-familiyasi:", reply_markup=kb(CANCEL))
    await cb.answer()


@router.message(NewPatient.name, TEXT_INPUT, RoleFilter("admin"))
async def np_name(message: Message, state: FSMContext):
    name = " ".join(message.text.split())
    if not 2 <= len(name) <= 80:
        return await message.answer("Ism 2–80 belgi bo'lsin. Qayta yozing:")
    await state.update_data(name=name)
    await state.set_state(NewPatient.phone)
    await message.answer("Telefon raqami (masalan +998901234567):", reply_markup=kb(CANCEL))


@router.message(NewPatient.phone, TEXT_INPUT, RoleFilter("admin"))
async def np_phone(message: Message, state: FSMContext):
    try:
        phone = services.normalize_phone(message.text)
    except ClinicError as error:
        return await message.answer(f"{error}. Qayta yozing:")
    await state.update_data(phone=phone)
    await state.set_state(NewPatient.note)
    await message.answer("Tibbiy izoh (ixtiyoriy). Izoh yo'q bo'lsa «Yo'q» ni bosing.\n"
                         "Izoh faqat bemor roziligi bilan saqlanadi.",
                         reply_markup=kb([("Yo'q", "np:skip")], CANCEL))


async def np_save(target: Message, state: FSMContext, actor: int, consent: bool):
    data = await state.get_data()
    await state.clear()
    with session() as db:
        try:
            p = services.save_patient(db, actor, {"name": data["name"], "phone": data["phone"],
                                                  "note": data.get("note", ""), "consent": consent})
        except ClinicError as error:
            return await target.answer(f"⚠️ {error}", reply_markup=kb(HOME))
        pid, name = p.id, p.name
    await target.answer(f"✅ Bemor qo'shildi: {name}", reply_markup=kb([("➕ Qabulga yozish", f"bk:s:{pid}")], HOME))


@router.callback_query(F.data == "np:skip", NewPatient.note, RoleFilter("admin"))
async def np_skip(cb: CallbackQuery, state: FSMContext, me: User):
    await state.update_data(note="")
    await np_save(cb.message, state, me.id, consent=False)
    await cb.answer()


@router.message(NewPatient.note, TEXT_INPUT, RoleFilter("admin"))
async def np_note(message: Message, state: FSMContext):
    await state.update_data(note=message.text.strip()[:500])
    await state.set_state(NewPatient.consent)
    await message.answer("Bemor tibbiy izohni saqlashga rozimi?",
                         reply_markup=kb([("✅ Ha, rozi", "np:yes")], [("Yo'q, izohsiz saqlash", "np:no")], CANCEL))


@router.callback_query(F.data.in_({"np:yes", "np:no"}), NewPatient.consent, RoleFilter("admin"))
async def np_consent(cb: CallbackQuery, state: FSMContext, me: User):
    if cb.data == "np:no":
        await state.update_data(note="")
    await np_save(cb.message, state, me.id, consent=cb.data == "np:yes")
    await cb.answer()


# ---------- shifokorlar ----------
@router.message(F.text == BTN_DOCTORS, RoleFilter("admin"))
async def doctors_menu(message: Message, state: FSMContext):
    await state.clear()
    with session() as db:
        text, markup = doctors_view(db)
    await message.answer(text, reply_markup=markup)


def doctors_view(db):
    doctors = db.scalars(select(Doctor).order_by(Doctor.active.desc(), Doctor.name)).all()
    rows = [[(("" if d.active else "⛔ ") + f"{d.name} · {d.specialty}", f"dr:v:{d.id}")] for d in doctors]
    return "🩺 Shifokorlar", kb(*rows, [("➕ Yangi shifokor", "dr:new")], HOME)


def doctor_card(db, d: Doctor):
    days = ", ".join(DAYS[int(i)] for i in d.work_days)
    vacations = db.scalars(select(Vacation).where(Vacation.doctor_id == d.id, Vacation.end_date >= config.now().date())
                           .order_by(Vacation.start_date)).all()
    lines = [f"👨‍⚕️ {d.name}", f"🩺 {d.specialty}", f"🕘 {d.work_start}–{d.work_end}, har {d.slot_minutes} daqiqa",
             f"📆 {days}", "Telegram: " + (str(d.telegram_id) if d.telegram_id else "ulanmagan"),
             "Holat: " + ("faol" if d.active else "nofaol")]
    if vacations:
        lines.append("🏖 Ta'tillar: " + "; ".join(f"{v.start_date:%d.%m}–{v.end_date:%d.%m}" for v in vacations))
    markup = kb([("⛔ Nofaol qilish" if d.active else "✅ Faollashtirish", f"dr:tg:{d.id}")],
                [("🏖 Ta'til qo'shish", f"dr:vac:{d.id}")], [("⬅️ Ro'yxat", "dr:l")], HOME)
    return "\n".join(lines), markup


@router.callback_query(F.data == "dr:l", RoleFilter("admin"))
async def dr_list(cb: CallbackQuery):
    with session() as db:
        text, markup = doctors_view(db)
    await edit(cb, text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("dr:v:"), RoleFilter("admin"))
async def dr_view(cb: CallbackQuery):
    with session() as db:
        d = db.get(Doctor, int(cb.data.split(":")[2]))
        if d is None:
            return await cb.answer("Topilmadi", show_alert=True)
        text, markup = doctor_card(db, d)
    await edit(cb, text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("dr:tg:"), RoleFilter("admin"))
async def dr_toggle(cb: CallbackQuery, me: User):
    with session() as db:
        d = db.get(Doctor, int(cb.data.split(":")[2]))
        if d is None:
            return await cb.answer("Topilmadi", show_alert=True)
        data = {"name": d.name, "specialty": d.specialty, "telegram_id": d.telegram_id, "work_start": d.work_start,
                "work_end": d.work_end, "slot_minutes": d.slot_minutes, "work_days": d.work_days,
                "active": not d.active}
        try:
            services.save_doctor(db, me.id, data, d.id)
        except ClinicError as error:
            return await cb.answer(str(error), show_alert=True)
        db.refresh(d)
        text, markup = doctor_card(db, d)
    await edit(cb, text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("dr:vac:"), RoleFilter("admin"))
async def vac_start(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(VacForm.dates)
    await state.update_data(doctor_id=int(cb.data.split(":")[2]))
    await cb.message.answer("Ta'til sanalari: 25.12.2026 - 31.12.2026\n(bir kun bo'lsa faqat bitta sana)",
                            reply_markup=kb(CANCEL))
    await cb.answer()


@router.message(VacForm.dates, TEXT_INPUT, RoleFilter("admin"))
async def vac_dates(message: Message, state: FSMContext, me: User):
    parts = [p for p in message.text.replace("—", "-").replace("–", "-").split("-") if p.strip()]
    start = parse_date(parts[0]) if parts else None
    end = parse_date(parts[1]) if len(parts) > 1 else start
    if start is None or end is None:
        return await message.answer("Sana formati: 25.12.2026 - 31.12.2026. Qayta yozing:")
    doctor_id = (await state.get_data())["doctor_id"]
    with session() as db:
        try:
            services.add_vacation(db, me.id, doctor_id, start, end)
        except ClinicError as error:
            return await message.answer(f"⚠️ {error}\nBoshqa sanalarni yozing yoki bekor qiling:", reply_markup=kb(CANCEL))
    await state.clear()
    await message.answer("✅ Ta'til qo'shildi.", reply_markup=kb([("⬅️ Shifokor", f"dr:v:{doctor_id}")], HOME))


# ---------- yangi shifokor ----------
@router.callback_query(F.data == "dr:new", RoleFilter("admin"))
async def nd_start(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(NewDoctor.name)
    await cb.message.answer("Shifokorning ism-familiyasi:", reply_markup=kb(CANCEL))
    await cb.answer()


@router.message(NewDoctor.name, TEXT_INPUT, RoleFilter("admin"))
async def nd_name(message: Message, state: FSMContext):
    name = " ".join(message.text.split())
    if not 2 <= len(name) <= 80:
        return await message.answer("Ism 2–80 belgi bo'lsin:")
    await state.update_data(name=name)
    await state.set_state(NewDoctor.specialty)
    await message.answer("Mutaxassisligi (masalan: Terapevt):", reply_markup=kb(CANCEL))


@router.message(NewDoctor.specialty, TEXT_INPUT, RoleFilter("admin"))
async def nd_spec(message: Message, state: FSMContext):
    spec = " ".join(message.text.split())
    if not 2 <= len(spec) <= 60:
        return await message.answer("Mutaxassislik 2–60 belgi bo'lsin:")
    await state.update_data(specialty=spec)
    await state.set_state(NewDoctor.hours)
    await message.answer("Ish vaqti, masalan: 09:00-17:00", reply_markup=kb(CANCEL))


def parse_hours(text: str):
    from datetime import datetime
    try:
        a, b = text.replace(" ", "").split("-")
        a, b = datetime.strptime(a, "%H:%M"), datetime.strptime(b, "%H:%M")
    except ValueError:
        return None
    return (a.strftime("%H:%M"), b.strftime("%H:%M")) if a < b else None


@router.message(NewDoctor.hours, TEXT_INPUT, RoleFilter("admin"))
async def nd_hours(message: Message, state: FSMContext):
    hours = parse_hours(message.text)
    if hours is None:
        return await message.answer("Format: 09:00-17:00 (tugash boshlanishdan keyin). Qayta yozing:")
    await state.update_data(work_start=hours[0], work_end=hours[1])
    await state.set_state(NewDoctor.slot)
    await message.answer("Bitta qabul necha daqiqa?",
                         reply_markup=kb([(f"{m}", f"nd:s:{m}") for m in (15, 20, 30, 45, 60)], CANCEL))


def days_markup(chosen: str):
    row = [(("✅ " if str(i) in chosen else "") + DAYS[i], f"nd:d:{i}") for i in range(7)]
    return kb(row[:4], row[4:], [("Davom etish ➡️", "nd:go")], CANCEL)


@router.callback_query(F.data.startswith("nd:s:"), NewDoctor.slot, RoleFilter("admin"))
async def nd_slot(cb: CallbackQuery, state: FSMContext):
    await state.update_data(slot_minutes=int(cb.data.split(":")[2]), days="012345")
    await state.set_state(NewDoctor.days)
    await cb.message.answer("Ish kunlarini belgilang:", reply_markup=days_markup("012345"))
    await cb.answer()


@router.callback_query(F.data.startswith("nd:d:"), NewDoctor.days, RoleFilter("admin"))
async def nd_day(cb: CallbackQuery, state: FSMContext):
    i = cb.data.split(":")[2]
    chosen = set((await state.get_data())["days"])
    chosen ^= {i}
    days = "".join(sorted(chosen))
    await state.update_data(days=days)
    await edit(cb, "Ish kunlarini belgilang:", days_markup(days))
    await cb.answer()


@router.callback_query(F.data == "nd:go", NewDoctor.days, RoleFilter("admin"))
async def nd_days_done(cb: CallbackQuery, state: FSMContext):
    if not (await state.get_data())["days"]:
        return await cb.answer("Kamida bitta kun tanlang", show_alert=True)
    await state.set_state(NewDoctor.tg)
    await cb.message.answer("Shifokorning Telegram ID raqami (u botdan /id yuborib bilib oladi).\n"
                            "Hozir bilmasangiz «Keyinroq» ni bosing.",
                            reply_markup=kb([("Keyinroq", "nd:skip")], CANCEL))
    await cb.answer()


async def nd_save(target: Message, state: FSMContext, actor: int, tg: int | None):
    data = await state.get_data()
    await state.clear()
    with session() as db:
        try:
            d = services.save_doctor(db, actor, {
                "name": data["name"], "specialty": data["specialty"], "telegram_id": tg,
                "work_start": data["work_start"], "work_end": data["work_end"],
                "slot_minutes": data["slot_minutes"], "work_days": data["days"], "active": True})
        except ClinicError as error:
            return await target.answer(f"⚠️ {error}", reply_markup=kb(HOME))
        text, markup = doctor_card(db, d)
    await target.answer("✅ Shifokor qo'shildi\n\n" + text, reply_markup=markup)


@router.callback_query(F.data == "nd:skip", NewDoctor.tg, RoleFilter("admin"))
async def nd_skip(cb: CallbackQuery, state: FSMContext, me: User):
    await nd_save(cb.message, state, me.id, None)
    await cb.answer()


@router.message(NewDoctor.tg, TEXT_INPUT, RoleFilter("admin"))
async def nd_tg(message: Message, state: FSMContext, me: User):
    text = message.text.strip()
    if not text.isdigit() or not 0 < int(text) < 2 ** 53:
        return await message.answer("Faqat raqam yozing yoki «Keyinroq» ni bosing:")
    await nd_save(message, state, me.id, int(text))


# ---------- hisobot va tarix ----------
@router.message(F.text == BTN_REPORT, RoleFilter("admin"))
async def report_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("📊 Qaysi davr uchun hisobot?",
                         reply_markup=kb([("Bugun", "rp:t"), ("7 kun", "rp:w"), ("30 kun", "rp:m")], HOME))


@router.callback_query(F.data.startswith("rp:"), RoleFilter("admin"))
async def report_show(cb: CallbackQuery):
    kind = cb.data.split(":")[1]
    today = config.now().date()
    days, label = {"t": (0, "Bugun"), "w": (6, "Oxirgi 7 kun"), "m": (29, "Oxirgi 30 kun")}.get(kind, (0, "Bugun"))
    with session() as db:
        r = services.report(db, today - timedelta(days=days), today)
    s = r["by_status"]
    lines = [f"📊 {label}", f"⏳ Kutilmoqda: {s.get('booked', 0)}", f"✅ Yakunlangan: {s.get('done', 0)}",
             f"❌ Bekor qilingan: {s.get('cancelled', 0)}", f"🚫 Kelmagan: {s.get('no_show', 0)}",
             f"🆕 Yangi bemorlar: {r['new_patients']}"]
    if r["by_doctor"]:
        lines.append("\nShifokorlar bo'yicha:")
        lines += [f"• {d['name']}: {d['count']}" for d in r["by_doctor"]]
    await edit(cb, "\n".join(lines), kb([("Bugun", "rp:t"), ("7 kun", "rp:w"), ("30 kun", "rp:m")], HOME))
    await cb.answer()


@router.message(F.text == BTN_AUDIT, RoleFilter("admin"))
async def audit_view(message: Message, state: FSMContext):
    await state.clear()
    with session() as db:
        rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(15)).all()
        lines = [f"{r.created_at:%d.%m %H:%M} · {r.actor_id} · {r.action} {r.details}" for r in rows]
    await message.answer("📜 Oxirgi amallar:\n" + ("\n".join(lines) if lines else "Hozircha bo'sh."),
                         reply_markup=kb(HOME))