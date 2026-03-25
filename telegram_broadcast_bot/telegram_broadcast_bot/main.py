import asyncio
import json
import logging
import os
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
BOT_USERNAME = os.getenv("BOT_USERNAME", "")  # without @
TIMEZONE_NAME = os.getenv("TIMEZONE", "Europe/Helsinki")
TIMEZONE = ZoneInfo(TIMEZONE_NAME)

if not TOKEN:
    raise ValueError("BOT_TOKEN not found in environment variables.")
if not ADMIN_ID:
    raise ValueError("ADMIN_ID not found in environment variables.")

bot = Bot(token=TOKEN)
dp = Dispatcher()

DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)

GROUPS_FILE = DATA_DIR / "groups.json"
SCHEDULE_FILE = DATA_DIR / "schedule.json"


def load_groups() -> list[int]:
    if not GROUPS_FILE.exists():
        return []
    try:
        data = json.loads(GROUPS_FILE.read_text(encoding="utf-8"))
        return [int(x) for x in data]
    except Exception:
        return []


def save_groups(groups: list[int]) -> None:
    GROUPS_FILE.write_text(json.dumps(groups, ensure_ascii=False, indent=2), encoding="utf-8")


def add_group(chat_id: int) -> None:
    groups = load_groups()
    if chat_id not in groups:
        groups.append(chat_id)
        save_groups(groups)


def remove_group(chat_id: int) -> None:
    groups = load_groups()
    if chat_id in groups:
        groups.remove(chat_id)
        save_groups(groups)


def is_admin(message: Message) -> bool:
    return bool(message.from_user and message.from_user.id == ADMIN_ID)


def contact_keyboard() -> InlineKeyboardMarkup:
    if BOT_USERNAME:
        url = f"https://t.me/{BOT_USERNAME}?start=from_group"
    else:
        url = "https://t.me/"
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Написать в личку", url=url)]]
    )


def load_schedule() -> dict | None:
    if not SCHEDULE_FILE.exists():
        return None
    try:
        return json.loads(SCHEDULE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_schedule(schedule_data: dict) -> None:
    SCHEDULE_FILE.write_text(
        json.dumps(schedule_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def clear_schedule() -> None:
    if SCHEDULE_FILE.exists():
        SCHEDULE_FILE.unlink()


async def send_broadcast_once(broadcast_text: str) -> tuple[int, int, list[int]]:
    groups = load_groups()
    sent = 0
    failed = 0
    bad_groups = []

    for chat_id in groups:
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=broadcast_text,
                reply_markup=contact_keyboard(),
            )
            sent += 1
            await asyncio.sleep(0.5)
        except Exception as e:
            logging.exception("Failed to send to group %s: %s", chat_id, e)
            failed += 1
            bad_groups.append(chat_id)

    return sent, failed, bad_groups


async def scheduler_loop():
    while True:
        try:
            schedule_data = load_schedule()
            if schedule_data and not schedule_data.get("sent", False):
                send_at_str = schedule_data.get("send_at")
                text = schedule_data.get("text", "")

                if send_at_str and text:
                    send_at = datetime.fromisoformat(send_at_str)
                    now = datetime.now(TIMEZONE)

                    if now >= send_at:
                        sent, failed, bad_groups = await send_broadcast_once(text)

                        schedule_data["sent"] = True
                        save_schedule(schedule_data)

                        report = (
                            "Запланированная рассылка выполнена.\n"
                            f"Время отправки: {send_at.strftime('%Y-%m-%d %H:%M')}\n"
                            f"Успешно: {sent}\n"
                            f"Ошибок: {failed}"
                        )
                        if bad_groups:
                            report += "\nПроблемные группы:\n" + "\n".join(str(g) for g in bad_groups)

                        await bot.send_message(ADMIN_ID, report)
                        clear_schedule()
        except Exception as e:
            logging.exception("Error in scheduler_loop: %s", e)

        await asyncio.sleep(15)


@dp.message(CommandStart())
async def start_cmd(message: Message):
    text = (
        "Здравствуйте!\n\n"
        "Напишите сюда ваш вопрос по электрике или обслуживанию кондиционеров, "
        "и сообщение будет передано мастеру."
    )
    await message.answer(text)


@dp.message(Command("myid"))
async def myid_cmd(message: Message):
    await message.answer(f"Ваш ID: {message.from_user.id}")


@dp.message(Command("help"))
async def help_cmd(message: Message):
    if is_admin(message):
        await message.answer(
            "Команды администратора:\n"
            "/schedule ГГГГ-ММ-ДД ЧЧ:ММ текст — запланировать одноразовую рассылку\n"
            "/scheduled — показать текущую запланированную рассылку\n"
            "/cancel_schedule — отменить рассылку\n"
            "/groups — показать список групп\n"
            "/reply USER_ID текст — ответить пользователю\n"
            "/post_example — отправить пример рекламного поста сюда\n"
            "/myid — показать ваш ID\n\n"
            "Команды в группе:\n"
            "/activate — зарегистрировать группу для рассылки\n"
            "/deactivate — убрать группу из рассылки"
        )
    else:
        await message.answer("Напишите сюда ваше сообщение, и оно уйдёт мастеру.")


@dp.message(Command("activate"), F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def activate_group(message: Message):
    add_group(message.chat.id)
    await message.reply("Группа добавлена в список рассылки.")


@dp.message(Command("deactivate"), F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def deactivate_group(message: Message):
    remove_group(message.chat.id)
    await message.reply("Группа убрана из списка рассылки.")


@dp.message(Command("groups"))
async def groups_cmd(message: Message):
    if not is_admin(message):
        return

    groups = load_groups()
    if not groups:
        await message.answer("Список групп пуст.")
        return

    text = "Сохранённые группы:\n" + "\n".join(str(g) for g in groups)
    await message.answer(text)


@dp.message(Command("post_example"))
async def post_example(message: Message):
    if not is_admin(message):
        return

    post_text = (
        "⚡ Работа с электрикой в вашем доме\n"
        "❄️ Обслуживание кондиционеров\n\n"
        "• диагностика\n"
        "• мелкий и средний ремонт\n"
        "• профилактика и обслуживание\n\n"
        "Напишите в личку боту — передам ваш запрос мастеру."
    )
    await message.answer(post_text, reply_markup=contact_keyboard())


@dp.message(Command("schedule"))
async def schedule_cmd(message: Message):
    if not is_admin(message):
        return

    parts = message.text.split(maxsplit=3)
    if len(parts) < 4:
        await message.answer(
            "Использование:\n"
            "/schedule 2026-03-25 18:30 ваш текст сообщения"
        )
        return

    date_part = parts[1]
    time_part = parts[2]
    text_part = parts[3]

    try:
        send_at = datetime.strptime(f"{date_part} {time_part}", "%Y-%m-%d %H:%M").replace(tzinfo=TIMEZONE)
    except ValueError:
        await message.answer("Неверный формат даты/времени. Пример: 2026-03-25 18:30")
        return

    now = datetime.now(TIMEZONE)
    if send_at <= now:
        await message.answer("Это время уже прошло. Укажите дату и время в будущем.")
        return

    schedule_data = {
        "send_at": send_at.isoformat(),
        "text": text_part,
        "sent": False,
    }
    save_schedule(schedule_data)

    await message.answer(
        "Рассылка запланирована.\n"
        f"Дата и время: {send_at.strftime('%Y-%m-%d %H:%M')} ({TIMEZONE_NAME})\n\n"
        f"Текст:\n{text_part}"
    )


@dp.message(Command("scheduled"))
async def scheduled_cmd(message: Message):
    if not is_admin(message):
        return

    schedule_data = load_schedule()
    if not schedule_data:
        await message.answer("Сейчас нет запланированной рассылки.")
        return

    send_at = datetime.fromisoformat(schedule_data["send_at"])
    text = schedule_data.get("text", "")
    sent = schedule_data.get("sent", False)
    status = "выполнена" if sent else "ожидает отправки"

    await message.answer(
        f"Статус: {status}\n"
        f"Дата и время: {send_at.strftime('%Y-%m-%d %H:%M')} ({TIMEZONE_NAME})\n\n"
        f"Текст:\n{text}"
    )


@dp.message(Command("cancel_schedule"))
async def cancel_schedule_cmd(message: Message):
    if not is_admin(message):
        return

    schedule_data = load_schedule()
    if not schedule_data:
        await message.answer("Нет активной запланированной рассылки.")
        return

    clear_schedule()
    await message.answer("Запланированная рассылка отменена.")


@dp.message(Command("reply"))
async def reply_cmd(message: Message):
    if not is_admin(message):
        return

    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Использование: /reply USER_ID текст")
        return

    try:
        user_id = int(parts[1])
    except ValueError:
        await message.answer("USER_ID должен быть числом.")
        return

    text = parts[2]

    try:
        await bot.send_message(user_id, f"Ответ мастера:\n\n{text}")
        await message.answer("Ответ отправлен пользователю.")
    except Exception as e:
        logging.exception("Error replying to user: %s", e)
        await message.answer("Не удалось отправить ответ пользователю.")


@dp.message(F.chat.type == ChatType.PRIVATE, ~F.text.startswith("/"))
async def private_messages(message: Message):
    user = message.from_user
    username = f"@{user.username}" if user.username else "без username"

    header = (
        "📩 Новое сообщение от пользователя\n\n"
        f"Имя: {user.full_name}\n"
        f"Username: {username}\n"
        f"User ID: {user.id}\n\n"
    )

    if message.text:
        await bot.send_message(
            ADMIN_ID,
            header + f"Текст:\n{message.text}\n\nОтветить:\n/reply {user.id} ваш_ответ",
        )
        await message.answer("Спасибо. Ваше сообщение передано мастеру.")
        return

    if message.photo:
        await bot.send_message(
            ADMIN_ID,
            header + f"Фото от пользователя.\nОтветить:\n/reply {user.id} ваш_ответ",
        )
        await bot.copy_message(
            chat_id=ADMIN_ID,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        await message.answer("Фото передано мастеру.")
        return

    if message.document:
        await bot.send_message(
            ADMIN_ID,
            header + f"Документ от пользователя.\nОтветить:\n/reply {user.id} ваш_ответ",
        )
        await bot.copy_message(
            chat_id=ADMIN_ID,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        await message.answer("Документ передан мастеру.")
        return

    await bot.send_message(
        ADMIN_ID,
        header + f"Сообщение нестандартного типа.\nОтветить:\n/reply {user.id} ваш_ответ",
    )
    await bot.copy_message(
        chat_id=ADMIN_ID,
        from_chat_id=message.chat.id,
        message_id=message.message_id,
    )
    await message.answer("Сообщение передано мастеру.")


async def main():
    me = await bot.get_me()
    logging.info("Бот запущен как @%s", me.username)

    asyncio.create_task(scheduler_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
