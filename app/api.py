import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from . import config, notify, services
from .auth import User, admin_only, admin_or_patient, current_user, get_db, patient_only, staff_only, verify_contact
from .models import Appointment, AuditLog, Doctor, Patient, Vacation
from .services import ClinicError

app = FastAPI(title="Klinika", docs_url=None, redoc_url=None, openapi_url=None)

LIMIT, WINDOW = 120, 60
_hits: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        key = request.client.host if request.client else "?"
        queue, moment = _hits[key], time.monotonic()
        while queue and moment - queue[0] > WINDOW:
            queue.popleft()
        if len(queue) >= LIMIT:
            return JSONResponse({"detail": "Juda ko'p so'rov. Biroz kuting"}, status_code=429)
        queue.append(moment)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self'")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ClinicError)
async def clinic_error(_, error: ClinicError):
    return JSONResponse({"detail": str(error)}, status_code=400)


class PatientIn(BaseModel):
    name: str = Field(max_length=100)
    phone: str = Field(max_length=25)
    birth_date: date | None = None
    note: str = Field("", max_length=500)
    consent: bool = False


class DoctorIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    specialty: str = Field(min_length=2, max_length=100)
    telegram_id: int | None = Field(None, gt=0)
    work_start: str = Field("09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    work_end: str = Field("17:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    slot_minutes: int = Field(30, ge=5, le=240)
    work_days: str = Field("012345", pattern=r"^[0-6]{1,7}$")
    active: bool = True


class VacationIn(BaseModel):
    start_date: date
    end_date: date


class BookIn(BaseModel):
    doctor_id: int
    patient_id: int
    start_at: datetime


class MoveIn(BaseModel):
    start_at: datetime


class StatusIn(BaseModel):
    status: str


def patient_out(p: Patient) -> dict:
    return {"id": p.id, "name": p.name, "phone": p.phone, "birth_date": p.birth_date,
            "note": p.note, "consent": p.consent, "linked": p.telegram_id is not None}


def doctor_out(d: Doctor) -> dict:
    return {key: getattr(d, key) for key in DoctorIn.model_fields} | {"id": d.id}


def public_doctor_out(d: Doctor, db: Session) -> dict:
    """Bemorlarga ko'rinadigan ma'lumot: Telegram ID va boshqa ichki maydonlarsiz."""
    return {"id": d.id, "name": d.name, "specialty": d.specialty, "work_start": d.work_start,
            "work_end": d.work_end, "work_days": d.work_days, "slot_minutes": d.slot_minutes,
            "next_free": services.next_free(db, d.id)}


@app.get("/api/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    names = []
    if user.patient_ids:
        rows = db.execute(select(Patient.id, Patient.name, Patient.phone).where(Patient.id.in_(user.patient_ids))
                          .order_by(Patient.name_key)).all()
        names = [{"id": i, "name": n, "phone": ph} for i, n, ph in rows]
    return {"role": user.role, "doctor_id": user.doctor_id, "patients": names}


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    contact: str = Field(max_length=2000)
    consent: bool = False


@app.post("/api/register")
def register(body: RegisterIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role != "guest":
        return {"ok": True}
    if not body.consent:
        raise ClinicError("Ro'yxatdan o'tish uchun rozilik kerak")
    phone = services.normalize_phone(verify_contact(body.contact, config.BOT_TOKEN, user.id))
    found = db.scalars(select(Patient).where(Patient.phone == phone, Patient.telegram_id.is_(None))).all()
    if not found:  # klinikada yo'q raqam: yangi bemor
        name = " ".join(body.name.split())
        try:
            found = [services.save_patient(db, user.id, {"name": name, "phone": phone, "consent": True})]
        except ClinicError:
            old = db.scalar(select(Patient).where(Patient.phone == phone, Patient.name_key == name.casefold()))
            if old is None or old.telegram_id not in (None, user.id):
                raise ClinicError("Ro'yxatdan o'tib bo'lmadi. Administratorga murojaat qiling") from None
            found = [old]
    for patient in found:
        patient.telegram_id = user.id
        services.audit(db, user.id, "patient.link", f"id={patient.id}")
    db.commit()
    return {"ok": True}


@app.get("/api/patients")
def patients(q: str = "", page: int = 1, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    query = select(Patient)
    if user.role == "doctor":
        query = query.where(Patient.id.in_(
            select(Appointment.patient_id).where(Appointment.doctor_id == user.doctor_id)))
    if q.strip():
        term = q.strip()[:100]
        query = query.where(or_(Patient.name_key.contains(term.casefold(), autoescape=True),
                                Patient.phone.contains(term, autoescape=True)))
    rows = db.scalars(query.order_by(Patient.name_key).offset((max(page, 1) - 1) * 20).limit(21)).all()
    return {"items": [patient_out(p) for p in rows[:20]], "more": len(rows) > 20}


@app.post("/api/patients")
def create_patient(body: PatientIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return patient_out(services.save_patient(db, user.id, body.model_dump()))


@app.put("/api/patients/{patient_id}")
def edit_patient(patient_id: int, body: PatientIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return patient_out(services.save_patient(db, user.id, body.model_dump(), patient_id))


@app.get("/api/doctors")
def doctors(user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Doctor).order_by(Doctor.name)
    if user.role == "doctor":
        query = query.where(Doctor.id == user.doctor_id)
    if user.role in ("admin", "doctor"):
        return [doctor_out(d) for d in db.scalars(query)]
    return [public_doctor_out(d, db) for d in db.scalars(query.where(Doctor.active.is_(True)))]


@app.post("/api/doctors")
def create_doctor(body: DoctorIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return doctor_out(services.save_doctor(db, user.id, body.model_dump()))


@app.put("/api/doctors/{doctor_id}")
def edit_doctor(doctor_id: int, body: DoctorIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return doctor_out(services.save_doctor(db, user.id, body.model_dump(), doctor_id))


@app.delete("/api/doctors/{doctor_id}")
def remove_doctor(doctor_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"deleted": services.delete_doctor(db, user.id, doctor_id)}


@app.get("/api/doctors/{doctor_id}/vacations")
def vacations(doctor_id: int, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(Vacation).where(Vacation.doctor_id == doctor_id).order_by(Vacation.start_date))
    return [{"id": v.id, "start_date": v.start_date, "end_date": v.end_date} for v in rows]


@app.post("/api/doctors/{doctor_id}/vacations")
def create_vacation(doctor_id: int, body: VacationIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {"id": services.add_vacation(db, user.id, doctor_id, body.start_date, body.end_date).id}


@app.delete("/api/vacations/{vacation_id}")
def delete_vacation(vacation_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    item = db.get(Vacation, vacation_id)
    if item is None:
        raise ClinicError("Ta'til topilmadi")
    db.delete(item)
    services.audit(db, user.id, "vacation.delete", f"id={vacation_id}")
    db.commit()
    return {"ok": True}


@app.get("/api/slots")
def slots(doctor_id: int, day: date, _: User = Depends(admin_or_patient), db: Session = Depends(get_db)):
    return services.free_slots(db, doctor_id, day)


@app.get("/api/appointments")
def appointments(day: date, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    start = datetime.combine(day, datetime.min.time())
    query = (select(Appointment).options(joinedload(Appointment.doctor), joinedload(Appointment.patient))
             .where(Appointment.start_at >= start, Appointment.start_at < start + timedelta(days=1))
             .order_by(Appointment.start_at))
    if user.role == "doctor":
        query = query.where(Appointment.doctor_id == user.doctor_id)
    return [{"id": a.id, "start_at": a.start_at, "status": a.status, "doctor_id": a.doctor_id,
             "doctor": a.doctor.name, "patient": a.patient.name, "phone": a.patient.phone}
            for a in db.scalars(query)]


@app.post("/api/appointments")
def book(body: BookIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    item = services.book(db, user.id, body.doctor_id, body.patient_id, body.start_at)
    notify.push_event("new", item, user.id, by_patient=False)
    return {"id": item.id}


@app.put("/api/appointments/{appointment_id}/move")
def move(appointment_id: int, body: MoveIn, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    before = db.get(Appointment, appointment_id)
    old = before.start_at if before else None
    item = services.move(db, user.id, appointment_id, body.start_at)
    notify.push_event("moved", item, user.id, by_patient=False, old=old)
    return {"ok": True}


@app.put("/api/appointments/{appointment_id}/status")
def status(appointment_id: int, body: StatusIn, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    if user.role == "doctor":
        item = db.get(Appointment, appointment_id)
        if item is None or item.doctor_id != user.doctor_id or body.status == "cancelled":
            return JSONResponse({"detail": "Ruxsat yo'q"}, status_code=403)
    services.set_status(db, user.id, appointment_id, body.status)
    if body.status == "cancelled":
        notify.push_event("cancelled", db.get(Appointment, appointment_id), user.id, by_patient=False)
    return {"ok": True}


MAX_ACTIVE_PER_PATIENT = config.MAX_ACTIVE_PER_PATIENT


class SelfBookIn(BaseModel):
    doctor_id: int
    patient_id: int
    start_at: datetime


@app.get("/api/my/appointments")
def my_appointments(user: User = Depends(patient_only), db: Session = Depends(get_db)):
    moment = config.now()
    rows = db.scalars(select(Appointment).options(joinedload(Appointment.doctor), joinedload(Appointment.patient))
                      .where(Appointment.patient_id.in_(user.patient_ids))
                      .order_by(Appointment.start_at.desc()).limit(100))
    return [{"id": a.id, "start_at": a.start_at, "status": a.status, "doctor": a.doctor.name,
             "specialty": a.doctor.specialty, "patient": a.patient.name,
             "upcoming": a.status == "booked" and a.start_at > moment} for a in rows]


@app.post("/api/my/appointments")
def my_book(body: SelfBookIn, user: User = Depends(patient_only), db: Session = Depends(get_db)):
    if body.patient_id not in user.patient_ids:
        return JSONResponse({"detail": "Ruxsat yo'q"}, status_code=403)
    item = services.book(db, user.id, body.doctor_id, body.patient_id, body.start_at, limit=MAX_ACTIVE_PER_PATIENT)
    notify.push_event("new", item, user.id, by_patient=True)
    return {"id": item.id}


class MoveSelfIn(BaseModel):
    start_at: datetime


@app.put("/api/my/appointments/{appointment_id}/move")
def my_move(appointment_id: int, body: MoveSelfIn, user: User = Depends(patient_only), db: Session = Depends(get_db)):
    item = db.get(Appointment, appointment_id)
    if item is None or item.patient_id not in user.patient_ids:
        return JSONResponse({"detail": "Ruxsat yo'q"}, status_code=403)
    if item.start_at <= config.now():
        raise ClinicError("O'tgan qabulni ko'chirib bo'lmaydi")
    old = item.start_at
    item = services.move(db, user.id, appointment_id, body.start_at)
    notify.push_event("moved", item, user.id, by_patient=True, old=old)
    return {"ok": True}


@app.put("/api/my/appointments/{appointment_id}/cancel")
def my_cancel(appointment_id: int, user: User = Depends(patient_only), db: Session = Depends(get_db)):
    item = db.get(Appointment, appointment_id)
    if item is None or item.patient_id not in user.patient_ids:
        return JSONResponse({"detail": "Ruxsat yo'q"}, status_code=403)
    if item.start_at <= config.now():
        raise ClinicError("O'tgan qabulni bekor qilib bo'lmaydi")
    services.set_status(db, user.id, appointment_id, "cancelled")
    notify.push_event("cancelled", db.get(Appointment, appointment_id), user.id, by_patient=True)
    return {"ok": True}


@app.get("/api/dashboard")
def dashboard(user: User = Depends(staff_only), db: Session = Depends(get_db)):
    today = config.now().date()

    def counts(day):
        low = datetime.combine(day, datetime.min.time())
        query = select(Appointment.status, func.count()).where(
            Appointment.start_at >= low, Appointment.start_at < low + timedelta(days=1))
        if user.role == "doctor":
            query = query.where(Appointment.doctor_id == user.doctor_id)
        found = dict(db.execute(query.group_by(Appointment.status)).all())
        return {key: found.get(key, 0) for key in ("booked", "done", "cancelled", "no_show")}

    return {"today": counts(today), "yesterday": counts(today - timedelta(days=1))}


@app.get("/api/reports")
def reports(start: date, end: date, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    return services.report(db, start, end)


@app.get("/api/audit")
def audit_log(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(50))
    return [{"actor_id": r.actor_id, "action": r.action, "details": r.details, "at": r.created_at} for r in rows]


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "web", html=True), name="web")