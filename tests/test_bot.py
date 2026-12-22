"""Bot oqimlari: soxta Telegram sessiyasi bilan haqiqiy dispatcher sinovdan o'tadi."""
import asyncio
import itertools
from datetime import datetime, timedelta

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import CallbackQuery, Chat, Contact, Message, Update, User as TgUser
from sqlalchemy import select

from app import botui, config, db as database, notify, services
from app.models import Appointment, Patient

ADMIN, DOC, PAT = 1, 500, 700
_ids = itertools.count(1)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.sent = []  # (chat_id, text, markup)

    async def close(self): ...
    async def stream_content(self, *a, **k): yield b""

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, (SendMessage, EditMessageText)):
            chat_id = getattr(method, "chat_id", None) or 0
            self.sent.append((chat_id, method.text, method.reply_markup))
            return Message(message_id=next(_ids), date=datetime.now(), chat=Chat(id=chat_id, type="private"),
                           text=method.text)
        if isinstance(method, AnswerCallbackQuery):
            self.sent.append((0, "ALERT:" + (method.text or ""), None))
        return True


class Harness:
    def __init__(self):
        self.session = FakeSession()
        self.bot = Bot("123456:TEST", session=self.session)
        import importlib
        from app import bot as bot_mod, bot_admin, bot_booking
        for mod in (bot_admin, bot_booking, bot_mod):  # har testga yangi routerlar
            importlib.reload(mod)
        self.dp = bot_mod.make_dispatcher()

    def run(self, coro):
        return asyncio.run(coro)

    async def _feed(self, **kw):
        await self.dp.feed_update(self.bot, Update(update_id=next(_ids), **kw))

    def say(self, uid, text=None, contact=None):
        user = TgUser(id=uid, is_bot=False, first_name="T")
        msg = Message(message_id=next(_ids), date=datetime.now(), chat=Chat(id=uid, type="private"),
                      from_user=user, text=text, contact=contact)
        self.run(self._feed(message=msg))

    def press(self, uid, data):
        user = TgUser(id=uid, is_bot=False, first_name="T")
        base = Message(message_id=next(_ids), date=datetime.now(), chat=Chat(id=uid, type="private"), text="x")
        cb = CallbackQuery(id=str(next(_ids)), from_user=user, chat_instance="c", data=data, message=base)
        self.run(self._feed(callback_query=cb))

    def texts(self, chat=None):
        return [t for c, t, _ in self.session.sent if chat is None or c == chat]

    def buttons(self):
        """Oxirgi inline klaviaturadagi callback_data lari."""
        for _, _, markup in reversed(self.session.sent):
            if markup is not None and hasattr(markup, "inline_keyboard"):
                return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]
        return []


@pytest.fixture
def bot(sessions, monkeypatch, doctor):
    monkeypatch.setattr(config, "ADMIN_IDS", {ADMIN})
    monkeypatch.setattr(database, "SessionLocal", sessions)
    h = Harness()
    h.run(asyncio.sleep(0))

    async def noop(*a, **k): ...
    loop_holder = {}
    notify._bot = h.bot  # xabarnomalar soxta bot orqali ketadi

    async def direct(chat_ids, text, skip=None):
        for c in set(chat_ids):
            if c and c != skip:
                h.session.sent.append((c, text, None))
    monkeypatch.setattr(notify, "send", direct)
    yield h
    notify._bot = None


def day_slot(offset=2, hour=10):
    return (config.now().date() + timedelta(days=offset)), f"{hour:02d}00"


def book_as_patient(bot, ymd_day, hhmm, pid, doc_id):
    bot.press(PAT, f"bk:t:{pid}:{doc_id}:{ymd_day}:{hhmm}")
    bot.press(PAT, f"bk:ok:{pid}:{doc_id}:{ymd_day}:{hhmm}")


def test_guest_registers_books_and_staff_notified(bot, sessions, doctor):
    bot.say(PAT, "/start")
    assert any("telefon" in t for t in bot.texts(PAT))
    bot.say(PAT, contact=Contact(phone_number="901112233", first_name="T", user_id=PAT))
    bot.say(PAT, "Sardor Karimov")
    bot.press(PAT, "rg:yes")
    with sessions() as db:
        p = db.scalar(select(Patient).where(Patient.telegram_id == PAT))
        assert p is not None and p.consent
    day, hhmm = day_slot()
    book_as_patient(bot, botui.ymd(day), hhmm, p.id, doctor.id)
    with sessions() as db:
        a = db.scalar(select(Appointment))
        assert a.status == "booked" and a.patient_id == p.id
    assert any("Yangi qabul" in t for t in bot.texts(ADMIN))
    assert any("Yangi qabul" in t for t in bot.texts(DOC))


def test_patient_cancel_notifies_and_frees_slot(bot, sessions, doctor, patient):
    with sessions() as db:
        db.get(Patient, patient.id).telegram_id = PAT
        db.commit()
    day, hhmm = day_slot()
    book_as_patient(bot, botui.ymd(day), hhmm, patient.id, doctor.id)
    with sessions() as db:
        aid = db.scalar(select(Appointment.id))
    bot.press(PAT, f"pcok:{aid}")
    with sessions() as db:
        assert db.get(Appointment, aid).status == "cancelled"
        assert hhmm[:2] + ":" + hhmm[2:] in services.free_slots(db, doctor.id, day)
    assert any("bekor" in t.lower() for t in bot.texts(ADMIN))


def test_patient_cannot_touch_others(bot, sessions, doctor, patient):
    with sessions() as db:
        other = services.save_patient(db, 1, {"name": "Boshqa Odam", "phone": "909998877"})
        other_id = other.id
    # PAT hali ro'yxatdan o'tmagan (guest) -> hamma admin amallari rad etiladi
    bot.press(PAT, f"bk:s:{patient.id}")
    bot.press(PAT, "pt:new")
    bot.press(PAT, "dr:new")
    with sessions() as db:
        assert db.scalar(select(Appointment.id)) is None
    assert all("Bemorni" not in t and "Shifokor" not in t.split("\n")[0] for t in bot.texts(PAT) if not t.startswith("ALERT"))
    # patient boshqa bemor nomidan yoza olmaydi
    with sessions() as db:
        db.get(Patient, patient.id).telegram_id = PAT
        db.commit()
    day, hhmm = day_slot()
    bot.press(PAT, f"bk:ok:{other_id}:{doctor.id}:{botui.ymd(day)}:{hhmm}")
    with sessions() as db:
        assert db.scalar(select(Appointment.id)) is None


def test_admin_books_moves_cancels_and_patient_notified(bot, sessions, doctor, patient):
    with sessions() as db:
        db.get(Patient, patient.id).telegram_id = PAT
        db.commit()
    day, hhmm = day_slot()
    bot.press(ADMIN, f"bk:ok:{patient.id}:{doctor.id}:{botui.ymd(day)}:{hhmm}")
    with sessions() as db:
        aid = db.scalar(select(Appointment.id))
    assert any("Yangi qabul" in t for t in bot.texts(PAT))
    bot.press(ADMIN, f"mv:ok:{aid}:{botui.ymd(day)}:1100")
    with sessions() as db:
        assert db.get(Appointment, aid).start_at.hour == 11
    assert any("ko'chirildi" in t for t in bot.texts(PAT))
    bot.press(ADMIN, f"ac:cxok:{aid}")
    with sessions() as db:
        assert db.get(Appointment, aid).status == "cancelled"
    assert any("bekor" in t.lower() for t in bot.texts(PAT))


def test_double_booking_rejected(bot, sessions, doctor, patient):
    day, hhmm = day_slot()
    bot.press(ADMIN, f"bk:ok:{patient.id}:{doctor.id}:{botui.ymd(day)}:{hhmm}")
    with sessions() as db:
        second = services.save_patient(db, 1, {"name": "Ikkinchi Bemor", "phone": "901234567"}).id
    bot.press(ADMIN, f"bk:ok:{second}:{doctor.id}:{botui.ymd(day)}:{hhmm}")
    with sessions() as db:
        assert len(db.scalars(select(Appointment)).all()) == 1


def test_new_patient_and_doctor_flows(bot, sessions):
    bot.press(ADMIN, "pt:new")
    bot.say(ADMIN, "Yangi Bemor")
    bot.say(ADMIN, "+998 90 777 66 55")
    bot.press(ADMIN, "np:skip")
    with sessions() as db:
        p = db.scalar(select(Patient).where(Patient.name == "Yangi Bemor"))
        assert p and p.phone == "+998907776655" and p.note == ""
    bot.press(ADMIN, "dr:new")
    bot.say(ADMIN, "Dilfuza Rahimova")
    bot.say(ADMIN, "Kardiolog")
    bot.say(ADMIN, "09:00-17:00")
    bot.press(ADMIN, "nd:s:30")
    bot.press(ADMIN, "nd:go")
    bot.press(ADMIN, "nd:skip")
    from app.models import Doctor
    with sessions() as db:
        d = db.scalar(select(Doctor).where(Doctor.name == "Dilfuza Rahimova"))
        assert d and d.work_days == "012345" and d.slot_minutes == 30
    # ta'til
    bot.press(ADMIN, f"dr:vac:{d.id}")
    start = config.now().date() + timedelta(days=30)
    bot.say(ADMIN, f"{start:%d.%m.%Y} - {start + timedelta(days=2):%d.%m.%Y}")
    with sessions() as db:
        assert services.free_slots(db, d.id, start) == []


def test_admin_menu_and_report(bot):
    bot.say(ADMIN, "/start")
    bot.say(ADMIN, botui.BTN_REPORT)
    bot.press(ADMIN, "rp:w")
    assert any("Oxirgi 7 kun" in t for t in bot.texts(ADMIN))
    bot.say(ADMIN, botui.BTN_AUDIT)
    assert any("Oxirgi amallar" in t for t in bot.texts(ADMIN))


def test_doctor_sees_only_own_and_cannot_cancel(bot, sessions, doctor, patient):
    day, hhmm = day_slot()
    bot.press(ADMIN, f"bk:ok:{patient.id}:{doctor.id}:{botui.ymd(day)}:{hhmm}")
    with sessions() as db:
        aid = db.scalar(select(Appointment.id))
    bot.press(DOC, f"ac:v:{aid}")
    assert any("Vali Aliyev" in t for t in bot.texts(DOC))
    bot.press(DOC, f"ac:cxok:{aid}")
    bot.press(DOC, "dr:new")
    with sessions() as db:
        assert db.get(Appointment, aid).status == "booked"


def test_stale_button_and_contact_of_other_person(bot):
    bot.press(PAT, "zzz")
    assert any("eskirgan" in t for t in bot.texts())
    bot.say(PAT, contact=Contact(phone_number="901112233", first_name="X", user_id=999))
    assert any("o'z raqamingizni" in t for t in bot.texts(PAT))