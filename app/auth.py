"""Telegram Mini App initData tekshiruvi va rollar."""
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select

from . import config
from .db import SessionLocal
from .models import Doctor, Patient

MAX_AGE = 24 * 3600


@dataclass
class User:
    id: int
    role: str
    doctor_id: int | None = None
    patient_ids: tuple[int, ...] = ()


def sign(data: dict, token: str) -> str:
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()


def _verify(raw: str, token: str) -> dict:
    """Telegram imzolagan qatorni tekshiradi (initData yoki kontakt javobi)."""
    data = dict(parse_qsl(raw, strict_parsing=True))
    received = data.pop("hash")
    if not token or not hmac.compare_digest(received.encode(), sign(data, token).encode()):
        raise ValueError("hash")
    if time.time() - int(data["auth_date"]) > MAX_AGE:
        raise ValueError("expired")
    return data


def verify_init_data(init_data: str, token: str) -> int:
    try:
        return int(json.loads(_verify(init_data, token)["user"])["id"])
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(401, "Ilovani Telegram bot orqali qayta oching") from error


def verify_contact(response: str, token: str, user_id: int) -> str:
    """Faqat foydalanuvchining O'Z raqami qabul qilinadi."""
    try:
        contact = json.loads(_verify(response, token)["contact"])
        if int(contact["user_id"]) != user_id:
            raise ValueError("owner")
        return str(contact["phone_number"])
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(400, "Raqamni tasdiqlab bo'lmadi. Qayta urinib ko'ring") from error


def get_db():
    with SessionLocal() as db:
        yield db


def resolve_role(db, user_id: int) -> User:
    """Telegram ID bo'yicha rol: admin, doctor, patient (raqami ulangan) yoki guest."""
    if user_id in config.ADMIN_IDS:
        return User(user_id, "admin")
    doctor = db.scalar(select(Doctor).where(Doctor.telegram_id == user_id, Doctor.active.is_(True)))
    if doctor:
        return User(user_id, "doctor", doctor.id)
    ids = tuple(db.scalars(select(Patient.id).where(Patient.telegram_id == user_id).order_by(Patient.id)))
    return User(user_id, "patient" if ids else "guest", patient_ids=ids)


def current_user(x_init_data: str = Header(""), db=Depends(get_db)) -> User:
    user = resolve_role(db, verify_init_data(x_init_data, config.BOT_TOKEN))
    db.rollback()
    return user


def _only(*roles: str):
    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Sizda ruxsat yo'q")
        return user
    return check


admin_only = _only("admin")
staff_only = _only("admin", "doctor")
patient_only = _only("patient")
admin_or_patient = _only("admin", "patient")