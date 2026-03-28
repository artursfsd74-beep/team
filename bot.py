# ============================================================
#   КОНФИГУРАЦИЯ — все настройки задаются в файле config.py
# ============================================================

import asyncio
import logging
from datetime import datetime

import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from config import (
    ADMIN_CONTACTS,
    ADMIN_IDS,
    ADMIN_PASSWORD,
    CHANNEL_ID,
    CHANNEL_LINK,
    CHANNEL_NAME,
    CHAT_ID,
    CHAT_LINK,
    CHAT_NAME,
    BOT_TOKEN,
    GUARANTORS,
    MANUAL_PAGES,
    PARSER_URL,
)

# ============================================================
#                        КОД БОТА
# ============================================================

logging.basicConfig(level=logging.INFO)

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher(storage=MemoryStorage())

DB_PATH = "workers.db"




# ── FSM ──────────────────────────────────────────────────────
class AdminStates(StatesGroup):
    waiting_password = State()
    waiting_worker_id = State()
    edit_clients = State()
    edit_payout = State()


# ── БД ───────────────────────────────────────────────────────
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS workers (
                user_id     INTEGER PRIMARY KEY,
                username    TEXT,
                join_date   TEXT,
                clients     INTEGER DEFAULT 0,
                deals       INTEGER DEFAULT 0,
                payout      REAL    DEFAULT 0.0
            )
        """)
        await db.commit()


async def get_worker(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT * FROM workers WHERE user_id = ?", (user_id,)
        ) as cur:
            return await cur.fetchone()


async def register_worker(user_id: int, username: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT OR IGNORE INTO workers (user_id, username, join_date)
               VALUES (?, ?, ?)""",
            (user_id, username or "unknown", datetime.now().strftime("%d.%m.%Y")),
        )
        await db.commit()


async def update_worker_field(user_id: int, field: str, value):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE workers SET {field} = ? WHERE user_id = ?", (value, user_id)
        )
        await db.commit()


async def get_all_workers():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT * FROM workers") as cur:
            return await cur.fetchall()


# ── КЛАВИАТУРЫ ───────────────────────────────────────────────
def kb_main():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика",          callback_data="stats")],
        [InlineKeyboardButton(text="💼 Начать работу",       callback_data="work")],
        [InlineKeyboardButton(text="📩 Связаться с админом", callback_data="contact")],
        [InlineKeyboardButton(text="💰 Выплаты",             callback_data="payouts")],
        [InlineKeyboardButton(text="📚 Мануалы",             callback_data="manual_0")],
        [InlineKeyboardButton(text="🔍 Парсер",              callback_data="parser")],
    ])


def kb_reply():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Статистика"),    KeyboardButton(text="💼 Начать работу")],
            [KeyboardButton(text="📩 Связь с админом"), KeyboardButton(text="💰 Выплаты")],
            [KeyboardButton(text="📚 Мануалы"),        KeyboardButton(text="🔍 Парсер")],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def kb_back(target="main"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ Назад", callback_data=target)]
    ])


def kb_manual(page: int):
    buttons = []
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Назад", callback_data=f"manual_{page - 1}"))
    if page < len(MANUAL_PAGES) - 1:
        nav.append(InlineKeyboardButton(text="Вперёд ▶️", callback_data=f"manual_{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def kb_work():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎮 PlayRock",   callback_data="service_playrock")],
        [InlineKeyboardButton(text="💳 FunPay",     callback_data="service_funpay")],
        [InlineKeyboardButton(text="🔒 Стандартный", callback_data="service_standard")],
        [InlineKeyboardButton(text="💎 GetGems",    callback_data="service_getgems")],
        [InlineKeyboardButton(text="◀️ Назад",      callback_data="main")],
    ])


def kb_service(service: str):
    bots = GUARANTORS.get(service, [])
    buttons = [
        [InlineKeyboardButton(text=f"🤖 {b}", url=f"https://t.me/{b.lstrip('@')}")]
        for b in bots
    ]
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="work")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def kb_admin_panel():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👥 Список воркеров",       callback_data="adm_list")],
        [InlineKeyboardButton(text="✏️ Изменить клиентов",     callback_data="adm_edit_clients")],
        [InlineKeyboardButton(text="💸 Изменить выплату",      callback_data="adm_edit_payout")],
        [InlineKeyboardButton(text="🚪 Выйти",                 callback_data="adm_exit")],
    ])


# ── ХЕЛПЕРЫ ──────────────────────────────────────────────────
SERVICE_NAMES = {
    "playrock": "🎮 PlayRock",
    "funpay":   "💳 FunPay",
    "standard": "🔒 Стандартный",
    "getgems":  "💎 GetGems",
}


def days_since(date_str: str) -> int:
    try:
        joined = datetime.strptime(date_str, "%d.%m.%Y")
        return (datetime.now() - joined).days
    except Exception:
        return 0


# ── ПРОВЕРКА ПОДПИСКИ ─────────────────────────────────────────
async def check_subscription(user_id: int) -> bool:
    """Проверяет подписку на канал и чат. Возвращает True если подписан на оба."""
    try:
        ch = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        if ch.status in ("left", "kicked", "banned"):
            return False
    except Exception:
        return False
    try:
        cm = await bot.get_chat_member(chat_id=CHAT_ID, user_id=user_id)
        if cm.status in ("left", "kicked", "banned"):
            return False
    except Exception:
        return False
    return True


def kb_subscribe():
    """Клавиатура с кнопками подписки и проверки."""
    buttons = []
    if CHANNEL_LINK and CHANNEL_LINK.startswith("https://"):
        buttons.append([InlineKeyboardButton(text=CHANNEL_NAME or "📢 Канал", url=CHANNEL_LINK)])
    if CHAT_LINK and CHAT_LINK.startswith("https://"):
        buttons.append([InlineKeyboardButton(text=CHAT_NAME or "💬 Чат", url=CHAT_LINK)])
    buttons.append([InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ── СТАРТ ────────────────────────────────────────────────────
@dp.message(Command("start"))
async def cmd_start(message: Message):
    # Проверка подписки
    if not await check_subscription(message.from_user.id):
        await message.answer(
            "👋 <b>Добро пожаловать!</b>\n\n"
            "⚠️ Для использования бота необходимо подписаться на наш канал и чат.\n\n"
            "После подписки нажми кнопку <b>✅ Я подписался</b>.",
            reply_markup=kb_subscribe()
        )
        return

    await register_worker(message.from_user.id, message.from_user.username)

    await message.answer(
        "👋 <b>Добро пожаловать в команду!</b>\n\n"
        "🚀 Ты попал в систему управления гарант-ботами.\n"
        "Здесь ты найдёшь всё необходимое для работы:\n"
        "инструменты, статистику, мануалы и выплаты.\n\n"
        "💡 Выбери нужный раздел ниже и приступай к работе!",
        reply_markup=kb_main()
    )


@dp.callback_query(F.data == "check_sub")
async def cb_check_sub(call: CallbackQuery):
    if not await check_subscription(call.from_user.id):
        await call.answer(
            "❌ Ты ещё не подписался на все каналы!",
            show_alert=True
        )
        return

    await register_worker(call.from_user.id, call.from_user.username)

    await call.message.delete()
    await call.message.answer(
        "✅ <b>Подписка подтверждена!</b>\n\n"
        "👋 <b>Добро пожаловать в команду!</b>\n\n"
        "🚀 Ты попал в систему управления гарант-ботами.\n"
        "Здесь ты найдёшь всё необходимое для работы:\n"
        "инструменты, статистику, мануалы и выплаты.\n\n"
        "💡 Выбери нужный раздел ниже и приступай к работе!",
        reply_markup=kb_main()
    )


# ── ОБРАБОТЧИКИ ВСТРОЕННОЙ КЛАВИАТУРЫ ────────────────────────
@dp.message(F.text == "📊 Статистика")
async def reply_stats(message: Message):
    worker = await get_worker(message.from_user.id)
    if not worker:
        await message.answer("Ты не зарегистрирован. Нажми /start.")
        return
    _, username, join_date, clients, deals, payout = worker
    days = days_since(join_date)
    text = (
        "📊 <b>Твоя статистика</b>\n\n"
        f"👤 Воркер: @{username}\n"
        f"📅 В тиме с: {join_date} ({days} дн.)\n"
        f"👥 Клиентов обслужено: {clients}\n"
        f"🤝 Сделок закрыто: {deals}\n"
        f"💰 Выплачено: {payout:.2f} ₽"
    )
    await message.answer(text, reply_markup=kb_back("main"))


@dp.message(F.text == "💼 Начать работу")
async def reply_work(message: Message):
    text = (
        "💼 <b>Выберите гарант-сервис</b>\n\n"
        "Нажми на нужный сервис, чтобы получить список гарант-ботов."
    )
    await message.answer(text, reply_markup=kb_work())


@dp.message(F.text == "📩 Связь с админом")
async def reply_contact(message: Message):
    contacts = "\n".join(f"• {c}" for c in ADMIN_CONTACTS)
    text = (
        "📩 <b>Связь с администраторами</b>\n\n"
        f"{contacts}\n\n"
        "⏱ Время ответа: обычно до 30 минут."
    )
    await message.answer(text, reply_markup=kb_back("main"))


@dp.message(F.text == "💰 Выплаты")
async def reply_payouts(message: Message):
    worker = await get_worker(message.from_user.id)
    if not worker:
        await message.answer("Ты не зарегистрирован. Нажми /start.")
        return
    _, username, join_date, clients, deals, payout = worker
    contacts = ", ".join(ADMIN_CONTACTS)
    text = (
        "💰 <b>Твои выплаты</b>\n\n"
        f"👤 Воркер: @{username}\n"
        f"💸 Всего выплачено: {payout:.2f} ₽\n\n"
        "ℹ️ Выплаты начисляются администратором.\n"
        f"По вопросам обращайся: {contacts}"
    )
    await message.answer(text, reply_markup=kb_back("main"))


@dp.message(F.text == "📚 Мануалы")
async def reply_manual(message: Message):
    text = MANUAL_PAGES[0] + f"\n\n<i>Страница 1 из {len(MANUAL_PAGES)}</i>"
    await message.answer(text, reply_markup=kb_manual(0))


@dp.message(F.text == "🔍 Парсер")
async def reply_parser(message: Message):
    text = (
        "🔍 <b>Парсер клиентов</b>\n\n"
        "Находи потенциальных клиентов быстро и удобно с помощью нашего парсера.\n\n"
        "📌 Используй его, чтобы расширить свою базу и увеличить количество сделок.\n"
        "Просто нажми кнопку ниже и приступай!"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Воспользоваться парсером", url=PARSER_URL)],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="main")],
    ])
    await message.answer(text, reply_markup=kb)


@dp.callback_query(F.data == "main")
async def cb_main(call: CallbackQuery, state: FSMContext):
    await state.clear()
    text = (
        "👋 <b>Добро пожаловать в команду!</b>\n\n"
        "🚀 Ты попал в систему управления гарант-ботами.\n"
        "Здесь ты найдёшь всё необходимое для работы:\n"
        "инструменты, статистику, мануалы и выплаты.\n\n"
        "💡 Выбери нужный раздел ниже и приступай к работе!"
    )
    await call.message.edit_text(text, reply_markup=kb_main())


# ── СТАТИСТИКА ───────────────────────────────────────────────
@dp.callback_query(F.data == "stats")
async def cb_stats(call: CallbackQuery):
    worker = await get_worker(call.from_user.id)
    if not worker:
        await call.answer("Ты не зарегистрирован.", show_alert=True)
        return
    _, username, join_date, clients, deals, payout = worker
    days = days_since(join_date)
    text = (
        "📊 <b>Твоя статистика</b>\n\n"
        f"👤 Воркер: @{username}\n"
        f"📅 В тиме с: {join_date} ({days} дн.)\n"
        f"👥 Клиентов обслужено: {clients}\n"
        f"🤝 Сделок закрыто: {deals}\n"
        f"💰 Выплачено: {payout:.2f} ₽"
    )
    await call.message.edit_text(text, reply_markup=kb_back("main"))


# ── ВЫПЛАТЫ ──────────────────────────────────────────────────
@dp.callback_query(F.data == "payouts")
async def cb_payouts(call: CallbackQuery):
    worker = await get_worker(call.from_user.id)
    if not worker:
        await call.answer("Ты не зарегистрирован.", show_alert=True)
        return
    _, username, join_date, clients, deals, payout = worker
    contacts = ", ".join(ADMIN_CONTACTS)
    text = (
        "💰 <b>Твои выплаты</b>\n\n"
        f"👤 Воркер: @{username}\n"
        f"💸 Всего выплачено: {payout:.2f} ₽\n\n"
        "ℹ️ Выплаты начисляются администратором.\n"
        f"По вопросам обращайся: {contacts}"
    )
    await call.message.edit_text(text, reply_markup=kb_back("main"))


# ── СВЯЗЬ С АДМИНОМ ──────────────────────────────────────────
@dp.callback_query(F.data == "contact")
async def cb_contact(call: CallbackQuery):
    contacts = "\n".join(f"• {c}" for c in ADMIN_CONTACTS)
    text = (
        "📩 <b>Связь с администраторами</b>\n\n"
        f"{contacts}\n\n"
        "⏱ Время ответа: обычно до 30 минут."
    )
    await call.message.edit_text(text, reply_markup=kb_back("main"))


# ── МАНУАЛЫ ──────────────────────────────────────────────────
@dp.callback_query(F.data.startswith("manual_"))
async def cb_manual(call: CallbackQuery):
    page = int(call.data.split("_")[1])
    page = max(0, min(page, len(MANUAL_PAGES) - 1))
    text = MANUAL_PAGES[page] + f"\n\n<i>Страница {page + 1} из {len(MANUAL_PAGES)}</i>"
    await call.message.edit_text(text, reply_markup=kb_manual(page))


# ── НАЧАТЬ РАБОТУ ────────────────────────────────────────────
@dp.callback_query(F.data == "work")
async def cb_work(call: CallbackQuery):
    text = (
        "💼 <b>Выберите гарант-сервис</b>\n\n"
        "Нажми на нужный сервис, чтобы получить список гарант-ботов."
    )
    await call.message.edit_text(text, reply_markup=kb_work())


@dp.callback_query(F.data.startswith("service_"))
async def cb_service(call: CallbackQuery):
    service = call.data.split("_", 1)[1]
    name = SERVICE_NAMES.get(service, service)
    bots = GUARANTORS.get(service, [])
    bots_text = "\n".join(f"• {b}" for b in bots) if bots else "Боты не добавлены."
    text = (
        f"{name}\n\n"
        f"🤖 <b>Доступные гарант-боты:</b>\n{bots_text}\n\n"
        "Нажми на бота, чтобы перейти к нему."
    )
    await call.message.edit_text(text, reply_markup=kb_service(service))


# ── АДМИН ПАНЕЛЬ ─────────────────────────────────────────────
@dp.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    if message.from_user.id in ADMIN_IDS:
        await message.answer(
            "🔐 <b>Админ-панель</b>\nВыберите действие:",
            reply_markup=kb_admin_panel()
        )
        return
    await message.answer("🔑 Введите пароль для входа в админ-панель:")
    await state.set_state(AdminStates.waiting_password)


@dp.message(AdminStates.waiting_password)
async def admin_password(message: Message, state: FSMContext):
    if message.text == ADMIN_PASSWORD:
        await state.clear()
        await message.answer(
            "✅ <b>Доступ разрешён</b>\n\n🔐 Добро пожаловать в админ-панель!",
            reply_markup=kb_admin_panel()
        )
    else:
        await state.clear()
        await message.answer("❌ Неверный пароль.")


@dp.callback_query(F.data == "adm_exit")
async def adm_exit(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("👋 Вы вышли из админ-панели.")


@dp.callback_query(F.data == "adm_list")
async def adm_list(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("⛔ Нет доступа.", show_alert=True)
        return
    workers = await get_all_workers()
    if not workers:
        await call.answer("Воркеров пока нет.", show_alert=True)
        return
    lines = []
    for w in workers:
        uid, uname, join_date, clients, deals, payout = w
        days = days_since(join_date)
        lines.append(
            f"👤 @{uname} (ID: {uid})\n"
            f"   📅 {join_date} ({days} дн.) | 👥 {clients} кл. | 🤝 {deals} сд. | 💰 {payout:.2f} ₽"
        )
    text = "👥 <b>Список воркеров:</b>\n\n" + "\n\n".join(lines)
    await call.message.edit_text(text, reply_markup=kb_admin_panel())


@dp.callback_query(F.data == "adm_edit_clients")
async def adm_edit_clients_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("⛔ Нет доступа.", show_alert=True)
        return
    await call.message.edit_text(
        "✏️ Введите данные в формате:\n<code>ID_воркера клиенты сделки</code>\n\nПример: <code>123456789 15 8</code>"
    )
    await state.set_state(AdminStates.edit_clients)


@dp.message(AdminStates.edit_clients)
async def adm_edit_clients_save(message: Message, state: FSMContext):
    try:
        parts = message.text.strip().split()
        uid, clients, deals = int(parts[0]), int(parts[1]), int(parts[2])
        await update_worker_field(uid, "clients", clients)
        await update_worker_field(uid, "deals", deals)
        await state.clear()
        await message.answer(
            f"✅ Обновлено для ID {uid}: клиентов — {clients}, сделок — {deals}.",
            reply_markup=kb_admin_panel()
        )
    except Exception:
        await state.clear()
        await message.answer("❌ Неверный формат. Попробуйте снова через /admin.")


@dp.callback_query(F.data == "adm_edit_payout")
async def adm_edit_payout_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("⛔ Нет доступа.", show_alert=True)
        return
    await call.message.edit_text(
        "💸 Введите данные в формате:\n<code>ID_воркера сумма</code>\n\nПример: <code>123456789 5000</code>"
    )
    await state.set_state(AdminStates.edit_payout)


@dp.message(AdminStates.edit_payout)
async def adm_edit_payout_save(message: Message, state: FSMContext):
    try:
        parts = message.text.strip().split()
        uid, payout = int(parts[0]), float(parts[1])
        await update_worker_field(uid, "payout", payout)
        await state.clear()
        await message.answer(
            f"✅ Выплата для ID {uid} обновлена: {payout:.2f} ₽.",
            reply_markup=kb_admin_panel()
        )
    except Exception:
        await state.clear()
        await message.answer("❌ Неверный формат. Попробуйте снова через /admin.")


# ── ПАРСЕР ───────────────────────────────────────────────────
@dp.callback_query(F.data == "parser")
async def cb_parser(call: CallbackQuery):
    text = (
        "🔍 <b>Парсер клиентов</b>\n\n"
        "Находи потенциальных клиентов быстро и удобно с помощью нашего парсера.\n\n"
        "📌 Используй его, чтобы расширить свою базу и увеличить количество сделок.\n"
        "Просто нажми кнопку ниже и приступай!"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Воспользоваться парсером", url=PARSER_URL)],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="main")],
    ])
    await call.message.edit_text(text, reply_markup=kb)


# ── ЗАПУСК ───────────────────────────────────────────────────
async def main():
    await init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
