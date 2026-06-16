import asyncio
import logging
import os
from datetime import datetime

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

# Загружаем переменные окружения из .env
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID_RAW = os.getenv("ADMIN_ID")
SOCKS5_PROXY = os.getenv("SOCKS5_PROXY")

if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN в .env")

if not ADMIN_ID_RAW:
    raise ValueError("Не найден ADMIN_ID в .env")

try:
    ADMIN_ID = int(ADMIN_ID_RAW)
except ValueError as error:
    raise ValueError("ADMIN_ID должен быть числом") from error

# Простое логирование в консоль
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

router = Router()

# Храним соответствие: сообщение админу -> пользователь
# Ключ: message_id в чате администратора
# Значение: user_id отправителя
admin_reply_map: dict[int, int] = {}


def get_user_id_from_reply(message: Message) -> int | None:
    """Ищем пользователя по цепочке reply (на случай ответа не на то сообщение)."""
    current = message.reply_to_message
    while current:
        user_id = admin_reply_map.get(current.message_id)
        if user_id:
            return user_id
        current = current.reply_to_message
    return None


def remember_user_message(admin_message_id: int, user_id: int) -> None:
    """Сохраняем связь сообщения у админа с пользователем."""
    admin_reply_map[admin_message_id] = user_id


@router.message(CommandStart())
async def start_handler(message: Message) -> None:
    # Если /start отправил админ, покажем короткую подсказку
    if message.from_user and message.from_user.id == ADMIN_ID:
        await message.answer(
            "Вы администратор этого бота.\n"
            "Отвечайте пользователям через reply на пересланные сообщения."
        )
        return

    await message.answer(
        "Hello! This is the channel's support bot.\n"
        "Type your message, and it will be forwarded to the administration."
    )


@router.message(F.from_user.id == ADMIN_ID, F.reply_to_message)
async def admin_reply_handler(message: Message, bot: Bot) -> None:
    # Админ отвечает через reply на ранее пересланное сообщение
    target_user_id = get_user_id_from_reply(message)

    if not target_user_id:
        await message.reply(
            "Не удалось определить пользователя для ответа.\n"
            "Ответьте на сообщение пользователя или на служебную подпись под ним."
        )
        return

    try:
        # Сначала уведомляем пользователя, что это ответ администрации
        await bot.send_message(target_user_id, "Message from the administration:")

        # Затем копируем ответ админа (текст, фото, видео, документ и т.д.)
        await bot.copy_message(
            chat_id=target_user_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        logger.info(
            "Ответ админа отправлен пользователю | admin_id=%s | user_id=%s",
            ADMIN_ID,
            target_user_id,
        )
    except TelegramForbiddenError:
        await message.reply("Пользователь заблокировал бота. Отправить ответ не удалось.")
    except TelegramBadRequest as error:
        await message.reply(f"Ошибка Telegram при отправке ответа: {error}")
    except Exception as error:
        logger.exception("Неизвестная ошибка при ответе пользователю: %s", error)
        await message.reply("Произошла непредвиденная ошибка при отправке ответа.")


@router.message()
async def user_message_handler(message: Message, bot: Bot) -> None:
    # Игнорируем все сообщения админа, кроме reply-ответов (они обрабатываются выше)
    if message.from_user and message.from_user.id == ADMIN_ID:
        return

    if not message.from_user:
        return

    user_id = message.from_user.id
    username = message.from_user.username or "без username"
    full_name = message.from_user.full_name
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    logger.info(
        "Сообщение от пользователя | user_id=%s | username=%s | name=%s | time=%s",
        user_id,
        username,
        full_name,
        now_str,
    )

    try:
        # Копируем сообщение админу (текст, фото, видео, документ и т.д.)
        sent_to_admin = await bot.copy_message(
            chat_id=ADMIN_ID,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        remember_user_message(sent_to_admin.message_id, user_id)

        # Отправляем служебную подпись ответом на сообщение пользователя
        info_message = await bot.send_message(
            ADMIN_ID,
            f"Пользователь: {full_name}\n"
            f"Username: @{username if username != 'без username' else 'нет'}\n"
            f"User ID: {user_id}\n"
            "Ответьте reply на это сообщение или на сообщение пользователя выше.",
            reply_to_message_id=sent_to_admin.message_id,
        )
        remember_user_message(info_message.message_id, user_id)

        await message.answer("Your message has been sent to the administration. Thank you!")
    except TelegramForbiddenError:
        logger.error("Бот не может написать администратору (возможно, чат не начат).")
        await message.answer(
            "We were unable to contact the administration at the moment. Please try again later.."
        )
    except TelegramBadRequest as error:
        logger.error("Ошибка Telegram при пересылке админу: %s", error)
        await message.answer("Error sending the message. Please try again later.")
    except Exception as error:
        logger.exception("Неизвестная ошибка при пересылке админу: %s", error)
        await message.answer("An unexpected error occurred. Please try again later.")


async def main() -> None:
    # Настраиваем SOCKS5-прокси, если он указан
    session = AiohttpSession(proxy=SOCKS5_PROXY) if SOCKS5_PROXY else AiohttpSession()
    bot = Bot(token=BOT_TOKEN, session=session)

    dp = Dispatcher()
    dp.include_router(router)

    logger.info("Бот запущен...")
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
