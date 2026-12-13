"""Запуск одного бота. Вызывается из run.py. Ничего менять не нужно."""
import asyncio
import logging
import os
import sys
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage
import db
from common import RUNNING
from config import ADMIN_IDS

logging.basicConfig(level=logging.INFO)


async def _heartbeat(key):
    while True:
        await db.run("UPDATE bots SET last_seen=datetime('now') WHERE key=?", (key,))
        await asyncio.sleep(60)


async def _main(key, env, build, on_start):
    if not ADMIN_IDS:
        raise SystemExit("Откройте файл settings.env и впишите ADMIN_IDS (ваш Telegram ID из бота @userinfobot).")
    token = os.getenv(env, "")
    if not token:
        raise SystemExit(f"Откройте файл settings.env и впишите {env} (токен из @BotFather).")
    await db.init()
    bot = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
    try:
        me = await bot.get_me()
    except Exception as e:
        raise SystemExit(f"Токен не подошёл: {e}")
    await db.run("INSERT INTO bots(key,token,username,enabled,last_seen) VALUES(?,?,?,1,datetime('now')) "
                 "ON CONFLICT(key) DO UPDATE SET token=excluded.token, username=excluded.username, enabled=1, last_seen=datetime('now')",
                 (key, token, me.username))
    dp = Dispatcher(storage=MemoryStorage())
    for r in build():
        dp.include_router(r)
    RUNNING[key] = bot
    asyncio.create_task(_heartbeat(key))
    if on_start:
        try:
            await on_start()
        except Exception:
            logging.exception("Дополнительная часть (Mini App) не запустилась, бот продолжает работать без неё")
    logging.info("Бот %s запущен: @%s", key, me.username)
    await bot.delete_webhook(drop_pending_updates=False)
    await dp.start_polling(bot)


def start(key, env, build, on_start=None):
    try:
        asyncio.run(_main(key, env, build, on_start))
    except KeyboardInterrupt:
        sys.exit(0)
