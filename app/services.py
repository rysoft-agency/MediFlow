"""Biznes qoidalar. API va testlar shu yerdan foydalanadi."""
import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import config
from .models import Appointment, AuditLog, Doctor, Patient, Vacation


class ClinicError(Exception):
    """Foydalanuvchiga ko'rsatiladigan xato."""


def audit(db: Session, actor: int, action: str, details: str = "") -> None:
    db.add(AuditLog(actor_id=actor, action=action, details=details[:200], created_at=config.now()))


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 9:
        digits = "998" + digits
    if not 10 <= len(digits) <= 15:
        raise ClinicError("Telefon raqami noto'g'ri")
    return "+" + digits


def save_patient(db: Session, actor: int, data: dict, patient_id: int | None = None) -> Patient:
    name = " ".join(data["name"].split())
    if len(name) < 2:
        raise ClinicError("Ism juda qisqa")
    note = data.get("note", "").strip()
    if note and not data.get("consent"):
        raise ClinicError("Tibbiy izoh saqlash uchun bemorning roziligi kerak")
    patient = db.get(Patient, patient_id) if patient_id else Patient(created_at=config.now())
    if patient is None:
        raise ClinicError("Bemor topilmadi")
    phone = normalize_phone(data["phone"])
    if patient_id and patient.phone != phone:
        patient.telegram_id = None  # yangi raqam egasi qayta ulanishi kerak
    patient.name, patient.name_key, patient.phone = name, name.casefold(), phone
    patient.birth_date = data.get("birth_date")
    patient.note, patient.consent = note, bool(data.get("consent"))
    db.add(patient)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ClinicError("Bu bemor allaqachon qo'shilgan") from None
    audit(db, actor, "patient.update" if patient_id else "patient.create", f"id={patient.id}")
    db.commit()
    return patient


def _lock_doctor(db: Session, doctor_id: int) -> Doctor:
    """Shifokor qatorini qulflaydi: parallel yozuvlar navbat bilan bajariladi."""
    db.execute(update(Doctor).where(Doctor.id == doctor_id).values(id=doctor_id))
    doctor = db.get(Doctor, doctor_id, populate_existing=True)
    if doctor is None or not doctor.active:
        raise ClinicError("Shifokor topilmadi yoki faol emas")
    return doctor


def on_vacation(db: Session, doctor_id: int, day: date) -> bool:
    return db.scalar(select(Vacation.id).where(
        Vacation.doctor_id == doctor_id, Vacation.start_date <= day, Vacation.end_date >= day).limit(1)) is not None


def _grid(doctor: Doctor, day: date) -> list[datetime]:
    if str(day.weekday()) not in doctor.work_days:
        return []
    current = datetime.combine(day, time.fromisoformat(doctor.work_start))
    end = datetime.combine(day, time.fromisoformat(doctor.work_end))
    step = timedelta(minutes=doctor.slot_minutes)
    result = []
    while current + step <= end:
        result.append(current)
        current += step
    return result


def _busy(db: Session, doctor_id: int, start: datetime, end: datetime, skip: int | None = None) -> bool:
    query = select(Appointment.id).where(
        Appointment.doctor_id == doctor_id, Appointment.status != "cancelled",
        Appointment.start_at < end, Appointment.end_at > start)
    if skip:
        query = query.where(Appointment.id != skip)
    return db.scalar(query.limit(1)) is not None


def _busy_ranges(db: Session, doctor_id: int, low: datetime, high: datetime) -> list[tuple[datetime, datetime]]:
    """Oraliqdagi band vaqtlar: bitta so'rov bilan."""
    return list(db.execute(select(Appointment.start_at, Appointment.end_at).where(
        Appointment.doctor_id == doctor_id, Appointment.status != "cancelled",
        Appointment.start_at < high, Appointment.end_at > low)).all())


def _slots_on(doctor: Doctor, day: date, busy: list, vacations: list, moment: datetime) -> list[str]:
    if any(v0 <= day <= v1 for v0, v1 in vacations):
        return []
    step = timedelta(minutes=doctor.slot_minutes)
    return [s.strftime("%H:%M") for s in _grid(doctor, day)
            if s > moment and not any(b0 < s + step and b1 > s for b0, b1 in busy)]


def free_slots(db: Session, doctor_id: int, day: date) -> list[str]:
    doctor = db.get(Doctor, doctor_id)
    if doctor is None or not doctor.active or on_vacation(db, doctor_id, day):
        return []
    low = datetime.combine(day, time.min)
    busy = _busy_ranges(db, doctor_id, low, low + timedelta(days=1))
    return _slots_on(doctor, day, busy, [], config.now())


def _check_slot(db: Session, doctor: Doctor, start: datetime, skip: int | None = None) -> datetime:
    if start <= config.now():
        raise ClinicError("O'tgan vaqtga yozib bo'lmaydi")
    if on_vacation(db, doctor.id, start.date()):
        raise ClinicError("Shifokor bu kuni ta'tilda")
    if start not in _grid(doctor, start.date()):
        raise ClinicError("Bu vaqt shifokorning ish jadvalida yo'q")
    end = start + timedelta(minutes=doctor.slot_minutes)
    if _busy(db, doctor.id, start, end, skip):
        raise ClinicError("Bu vaqt band")
    return end


def _commit_slot(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ClinicError("Bu vaqt band") from None


def book(db: Session, actor: int, doctor_id: int, patient_id: int, start: datetime,
         limit: int | None = None) -> Appointment:
    """limit: bemorning o'zi yozilganda, faol kelgusi qabullar soni chegarasi."""
    if limit:
        db.execute(update(Patient).where(Patient.id == patient_id).values(id=patient_id))  # bemorni qulflaydi
    doctor = _lock_doctor(db, doctor_id)
    if db.get(Patient, patient_id) is None:
        raise ClinicError("Bemor topilmadi")
    if limit and db.scalar(select(func.count()).select_from(Appointment).where(
            Appointment.patient_id == patient_id, Appointment.status == "booked",
            Appointment.start_at > config.now())) >= limit:
        raise ClinicError(f"Bir vaqtda {limit} tadan ortiq faol qabul bo'lishi mumkin emas. "
                          "Avval birini bekor qiling yoki klinikaga qo'ng'iroq qiling")
    start = start.replace(tzinfo=None)
    end = _check_slot(db, doctor, start)
    item = Appointment(doctor_id=doctor_id, patient_id=patient_id, start_at=start, end_at=end)
    db.add(item)
    audit(db, actor, "appointment.create", f"doctor={doctor_id} patient={patient_id} at={start}")
    _commit_slot(db)
    return item


def move(db: Session, actor: int, appointment_id: int, start: datetime) -> Appointment:
    item = db.get(Appointment, appointment_id)
    if item is None:
        raise ClinicError("Qabul topilmadi")
    doctor = _lock_doctor(db, item.doctor_id)
    db.refresh(item)
    if item.status != "booked":
        raise ClinicError("Faqat faol qabulni ko'chirish mumkin")
    start = start.replace(tzinfo=None)
    end = _check_slot(db, doctor, start, skip=item.id)
    audit(db, actor, "appointment.move", f"id={item.id} {item.start_at} -> {start}")
    item.start_at, item.end_at, item.reminded_at = start, end, None
    _commit_slot(db)
    return item


def set_status(db: Session, actor: int, appointment_id: int, status: str) -> None:
    if status not in ("cancelled", "done", "no_show"):
        raise ClinicError("Noto'g'ri holat")
    item = db.get(Appointment, appointment_id)
    if item is None:
        raise ClinicError("Qabul topilmadi")
    if status != "cancelled" and item.start_at > config.now():
        raise ClinicError("Qabul vaqti hali kelmagan")
    changed = db.execute(update(Appointment).where(
        Appointment.id == appointment_id, Appointment.status == "booked").values(status=status))
    if changed.rowcount != 1:
        raise ClinicError("Bu qabul allaqachon yopilgan")
    audit(db, actor, f"appointment.{status}", f"id={appointment_id}")
    db.commit()


def save_doctor(db: Session, actor: int, data: dict, doctor_id: int | None = None) -> Doctor:
    if data["work_start"] >= data["work_end"]:
        raise ClinicError("Ish tugash vaqti boshlanishidan keyin bo'lsin")
    doctor = db.get(Doctor, doctor_id) if doctor_id else Doctor()
    if doctor is None:
        raise ClinicError("Shifokor topilmadi")
    if doctor_id and not data["active"] and db.scalar(select(Appointment.id).where(
            Appointment.doctor_id == doctor_id, Appointment.status == "booked",
            Appointment.start_at > config.now()).limit(1)):
        raise ClinicError("Avval shifokorning kelgusi qabullarini ko'chiring yoki bekor qiling")
    for key, value in data.items():
        setattr(doctor, key, value)
    db.add(doctor)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ClinicError("Bu Telegram ID boshqa shifokorga biriktirilgan") from None
    audit(db, actor, "doctor.update" if doctor_id else "doctor.create", f"id={doctor.id}")
    db.commit()
    return doctor


def add_vacation(db: Session, actor: int, doctor_id: int, start: date, end: date) -> Vacation:
    if end < start:
        raise ClinicError("Tugash sanasi boshlanishidan oldin")
    _lock_doctor(db, doctor_id)
    booked = db.scalars(select(Appointment.id).where(
        Appointment.doctor_id == doctor_id, Appointment.status == "booked",
        Appointment.start_at >= datetime.combine(start, time.min),
        Appointment.start_at <= datetime.combine(end, time.max))).all()
    if booked:
        raise ClinicError(f"Bu kunlarda {len(booked)} ta qabul bor. Avval ko'chiring yoki bekor qiling")
    item = Vacation(doctor_id=doctor_id, start_date=start, end_date=end)
    db.add(item)
    audit(db, actor, "vacation.create", f"doctor={doctor_id} {start}..{end}")
    db.commit()
    return item


def find_patients(db: Session, q: str = "", doctor_id: int | None = None, page: int = 0, per: int = 8):
    """Ism yoki telefon bo'yicha qidirish. (qatorlar, yana_bormi) qaytaradi."""
    query = select(Patient)
    if doctor_id:
        query = query.where(Patient.id.in_(select(Appointment.patient_id).where(Appointment.doctor_id == doctor_id)))
    q = q.strip()[:100]
    if q:
        conditions = [Patient.name_key.contains(q.casefold(), autoescape=True)]
        digits = re.sub(r"\D", "", q)
        if len(digits) >= 3:
            conditions.append(Patient.phone.contains(digits, autoescape=True))
        query = query.where(or_(*conditions))
    rows = db.scalars(query.order_by(Patient.name_key).offset(max(page, 0) * per).limit(per + 1)).all()
    return rows[:per], len(rows) > per


def next_free(db: Session, doctor_id: int, horizon: int = 14) -> str | None:
    """Eng yaqin bo'sh vaqt: 'YYYY-MM-DD HH:MM' yoki None. Jami 3 ta so'rov."""
    doctor = db.get(Doctor, doctor_id)
    if doctor is None or not doctor.active:
        return None
    moment = config.now()
    today = moment.date()
    low = datetime.combine(today, time.min)
    high = low + timedelta(days=horizon)
    busy = _busy_ranges(db, doctor_id, low, high)
    vacations = list(db.execute(select(Vacation.start_date, Vacation.end_date).where(
        Vacation.doctor_id == doctor_id, Vacation.end_date >= today,
        Vacation.start_date < high.date())).all())
    for i in range(horizon):
        day = today + timedelta(days=i)
        slots = _slots_on(doctor, day, busy, vacations, moment)
        if slots:
            return f"{day.isoformat()} {slots[0]}"
    return None


def report(db: Session, start: date, end: date) -> dict:
    low = datetime.combine(start, time.min)
    high = datetime.combine(end, time.min) + timedelta(days=1)
    period = (Appointment.start_at >= low, Appointment.start_at < high)
    by_status = dict(db.execute(
        select(Appointment.status, func.count()).where(*period).group_by(Appointment.status)).all())
    by_doctor = db.execute(
        select(Doctor.name, func.count()).join(Appointment, Appointment.doctor_id == Doctor.id)
        .where(*period, Appointment.status != "cancelled")
        .group_by(Doctor.id, Doctor.name).order_by(func.count().desc())).all()
    new_patients = db.scalar(select(func.count()).select_from(Patient)
                             .where(Patient.created_at >= low, Patient.created_at < high))
    return {"by_status": by_status, "by_doctor": [{"name": n, "count": c} for n, c in by_doctor],
            "new_patients": new_patients}

def delete_doctor(db, actor: int, doctor_id: int) -> bool:
    """Qabullar tarixi bo'lsa o'chirmaydi, nofaol qiladi. To'liq o'chirilsa True."""
    doctor = db.get(Doctor, doctor_id)
    if doctor is None:
        raise ClinicError("Shifokor topilmadi")
    rows = select(Appointment.id).where(Appointment.doctor_id == doctor_id).limit(1)
    if db.scalar(rows.where(Appointment.status == "booked", Appointment.start_at > config.now())):
        raise ClinicError("Kelgusi qabullari bor. Avval ularni ko'chiring yoki bekor qiling")
    deleted = db.scalar(rows) is None
    if deleted:
        for item in db.scalars(select(Vacation).where(Vacation.doctor_id == doctor_id)):
            db.delete(item)
        db.flush()
        db.delete(doctor)
    else:
        doctor.active, doctor.telegram_id = False, None
    audit(db, actor, "doctor.delete" if deleted else "doctor.deactivate", f"id={doctor_id}")
    db.commit()
    return deleted