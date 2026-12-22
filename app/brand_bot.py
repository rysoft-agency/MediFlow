"""Bot rasmi va kirish yozuvlarini o'rnatadi. Bir marta ishga tushiriladi."""
import asyncio
import sys
from pathlib import Path

from aiogram import Bot
from aiogram.types import FSInputFile, InputProfilePhotoStatic

sys.path.insert(0, str(Path(__file__).parent.parent))
from app import config  # noqa: E402

DESCRIPTION = """💙 Sog'lig'ingiz navbatda turmasin!

MediFlow bilan:
🩺 shifokorni tanlang
🗓 qulay vaqtga yoziling
🔔 qabul oldidan eslatma oling

👇 Start tugmasini bosing"""
SHORT = "💙 MediFlow: shifokor qabuliga navbatsiz yoziling."
PHOTO = Path(__file__).with_name("bot-rasmi.jpg")


async def main():
    async with Bot(config.BOT_TOKEN) as bot:
        await bot.set_my_description(DESCRIPTION)
        await bot.set_my_short_description(SHORT)
        await bot.set_my_profile_photo(InputProfilePhotoStatic(photo=FSInputFile(PHOTO)))
    print("Tayyor")


asyncio.run(main())