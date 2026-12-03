import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.redis import RedisStorage
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Run the Telegram bot (long polling). Shares the Django ORM; logic stays in services."

    def handle(self, *args, **opts):
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError("TELEGRAM_BOT_TOKEN is not set")
        from apps.bot.handlers import router

        logging.basicConfig(level=logging.INFO)

        async def main():
            bot = Bot(settings.TELEGRAM_BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
            dp = Dispatcher(storage=RedisStorage.from_url(settings.REDIS_URL))
            dp.include_router(router)
            await dp.start_polling(bot)

        asyncio.run(main())
