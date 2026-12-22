import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from app import config, reminders, services
from app.models import Appointment
from app.services import ClinicError


def test_two_admins_book_same_time(sessions, doctor, patient, slot):
    barrier = Barrier(8)

    def attempt(admin):
        with sessions() as db:
            barrier.wait()
            try:
                services.book(db, admin, doctor.id, patient.id, slot)
                return True
            except ClinicError:
                return False

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(attempt, range(8))) == 1


def test_vacation_day(db, doctor, patient, slot):
    services.add_vacation(db, 1, doctor.id, slot.date(), slot.date())
    assert services.free_slots(db, doctor.id, slot.date()) == []
    with pytest.raises(ClinicError, match="ta'tilda"):
        services.book(db, 1, doctor.id, patient.id, slot)


def test_vacation_over_existing_booking(db, doctor, patient, slot):
    services.book(db, 1, doctor.id, patient.id, slot)
    with pytest.raises(ClinicError, match="qabul bor"):
        services.add_vacation(db, 1, doctor.id, slot.date(), slot.date())


def test_duplicate_patient(db, patient):
    with pytest.raises(ClinicError, match="allaqachon"):
        services.save_patient(db, 1, {"name": "  vali   ALIYEV ", "phone": "+998901234567"})


def test_note_needs_consent(db):
    with pytest.raises(ClinicError, match="rozilig"):
        services.save_patient(db, 1, {"name": "Test Bemor", "phone": "901112233", "note": "x"})


def test_move_and_free_old_time(db, doctor, patient, slot):
    item = services.book(db, 1, doctor.id, patient.id, slot)
    services.move(db, 1, item.id, slot + timedelta(hours=1))
    free = services.free_slots(db, doctor.id, slot.date())
    assert "10:00" in free and "11:00" not in free


def test_cancel_frees_time(db, doctor, patient, slot):
    item = services.book(db, 1, doctor.id, patient.id, slot)
    services.set_status(db, 1, item.id, "cancelled")
    assert "10:00" in services.free_slots(db, doctor.id, slot.date())
    services.book(db, 1, doctor.id, patient.id, slot)
    with pytest.raises(ClinicError, match="allaqachon"):
        services.set_status(db, 1, item.id, "cancelled")


def test_outside_schedule_and_past(db, doctor, patient, slot):
    with pytest.raises(ClinicError, match="jadval"):
        services.book(db, 1, doctor.id, patient.id, slot.replace(hour=20))
    with pytest.raises(ClinicError, match="O'tgan"):
        services.book(db, 1, doctor.id, patient.id, slot - timedelta(days=5))


def test_reminder_sent_once_and_survives_restart(sessions, db, doctor, patient, monkeypatch, slot):
    patient.telegram_id = 777
    db.commit()
    item = services.book(db, 1, doctor.id, patient.id, slot)
    monkeypatch.setattr(config, "now", lambda: slot - timedelta(hours=2))
    sent = []

    async def broken(chat, text):
        raise RuntimeError("tarmoq xatosi")

    async def send(chat, text):
        sent.append(chat)

    assert asyncio.run(reminders.send_due(broken, sessions)) == 0  # keyin qayta urinadi
    asyncio.run(reminders.send_due(send, sessions))
    asyncio.run(reminders.send_due(send, sessions))  # "qayta ishga tushish"
    assert sent == [777]
    with sessions() as fresh:
        assert fresh.get(Appointment, item.id).reminded_at is not None