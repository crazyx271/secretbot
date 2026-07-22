from __future__ import annotations

import asyncio
import logging
import os
import random
from html import escape

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.client.default import DefaultBotProperties
from dotenv import load_dotenv

from database import Database

router = Router()
db: Database
ADMIN_ID = 5826884420

GENDERS = {"male": "Мужской", "female": "Женский", "other": "Другой"}
HAND_SIGNS = ["👍", "👎", "👌", "✌️", "🤞", "🤟", "🤘", "🤙", "👈", "👉", "☝️", "🖐️"]
LOCATIONS = {
    "ru": ("🇷🇺 Россия", ["Москва", "Санкт-Петербург", "Казань", "Екатеринбург", "Новосибирск", "Краснодар", "Ростов-на-Дону"]),
    "kz": ("🇰🇿 Казахстан", ["Алматы", "Астана", "Шымкент", "Караганда"]),
    "by": ("🇧🇾 Беларусь", ["Минск", "Гомель", "Брест", "Гродно"]),
    "ua": ("🇺🇦 Украина", ["Киев", "Харьков", "Одесса", "Днепр", "Львов"]),
    "uz": ("🇺🇿 Узбекистан", ["Ташкент", "Самарканд", "Бухара"]),
    "ge": ("🇬🇪 Грузия", ["Тбилиси", "Батуми", "Кутаиси"]),
    "am": ("🇦🇲 Армения", ["Ереван", "Гюмри", "Ванадзор"]),
    "az": ("🇦🇿 Азербайджан", ["Баку", "Гянджа", "Сумгаит"]),
}


class Profile(StatesGroup):
    gender = State()
    country = State()
    city = State()
    verification = State()


class Search(StatesGroup):
    gender = State()
    country = State()
    city = State()


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="🔎 Найти собеседника"), KeyboardButton(text="⏹ Завершить")],
        [KeyboardButton(text="🤝 Обменяться контактами"), KeyboardButton(text="👤 Моя анкета")],
        [KeyboardButton(text="🚨 Пожаловаться")],
    ], resize_keyboard=True)


def choices(items: list[tuple[str, str]], prefix: str) -> InlineKeyboardMarkup:
    buttons = [InlineKeyboardButton(text=label, callback_data=f"{prefix}:{value}") for value, label in items]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[i:i + 2] for i in range(0, len(buttons), 2)])


def country_keyboard(prefix: str, include_any: bool = False) -> InlineKeyboardMarkup:
    items = [(code, data[0]) for code, data in LOCATIONS.items()]
    if include_any:
        items.insert(0, ("any", "🌍 Любая страна"))
    return choices(items, prefix)


def city_keyboard(country_code: str, prefix: str, include_any: bool = False) -> InlineKeyboardMarkup:
    items = [(str(index), city) for index, city in enumerate(LOCATIONS[country_code][1])]
    if include_any:
        items.insert(0, ("any", "🏙 Любой город"))
    return choices(items, prefix)


async def show_profile(message: Message) -> None:
    user = await db.get_user(message.from_user.id)
    if not user:
        await message.answer("Сначала создайте анкету: /start")
        return
    username = f"@{user['username']}" if user["username"] else "не установлен"
    verification = ""
    if user["gender"] == "female":
        labels = {"approved": "✅ подтверждена", "pending": "⏳ ожидает проверки", "rejected": "❌ отклонена"}
        verification = f"\nПроверка: {labels.get(user['verification_status'], '⏳ требуется')}"
    await message.answer(
        f"<b>Ваша анкета</b>\nПол: {GENDERS[user['gender']]}\nСтрана: {escape(user['country'])}\nГород: {escape(user['city'])}\nUsername: {username}{verification}\n\n/change — изменить анкету",
        reply_markup=main_keyboard(),
    )


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, bot: Bot) -> None:
    is_new = await db.register_visitor(
        message.from_user.id,
        message.from_user.username,
        message.from_user.full_name,
    )
    if is_new and ADMIN_ID:
        username = f"@{message.from_user.username}" if message.from_user.username else "не установлен"
        try:
            await bot.send_message(
                ADMIN_ID,
                "🆕 <b>Новый пользователь в боте</b>\n\n"
                f"Имя: {escape(message.from_user.full_name)}\n"
                f"Username: {username}\n"
                f"ID: <code>{message.from_user.id}</code>",
            )
        except Exception:
            logging.exception("Could not notify admin about user %s", message.from_user.id)
    existing = await db.get_user(message.from_user.id)
    if existing:
        await db.update_username(message.from_user.id, message.from_user.username)
        note = "\nВаша женская анкета пока не подтверждена. Для проверки нажмите /verify." if existing["gender"] == "female" and existing["verification_status"] != "approved" else ""
        await message.answer(f"С возвращением! Выберите действие.{note}", reply_markup=main_keyboard())
        return
    await state.set_state(Profile.gender)
    await message.answer(
        "✨ <b>Добро пожаловать в пространство настоящих знакомств!</b>\n\n"
        "Здесь можно безопасно и анонимно общаться со случайными людьми, выбирать пол, страну и город собеседника, а при взаимной симпатии — обменяться Telegram-контактами.\n\n"
        "✅ Женские анкеты проходят ручную видеопроверку, поэтому в поиске участвуют только подтверждённые девушки.\n"
        "🔒 Ваш контакт никто не увидит без вашего согласия.\n\nСоздадим анкету. Укажите ваш пол:",
        reply_markup=choices(list(GENDERS.items()), "profile_gender"),
    )


@router.message(Command("change"))
async def change_profile(message: Message, state: FSMContext) -> None:
    if await db.get_partner(message.from_user.id) or await db.is_queued(message.from_user.id):
        await message.answer("Сначала завершите диалог или поиск командой /stop.")
        return
    await state.set_state(Profile.gender)
    await message.answer("Укажите ваш пол:", reply_markup=choices(list(GENDERS.items()), "profile_gender"))


@router.callback_query(Profile.gender, F.data.startswith("profile_gender:"))
async def profile_gender(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(gender=callback.data.split(":", 1)[1])
    await state.set_state(Profile.country)
    await callback.message.edit_text("Выберите вашу страну:", reply_markup=country_keyboard("profile_country"))
    await callback.answer()


@router.callback_query(Profile.country, F.data.startswith("profile_country:"))
async def profile_country(callback: CallbackQuery, state: FSMContext) -> None:
    code = callback.data.split(":", 1)[1]
    await state.update_data(country_code=code, country=LOCATIONS[code][0].split(" ", 1)[1])
    await state.set_state(Profile.city)
    await callback.message.edit_text("Выберите ваш город:", reply_markup=city_keyboard(code, "profile_city"))
    await callback.answer()


@router.callback_query(Profile.city, F.data.startswith("profile_city:"))
async def profile_city(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    city = LOCATIONS[data["country_code"]][1][int(callback.data.split(":", 1)[1])]
    await db.upsert_user(callback.from_user.id, callback.from_user.username, data["gender"], data["country"], city)
    if data["gender"] == "female":
        sign = random.choice(HAND_SIGNS)
        await state.update_data(verification_sign=sign)
        await state.set_state(Profile.verification)
        await callback.message.edit_text(
            f"🎥 <b>Подтверждение анкеты</b>\n\nЗапишите и отправьте сюда видеокружок, где хорошо видно ваше лицо, и покажите рукой этот жест: {sign}\n\nОбычное видео или файл не подойдут. Запись увидит только администратор."
        )
    else:
        await state.clear()
        await callback.message.edit_text("Анкета сохранена. Теперь можно начать поиск!", reply_markup=None)
        await callback.message.answer("Выберите действие:", reply_markup=main_keyboard())
    await callback.answer()


@router.message(Profile.verification, F.video_note)
async def verification_video(message: Message, state: FSMContext, bot: Bot) -> None:
    if not ADMIN_ID:
        await message.answer("Проверка временно недоступна: администратор ещё не настроен. Попробуйте позже.")
        return
    data = await state.get_data()
    sign = data["verification_sign"]
    username = f"@{message.from_user.username}" if message.from_user.username else "не установлен"
    await bot.send_message(
        ADMIN_ID,
        f"🛡 <b>Новая женская анкета на проверку</b>\nID: <code>{message.from_user.id}</code>\nUsername: {username}\nЗадание: {sign}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"verify:approve:{message.from_user.id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"verify:reject:{message.from_user.id}"),
        ]]),
    )
    await message.copy_to(ADMIN_ID)
    await state.clear()
    await message.answer("Кружок отправлен администратору. Мы сообщим о результате проверки.", reply_markup=main_keyboard())


@router.message(Profile.verification)
async def verification_wrong_format(message: Message) -> None:
    await message.answer("Нужен именно видеокружок Telegram. Зажмите значок камеры справа от поля ввода и запишите его.")


@router.message(Command("verify"))
async def restart_verification(message: Message, state: FSMContext) -> None:
    user = await db.get_user(message.from_user.id)
    if not user or user["gender"] != "female":
        await message.answer("Видеопроверка нужна только для женских анкет.")
        return
    if user["verification_status"] == "approved":
        await message.answer("Ваша анкета уже подтверждена ✅")
        return
    sign = random.choice(HAND_SIGNS)
    await state.set_state(Profile.verification)
    await state.update_data(verification_sign=sign)
    await db.set_verification(message.from_user.id, "pending")
    await message.answer(f"Запишите видеокружок, где видно ваше лицо, и покажите рукой этот жест: {sign}")


@router.callback_query(F.data.startswith("verify:"))
async def verification_decision(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Эта кнопка доступна только администратору.", show_alert=True)
        return
    _, decision, raw_user_id = callback.data.split(":")
    user_id = int(raw_user_id)
    status = "approved" if decision == "approve" else "rejected"
    await db.set_verification(user_id, status)
    if status == "approved":
        user_text = "✅ Ваша анкета подтверждена! Теперь вы можете участвовать в поиске."
        admin_text = "✅ Анкета подтверждена"
    else:
        user_text = "❌ Видеопроверка не пройдена. Заполните анкету заново через /change и отправьте новый кружок."
        admin_text = "❌ Анкета отклонена"
    try:
        await bot.send_message(user_id, user_text, reply_markup=main_keyboard())
    except Exception:
        logging.exception("Could not notify verification user %s", user_id)
    await callback.message.edit_text(callback.message.html_text + f"\n\n<b>{admin_text}</b>")
    await callback.answer("Решение сохранено")


@router.message(Command("profile"))
@router.message(F.text == "👤 Моя анкета")
async def profile(message: Message) -> None:
    await show_profile(message)


@router.message(Command("search"))
@router.message(F.text == "🔎 Найти собеседника")
async def search_start(message: Message, state: FSMContext) -> None:
    user = await db.get_user(message.from_user.id)
    if not user:
        await message.answer("Сначала создайте анкету: /start")
        return
    if user["gender"] == "female" and user["verification_status"] != "approved":
        status_text = "ещё рассматривается" if user["verification_status"] == "pending" else "не прошла проверку"
        await message.answer(f"Ваша анкета {status_text}. До подтверждения поиск недоступен.")
        return
    if await db.get_partner(message.from_user.id):
        await message.answer("Вы уже общаетесь. Сначала завершите диалог: /stop")
        return
    if await db.is_queued(message.from_user.id):
        await message.answer("Поиск уже идёт. Для отмены нажмите «Завершить».")
        return
    await state.set_state(Search.gender)
    items = [("any", "Любой"), *GENDERS.items()]
    await message.answer("Кого искать по полу?", reply_markup=choices(items, "search_gender"))


@router.callback_query(Search.gender, F.data.startswith("search_gender:"))
async def search_gender(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(gender_filter=callback.data.split(":", 1)[1])
    await state.set_state(Search.country)
    await callback.message.edit_text("Выберите страну для поиска:", reply_markup=country_keyboard("search_country", include_any=True))
    await callback.answer()


@router.callback_query(Search.country, F.data.startswith("search_country:"))
async def search_country(callback: CallbackQuery, state: FSMContext) -> None:
    code = callback.data.split(":", 1)[1]
    if code == "any":
        await state.update_data(country_code=None, country_filter=None)
        await state.set_state(Search.city)
        await callback.message.edit_text("При любой стране город также будет любым. Начать поиск?", reply_markup=choices([("any", "🔎 Начать поиск")], "search_city"))
    else:
        await state.update_data(country_code=code, country_filter=LOCATIONS[code][0].split(" ", 1)[1])
        await state.set_state(Search.city)
        await callback.message.edit_text("Выберите город для поиска:", reply_markup=city_keyboard(code, "search_city", include_any=True))
    await callback.answer()


@router.callback_query(Search.city, F.data.startswith("search_city:"))
async def search_city(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    city_value = callback.data.split(":", 1)[1]
    city = None if city_value == "any" else LOCATIONS[data["country_code"]][1][int(city_value)]
    await state.clear()
    match = await db.enqueue_and_match(callback.from_user.id, data["gender_filter"], data["country_filter"], city)
    if not match:
        await callback.message.edit_text("🔎 Ищу подходящего собеседника…\nМожно отменить поиск командой /stop.")
        await callback.message.answer("Поиск запущен.", reply_markup=main_keyboard())
        await callback.answer()
        return
    text = "✅ Собеседник найден! Пишите сюда — сообщения будут анонимно пересланы.\n\n/stop — закончить, /share — обменяться контактами, /report — жалоба."
    await bot.send_message(match.first_id, text, reply_markup=main_keyboard())
    await bot.send_message(match.second_id, text, reply_markup=main_keyboard())
    await callback.answer()


@router.message(Command("stop"))
@router.message(F.text == "⏹ Завершить")
async def stop(message: Message, state: FSMContext, bot: Bot) -> None:
    await state.clear()
    if await db.is_queued(message.from_user.id):
        await db.leave_queue(message.from_user.id)
        await message.answer("Поиск отменён.", reply_markup=main_keyboard())
        return
    partner = await db.end_chat(message.from_user.id)
    if partner:
        await message.answer("Диалог завершён. Можно начать новый поиск.", reply_markup=main_keyboard())
        await bot.send_message(partner, "Собеседник завершил диалог.", reply_markup=main_keyboard())
    else:
        await message.answer("Сейчас вы не в диалоге и не в очереди.", reply_markup=main_keyboard())


@router.message(Command("share"))
@router.message(F.text == "🤝 Обменяться контактами")
async def share(message: Message, bot: Bot) -> None:
    await db.update_username(message.from_user.id, message.from_user.username)
    if not message.from_user.username:
        await message.answer("У вас нет @username. Установите его в настройках Telegram и повторите /share.")
        return
    status, partner = await db.request_share(message.from_user.id)
    if status == "no_chat":
        await message.answer("Сначала найдите собеседника.")
    elif status == "waiting":
        await message.answer("Предложение отправлено. Контакты откроются, только если собеседник тоже согласится.")
        await bot.send_message(partner, "Собеседник хочет обменяться контактами. Если согласны, нажмите /share.")
    else:
        partner_user = await db.get_user(partner)
        if not partner_user["username"]:
            await message.answer("Собеседник согласился, но у него пока нет @username. Попросил его установить.")
            await bot.send_message(partner, "Установите @username в настройках Telegram и снова нажмите /share.")
            return
        await message.answer(f"Взаимный мэтч! Контакт собеседника: @{partner_user['username']}")
        await bot.send_message(partner, f"Взаимный мэтч! Контакт собеседника: @{message.from_user.username}")


@router.message(Command("report"))
@router.message(F.text == "🚨 Пожаловаться")
async def report(message: Message, bot: Bot) -> None:
    partner = await db.report_and_block(message.from_user.id)
    if partner is None:
        await message.answer("Жалобу можно отправить только во время диалога.")
        return
    await message.answer("Жалоба сохранена, пользователь заблокирован для ваших будущих поисков.", reply_markup=main_keyboard())
    await bot.send_message(partner, "Диалог завершён собеседником.", reply_markup=main_keyboard())


@router.message(Command("help"))
async def help_message(message: Message) -> None:
    await message.answer("Создайте анкету через /start, затем нажмите «Найти собеседника».\n\n/stop — закончить диалог\n/share — взаимно открыть контакты\n/report — жалоба и блокировка\n/profile — анкета\n/verify — видеопроверка женской анкеты")


@router.message(Command("admin_test"))
async def admin_test(message: Message) -> None:
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer("✅ Уведомления администратора настроены и работают.")


@router.message(Command("all_mess"))
async def broadcast_to_all(message: Message, bot: Bot) -> None:
    if message.from_user.id != ADMIN_ID:
        return
    text = message.text.partition(" ")[2].strip() if message.text else ""
    if not text:
        await message.answer("Использование: <code>/all_mess текст сообщения</code>")
        return

    user_ids = await db.get_all_visitor_ids()
    recipients = [user_id for user_id in user_ids if user_id != ADMIN_ID]
    if not recipients:
        await message.answer("В базе пока нет пользователей для рассылки.")
        return

    progress = await message.answer(f"📨 Начинаю рассылку для {len(recipients)} пользователей…")
    delivered = 0
    failed = 0
    for user_id in recipients:
        try:
            await bot.send_message(user_id, text, parse_mode=None)
            delivered += 1
        except Exception:
            failed += 1
            logging.warning("Broadcast delivery failed for user %s", user_id)
        await asyncio.sleep(0.05)

    await progress.edit_text(
        f"✅ Рассылка завершена.\n\nДоставлено: {delivered}\nНе доставлено: {failed}\nВсего получателей: {len(recipients)}"
    )


@router.message()
async def relay(message: Message, bot: Bot) -> None:
    partner = await db.get_partner(message.from_user.id)
    if not partner:
        await message.answer("Выберите действие в меню или начните поиск: /search", reply_markup=main_keyboard())
        return
    try:
        await message.copy_to(partner["partner_id"])
    except Exception:
        logging.exception("Could not relay message from %s", message.from_user.id)
        await message.answer("Не удалось переслать это сообщение.")


async def main() -> None:
    global db
    load_dotenv()
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN is missing. Copy .env.example to .env and add the bot token.")
    db = Database(os.getenv("DATABASE_PATH", "chat_bot.sqlite3"))
    await db.init()
    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        await bot.send_message(ADMIN_ID, "🟢 Бот запущен. Уведомления о новых пользователях работают.")
    except Exception as error:
        raise RuntimeError(
            "Could not send a startup message to ADMIN_ID. Check the ID and open the bot from the admin account first."
        ) from error
    await bot.set_my_commands([
        BotCommand(command="start", description="Запустить бота"),
        BotCommand(command="search", description="Начать поиск"),
        BotCommand(command="stop", description="Завершить диалог или поиск"),
        BotCommand(command="profile", description="Моя анкета"),
        BotCommand(command="verify", description="Подтвердить женскую анкету"),
        BotCommand(command="share", description="Обменяться контактами"),
        BotCommand(command="report", description="Пожаловаться"),
        BotCommand(command="help", description="Помощь"),
    ])
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
