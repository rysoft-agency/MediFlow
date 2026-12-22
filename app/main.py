import asyncio
import logging
from pathlib import Path

import uvicorn
from aiogram import Bot
from aiogram.types import BotCommand, MenuButtonDefault, MenuButtonWebApp, WebAppInfo
from alembic import command
from alembic.config import Config

from . import config, notify, reminders
from .api import app
from .bot import make_dispatcher


def migrate() -> None:
    root = Path(__file__).parent.parent
    cfg = Config()
    cfg.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(cfg, "head")


async def setup_bot(bot: Bot) -> None:
    try:
        await bot.set_my_commands([BotCommand(command="menu", description="Asosiy menyu"),
                                   BotCommand(command="cancel", description="Amalni bekor qilish"),
                                   BotCommand(command="id", description="Telegram ID")])
        if config.WEBAPP_URL.startswith("https://"):
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                text="Ilova", web_app=WebAppInfo(url=config.WEBAPP_URL)))
        else:  # eski ilova tugmasini olib tashlaymiz
            await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
    except Exception as error:
        logging.warning("Bot sozlamasi o'rnatilmadi: %s", error)


async def run() -> None:
    server = uvicorn.Server(uvicorn.Config(app, host=config.HOST, port=config.PORT))
    if not (config.RUN_BOT and config.BOT_TOKEN):
        logging.warning("Bot o'chirilgan (RUN_BOT=0 yoki BOT_TOKEN yo'q). Faqat Mini App ishlaydi.")
        await server.serve()
        return
    bot = Bot(config.BOT_TOKEN)
    notify.set_bot(bot, asyncio.get_running_loop())
    await setup_bot(bot)
    tasks = [asyncio.create_task(make_dispatcher().start_polling(bot, handle_signals=False)),
             asyncio.create_task(reminders.loop(bot.send_message))]

    def report(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception():
            logging.error("Bot to'xtadi: %s", task.exception())
            server.should_exit = True

    for task in tasks:
        task.add_done_callback(report)
    try:
        await server.serve()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await bot.session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    migrate()
    asyncio.run(run())