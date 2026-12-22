"""Xabarnomalar. Bot ham, Mini App API ham shu yerdan foydalanadi."""
import asyncio
import logging

from . import config

log = logging.getLogger(__name__)
_bot = None
_loop = None


def set_bot(bot, loop) -> None:
    global _bot, _loop
    _bot, _loop = bot, loop


async def send(chat_ids, text: str, skip: int | None = None) -> None:
    if _bot is None:
        return
    for chat_id in set(chat_ids):
        if not chat_id or chat_id == skip:
            continue
        try:
            await _bot.send_message(chat_id, text)
        except Exception as error:  # xabar bormasa, asosiy ish buzilmasin
            log.warning("Xabar yuborilmadi (%s): %s", chat_id, error)


def push(chat_ids, text: str, skip: int | None = None) -> None:
    """Oddiy (sinxron) kodlardan, masalan API'dan yuborish."""
    if _bot is None or _loop is None or not chat_ids:
        return
    asyncio.run_coroutine_threadsafe(send(chat_ids, text, skip), _loop)


TITLES = {"new": "🆕 Yangi qabul", "moved": "🔁 Qabul ko'chirildi", "cancelled": "❌ Qabul bekor qilindi"}


def build_event(kind: str, a, by_patient: bool, old=None):
    """Qabulga oid o'zgarish: kimga va qanday matn yuboriladi. `a` sessiya ichida bo'lishi kerak."""
    ids = set(config.ADMIN_IDS) if by_patient else set()
    if not by_patient and a.patient.telegram_id:
        ids.add(a.patient.telegram_id)
    if a.doctor.telegram_id:
        ids.add(a.doctor.telegram_id)
    text = (f"{TITLES[kind]}\n🗓 {a.start_at:%d.%m.%Y %H:%M}\n👨\u200d⚕️ {a.doctor.name} ({a.doctor.specialty})"
            f"\n👤 {a.patient.name}")
    if old is not None:
        text += f"\n(avval: {old:%d.%m.%Y %H:%M})"
    return ids, text


def push_event(kind, a, actor_id, by_patient, old=None) -> None:
    ids, text = build_event(kind, a, by_patient, old)
    push(ids, text, skip=actor_id)


async def send_event(kind, a, actor_id, by_patient, old=None) -> None:
    ids, text = build_event(kind, a, by_patient, old)
    await send(ids, text, skip=actor_id)