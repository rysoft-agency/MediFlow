"""Eslatmalar holati bazada saqlanadi, shuning uchun qayta ishga tushganda yo'qolmaydi."""
import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import joinedload

from . import config
from .db import SessionLocal
from .models import Appointment, Patient

log = logging.getLogger(__name__)


async def send_due(send, sessions=SessionLocal) -> int:
    moment, sent = config.now(), 0
    with sessions() as db:
        due = db.scalars(
            select(Appointment).join(Appointment.patient)
            .options(joinedload(Appointment.doctor), joinedload(Appointment.patient))
            .where(Appointment.status == "booked", Appointment.reminded_at.is_(None),
                   Appointment.start_at > moment,
                   Appointment.start_at <= moment + timedelta(hours=config.REMIND_HOURS),
                   Patient.telegram_id.is_not(None))).all()
        for item in due:
            # Avval "band qilamiz": ikkinchi jarayon shu eslatmani yubormaydi
            claimed = db.execute(update(Appointment).where(
                Appointment.id == item.id, Appointment.reminded_at.is_(None),
                Appointment.status == "booked", Appointment.start_at == item.start_at
            ).values(reminded_at=moment))
            db.commit()
            if claimed.rowcount != 1:
                continue
            text = (f"Eslatma: {item.start_at:%d.%m.%Y} kuni soat {item.start_at:%H:%M} da "
                    f"shifokor {item.doctor.name} qabuliga yozilgansiz.")
            try:
                await send(item.patient.telegram_id, text)
                sent += 1
            except Exception:
                log.exception("Eslatma yuborilmadi: appointment=%s", item.id)
                db.execute(update(Appointment).where(Appointment.id == item.id).values(reminded_at=None))
                db.commit()
    return sent


async def loop(send) -> None:
    while True:
        try:
            await send_due(send)
        except Exception:
            log.exception("Eslatma siklida xato")
        await asyncio.sleep(60)