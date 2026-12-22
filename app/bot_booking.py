"""Bot: qabulga yozilish, ko'chirish, bekor qilish, qabullar ro'yxati."""
from datetime import timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from . import config, notify, services
from .auth import User
from .botui import (BTN_APPTS, BTN_BOOK, BTN_DOCLIST, BTN_MINE, BTN_MY_DAY, DAYS, HOME, ICON, RoleFilter,
                    appt_text, day_rows, day_title, deny, edit, fmt_dt, kb, parse_start, parse_ymd, session,
                    slot_rows, ymd)
from .models import Appointment, Doctor, Patient
from .services import ClinicError

router = Router()
router.message.filter(F.chat.type == "private")

BOOKERS = ("admin", "patient")


def load(query):
    return query.options(joinedload(Appointment.doctor), joinedload(Appointment.patient))


def can_book_for(db, me: User, pid: int) -> bool:
    if me.role == "patient":
        return pid in me.patient_ids
    return me.role == "admin" and db.get(Patient, pid) is not None


def can_touch(me: User, a: Appointment | None) -> bool:
    if a is None:
        return False
    return me.role == "admin" or (me.role == "patient" and a.patient_id in me.patient_ids)


# ---------- shifokorlar ro'yxati (hamma uchun) ----------
@router.message(F.text == BTN_DOCLIST)
async def doctor_list(message: Message):
    with session() as db:
        doctors = db.scalars(select(Doctor).where(Doctor.active.is_(True)).order_by(Doctor.specialty, Doctor.name)).all()
        blocks = []
        for d in doctors:
            days = ", ".join(DAYS[int(i)] for i in d.work_days)
            free = services.next_free(db, d.id)
            line = f"👨‍⚕️ {d.name}\n🩺 {d.specialty}\n🕘 {d.work_start}–{d.work_end} · {days}"
            if free:
                line += f"\n🟢 Eng yaqin bo'sh vaqt: {free[8:10]}.{free[5:7]} {free[11:]}"
            blocks.append(line)
    await message.answer("\n\n".join(blocks) if blocks else "Hozircha shifokorlar ro'yxati bo'sh.")


# ---------- qabulga yozilish (bemor va administrator) ----------
def spec_list(db) -> list[str]:
    return sorted(set(db.scalars(select(Doctor.specialty).where(Doctor.active.is_(True)))))


def start_view(db, pid: int):
    patient = db.get(Patient, pid)
    head = f"👤 {patient.name}\n"
    specs = spec_list(db)
    if not specs:
        return head + "Hozircha shifokorlar yo'q.", kb(HOME)
    if len(specs) == 1:
        return doctors_view(db, pid, 0, back=False)
    rows = []
    for i, spec in enumerate(specs):
        count = db.scalar(select(func.count()).select_from(Doctor).where(
            Doctor.active.is_(True), Doctor.specialty == spec))
        rows.append([(f"{spec} ({count})", f"bk:c:{pid}:{i}")])
    return head + "Mutaxassislikni tanlang:", kb(*rows, HOME)


def doctors_view(db, pid: int, idx: int, back: bool = True):
    specs = spec_list(db)
    if idx >= len(specs):
        return start_view(db, pid)
    doctors = db.scalars(select(Doctor).where(Doctor.active.is_(True), Doctor.specialty == specs[idx])
                         .order_by(Doctor.name)).all()
    rows = [[(d.name, f"bk:d:{pid}:{d.id}:0")] for d in doctors]
    nav = [("⬅️ Mutaxassisliklar", f"bk:s:{pid}")] if back and len(specs) > 1 else []
    return f"🩺 {specs[idx]}\nShifokorni tanlang:", kb(*rows, nav, HOME)


@router.message(F.text == BTN_BOOK, RoleFilter("patient"))
async def book_menu(message: Message, state: FSMContext, me: User):
    await state.clear()
    with session() as db:
        if len(me.patient_ids) == 1:
            text, markup = start_view(db, me.patient_ids[0])
        else:
            people = db.scalars(select(Patient).where(Patient.id.in_(me.patient_ids)).order_by(Patient.name_key)).all()
            text = "Kim uchun qabulga yozilasiz?"
            markup = kb(*[[(p.name, f"bk:s:{p.id}")] for p in people], HOME)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("bk:"), RoleFilter(*BOOKERS))
async def booking_flow(cb: CallbackQuery, me: User):
    parts = cb.data.split(":")
    step, pid = parts[1], int(parts[2])
    with session() as db:
        if not can_book_for(db, me, pid):
            return await deny(cb)
        if step == "s":
            text, markup = start_view(db, pid)
        elif step == "c":
            text, markup = doctors_view(db, pid, int(parts[3]))
        else:
            doctor = db.get(Doctor, int(parts[3]))
            if doctor is None or not doctor.active:
                return await cb.answer("Shifokor topilmadi", show_alert=True)
            head = f"👨‍⚕️ {doctor.name} ({doctor.specialty})\n"
            if step == "d":
                rows, nav, found = day_rows(db, doctor.id, int(parts[4]),
                                            lambda d: f"bk:y:{pid}:{doctor.id}:{ymd(d)}",
                                            lambda o: f"bk:d:{pid}:{doctor.id}:{o}")
                text = head + ("Kunni tanlang:" if found else "Bu oraliqda bo'sh kun yo'q.")
                markup = kb(*rows, nav, [("⬅️ Orqaga", f"bk:s:{pid}")], HOME)
            elif step == "y":
                day = parse_ymd(parts[4])
                slots = services.free_slots(db, doctor.id, day)
                rows = slot_rows(slots, lambda s: f"bk:t:{pid}:{doctor.id}:{ymd(day)}:{s.replace(':', '')}")
                text = head + f"📅 {day_title(day)}\n" + ("Vaqtni tanlang:" if slots else "Bu kunda bo'sh vaqt qolmadi.")
                markup = kb(*rows, [("⬅️ Kunlar", f"bk:d:{pid}:{doctor.id}:0")], HOME)
            elif step == "t":
                start = parse_start(parts[4], parts[5])
                patient = db.get(Patient, pid)
                text = (f"Qabulni tasdiqlaysizmi?\n\n👤 {patient.name}\n{head}🗓 {fmt_dt(start)}")
                markup = kb([("✅ Tasdiqlash", f"bk:ok:{pid}:{doctor.id}:{parts[4]}:{parts[5]}")],
                            [("⬅️ Boshqa vaqt", f"bk:y:{pid}:{doctor.id}:{parts[4]}")], HOME)
            elif step == "ok":
                start = parse_start(parts[4], parts[5])
                try:
                    item = services.book(db, me.id, doctor.id, pid, start,
                                         limit=config.MAX_ACTIVE_PER_PATIENT if me.role == "patient" else None)
                except ClinicError as error:
                    await edit(cb, f"⚠️ {error}", kb([("⬅️ Boshqa vaqt", f"bk:y:{pid}:{doctor.id}:{parts[4]}")], HOME))
                    return await cb.answer()
                await edit(cb, "✅ Qabul yozildi\n\n" + appt_text(item), kb(HOME))
                await notify.send_event("new", item, me.id, by_patient=me.role == "patient")
                return await cb.answer()
            else:
                return await cb.answer()
    await edit(cb, text, markup)
    await cb.answer()


# ---------- qabulni ko'chirish (administrator va bemor) ----------
@router.callback_query(F.data.startswith("mv:"), RoleFilter(*BOOKERS))
async def move_flow(cb: CallbackQuery, me: User):
    parts = cb.data.split(":")
    step, aid = parts[1], int(parts[2])
    with session() as db:
        a = db.scalar(load(select(Appointment).where(Appointment.id == aid)))
        if not can_touch(me, a):
            return await deny(cb)
        if a.status != "booked" or a.start_at <= config.now():
            return await cb.answer("Bu qabulni ko'chirib bo'lmaydi", show_alert=True)
        head = f"👤 {a.patient.name}\n👨‍⚕️ {a.doctor.name} ({a.doctor.specialty})\nHozirgi vaqt: {fmt_dt(a.start_at)}\n"
        back = [("⬅️ Bekor qilish", "mv:no:%d" % aid)]
        if step == "no":
            return await edit(cb, "Ko'chirish bekor qilindi.", kb(HOME)) or await cb.answer()
        if step == "d":
            rows, nav, found = day_rows(db, a.doctor_id, int(parts[3]), lambda d: f"mv:y:{aid}:{ymd(d)}",
                                        lambda o: f"mv:d:{aid}:{o}")
            text = head + ("Yangi kunni tanlang:" if found else "Bu oraliqda bo'sh kun yo'q.")
            markup = kb(*rows, nav, back)
        elif step == "y":
            day = parse_ymd(parts[3])
            slots = services.free_slots(db, a.doctor_id, day)
            rows = slot_rows(slots, lambda s: f"mv:t:{aid}:{ymd(day)}:{s.replace(':', '')}")
            text = head + f"📅 {day_title(day)}\n" + ("Yangi vaqtni tanlang:" if slots else "Bu kunda bo'sh vaqt qolmadi.")
            markup = kb(*rows, [("⬅️ Kunlar", f"mv:d:{aid}:0")], back)
        elif step == "t":
            start = parse_start(parts[3], parts[4])
            text = head + f"Yangi vaqt: {fmt_dt(start)}\nKo'chirilsinmi?"
            markup = kb([("✅ Ko'chirish", f"mv:ok:{aid}:{parts[3]}:{parts[4]}")],
                        [("⬅️ Boshqa vaqt", f"mv:y:{aid}:{parts[3]}")], back)
        elif step == "ok":
            old = a.start_at
            try:
                item = services.move(db, me.id, aid, parse_start(parts[3], parts[4]))
            except ClinicError as error:
                await edit(cb, f"⚠️ {error}", kb([("⬅️ Boshqa vaqt", f"mv:y:{aid}:{parts[3]}")], HOME))
                return await cb.answer()
            await edit(cb, "✅ Qabul ko'chirildi\n\n" + appt_text(item), kb(HOME))
            await notify.send_event("moved", item, me.id, by_patient=me.role == "patient", old=old)
            return await cb.answer()
        else:
            return await cb.answer()
    await edit(cb, text, markup)
    await cb.answer()


# ---------- bemorning o'z qabullari ----------
def mine_view(db, me: User, note: str = ""):
    now = config.now()
    items = db.scalars(load(select(Appointment)).where(Appointment.patient_id.in_(me.patient_ids))
                       .order_by(Appointment.start_at.desc()).limit(30)).all()
    upcoming = sorted((a for a in items if a.status == "booked" and a.start_at > now), key=lambda a: a.start_at)
    past = [a for a in items if a not in upcoming][:5]
    lines = [note] if note else []
    lines.append("📋 Kelgusi qabullar:" if upcoming else "Kelgusi qabul yo'q.")
    lines += [f"• {fmt_dt(a.start_at)} · {a.doctor.name} ({a.doctor.specialty})" for a in upcoming]
    if past:
        lines.append("\nOxirgi qabullar:")
        lines += [f"{ICON[a.status]} {fmt_dt(a.start_at)} · {a.doctor.name}" for a in past]
    rows = []
    for a in upcoming:
        stamp = f"{a.start_at:%d.%m %H:%M}"
        rows.append([(f"🔁 Ko'chirish: {stamp}", f"mv:d:{a.id}:0")])
        rows.append([(f"❌ Bekor qilish: {stamp}", f"pc:{a.id}")])
    return "\n".join(lines), kb(*rows, HOME)


@router.message(F.text == BTN_MINE, RoleFilter("patient"))
async def mine(message: Message, state: FSMContext, me: User):
    await state.clear()
    with session() as db:
        text, markup = mine_view(db, me)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("pc"), RoleFilter("patient"))
async def patient_cancel(cb: CallbackQuery, me: User):
    step, _, rest = cb.data.partition(":")
    with session() as db:
        if step == "pl":
            text, markup = mine_view(db, me)
            await edit(cb, text, markup)
            return await cb.answer()
        a = db.scalar(load(select(Appointment).where(Appointment.id == int(rest))))
        if not can_touch(me, a):
            return await deny(cb)
        if step == "pc":
            if a.status != "booked" or a.start_at <= config.now():
                return await cb.answer("Bu qabulni bekor qilib bo'lmaydi", show_alert=True)
            await edit(cb, "Qabul bekor qilinsinmi?\n\n" + appt_text(a, phone=False),
                       kb([("✅ Ha, bekor qilish", f"pcok:{a.id}")], [("⬅️ Yo'q", "pl")]))
        elif step == "pcok":
            try:
                if a.start_at <= config.now():
                    raise ClinicError("O'tgan qabulni bekor qilib bo'lmaydi")
                services.set_status(db, me.id, a.id, "cancelled")
            except ClinicError as error:
                text, markup = mine_view(db, me, f"⚠️ {error}")
                await edit(cb, text, markup)
                return await cb.answer()
            db.refresh(a)
            text, markup = mine_view(db, me, "✅ Qabul bekor qilindi")
            await edit(cb, text, markup)
            await notify.send_event("cancelled", a, me.id, by_patient=True)
    await cb.answer()


# ---------- administrator va shifokor: kunlik ro'yxat va qabul kartasi ----------
def day_view(db, me: User, day):
    low = services.datetime.combine(day, services.time.min)
    query = load(select(Appointment)).where(Appointment.start_at >= low, Appointment.start_at < low + timedelta(days=1))
    if me.role == "doctor":
        query = query.where(Appointment.doctor_id == me.doctor_id)
    items = db.scalars(query.order_by(Appointment.start_at)).all()
    rows = []
    for a in items[:40]:
        label = f"{a.start_at:%H:%M} {ICON[a.status]} {a.patient.name[:20]}"
        if me.role == "admin":
            label += f" · {a.doctor.name.split()[0]}"
        rows.append([(label, f"ac:v:{a.id}")])
    today = config.now().date()
    nav = [("⬅️", f"ap:{ymd(day - timedelta(days=1))}"), ("📅 Bugun", f"ap:{ymd(today)}"),
           ("➡️", f"ap:{ymd(day + timedelta(days=1))}")]
    live = sum(1 for a in items if a.status != "cancelled")
    text = f"📅 {day_title(day)}\n" + (f"Qabullar: {live} ta" if items else "Qabullar yo'q.")
    return text, kb(*rows, nav, HOME)


@router.message(F.text.in_({BTN_APPTS, BTN_MY_DAY}), RoleFilter("admin", "doctor"))
async def appts_menu(message: Message, state: FSMContext, me: User):
    await state.clear()
    with session() as db:
        text, markup = day_view(db, me, config.now().date())
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("ap:"), RoleFilter("admin", "doctor"))
async def appts_day(cb: CallbackQuery, me: User):
    with session() as db:
        text, markup = day_view(db, me, parse_ymd(cb.data.split(":")[1]))
    await edit(cb, text, markup)
    await cb.answer()


def card_view(me: User, a: Appointment):
    rows = []
    if a.status == "booked":
        if a.start_at <= config.now():
            rows.append([("✅ Yakunlandi", f"ac:st:{a.id}:done"), ("🚫 Kelmadi", f"ac:st:{a.id}:no_show")])
        if me.role == "admin":
            rows.append([("🔁 Ko'chirish", f"mv:d:{a.id}:0"), ("❌ Bekor qilish", f"ac:cx:{a.id}")])
    rows.append([("⬅️ Ro'yxat", f"ap:{ymd(a.start_at.date())}")])
    return appt_text(a), kb(*rows, HOME)


@router.callback_query(F.data.startswith("ac:"), RoleFilter("admin", "doctor"))
async def appt_card(cb: CallbackQuery, me: User):
    parts = cb.data.split(":")
    step, aid = parts[1], int(parts[2])
    with session() as db:
        a = db.scalar(load(select(Appointment).where(Appointment.id == aid)))
        if a is None or (me.role == "doctor" and a.doctor_id != me.doctor_id):
            return await deny(cb)
        if step == "st":
            try:
                services.set_status(db, me.id, aid, parts[3])
            except ClinicError as error:
                return await cb.answer(str(error), show_alert=True)
            db.refresh(a)
        elif step == "cx":
            if me.role != "admin":
                return await deny(cb)
            return await edit(cb, "Qabul bekor qilinsinmi?\n\n" + appt_text(a),
                              kb([("✅ Ha, bekor qilish", f"ac:cxok:{aid}")], [("⬅️ Yo'q", f"ac:v:{aid}")])) or await cb.answer()
        elif step == "cxok":
            if me.role != "admin":
                return await deny(cb)
            try:
                services.set_status(db, me.id, aid, "cancelled")
            except ClinicError as error:
                return await cb.answer(str(error), show_alert=True)
            db.refresh(a)
            await notify.send_event("cancelled", a, me.id, by_patient=False)
        text, markup = card_view(me, a)
    await edit(cb, text, markup)
    await cb.answer()