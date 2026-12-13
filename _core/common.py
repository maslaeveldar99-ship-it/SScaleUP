import html
import os
from aiogram import Bot, BaseMiddleware
from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
import db
from config import ADMIN_IDS

RUNNING: dict[str, Bot] = {}
esc = html.escape

BOTS = {
    "control": "Основной бот (Control)",
    "agents": "Ассистенты (ИИ)",
    "orders": "Заказы (Orders)",
    "sales": "Продажи (Sales)",
    "traffic": "Траферы (Traffic)",
    "finance": "Финансы (Finance)",
    "reports": "Отчёты менеджеров (Reports)",
    "client": "Клиентский бот заказа (RU/EN)",
    "stars": "Магазин: Telegram Stars",
    "nft": "Магазин: NFT и подарки",
    "shop": "Магазин: другое",
}

# Слоты для картинок: ключ -> подпись для заглушки
SLOTS = {
    "menu_admin": "главного_меню_админа",
    "menu_staff": "меню_сотрудника",
    "register": "экрана_регистрации",
    "bots": "экрана_управления_ботами",
    "agents": "экрана_ИИ_ассистентов",
    "pics": "экрана_управления_фото",
    "orders_menu": "меню_бота_заказов",
    "order_card": "карточки_заказа",
    "sales_menu": "меню_бота_продаж",
    "lead_card": "карточки_лида",
    "traffic_menu": "меню_бота_трафика",
    "finance_menu": "меню_финансов",
    "client_welcome": "приветствия_клиента",
    "client_menu": "меню_клиента",
    "agents_menu": "меню_ИИ_ассистентов",
    "reports_menu": "меню_бота_отчётов",
    "shop_welcome": "приветствия_магазина",
    "shop_menu": "меню_магазина",
    "shop_admin": "панели_управления_витриной",
}

STATUSES = {
    "new": "Новый", "wait_pay": "Ожидает оплаты", "wait_assign": "Ожидает распределения",
    "assigned": "Назначен исполнитель", "work": "В работе", "review": "На проверке",
    "fix": "Требует исправлений", "wait_client": "Ожидает клиента", "done": "Завершён", "cancel": "Отменён",
}
TRANSITIONS = {
    "new": ["wait_pay", "wait_assign", "cancel"],
    "wait_pay": ["wait_assign", "cancel"],
    "wait_assign": ["assigned", "cancel"],
    "assigned": ["work", "wait_assign", "cancel"],
    "work": ["review", "cancel"],
    "review": ["wait_client", "fix"],
    "fix": ["review", "cancel"],
    "wait_client": ["done", "fix"],
    "done": [], "cancel": [],
}
BTN = {
    "wait_pay": "💳 Запросить оплату", "wait_assign": "✅ К распределению", "assigned": "👤 Назначить",
    "work": "▶️ Принять в работу", "review": "📤 Сдать результат", "fix": "↩️ Вернуть на правки",
    "wait_client": "✔️ Принять (отдать клиенту)", "done": "🏁 Завершить", "cancel": "❌ Отменить",
}


def kb(rows, home=True):
    b = InlineKeyboardBuilder()
    for row in rows:
        b.row(*[InlineKeyboardButton(text=t, callback_data=d) for t, d in row])
    if home:
        b.row(InlineKeyboardButton(text="⬅️ Меню", callback_data="home"))
    return b.as_markup()


def chunks(text, n=3900):
    return [text[i:i + n] for i in range(0, len(text), n)] or [""]


async def show(bot, chat_id, key, text, markup=None):
    """Показывает экран. Если для слота загружено фото, отправляет с фото; админу без фото пишет заглушку."""
    row = await db.one("SELECT value FROM media WHERE key=?", (key,))
    photo = None
    if row:
        v = row["value"]
        if v.startswith("http"):
            photo = v
        elif os.path.exists(v):
            photo = FSInputFile(v)
    if photo:
        try:
            if len(text) <= 1000:
                await bot.send_photo(chat_id, photo, caption=text, reply_markup=markup)
            else:
                await bot.send_photo(chat_id, photo)
                await bot.send_message(chat_id, text, reply_markup=markup)
            return
        except Exception:
            pass
    if chat_id in ADMIN_IDS:
        label = f"оффера_№{key[6:]}" if key.startswith("offer_") else SLOTS.get(key, key)
        text += f"\n\n🖼 Сюда_вставь_фото_для_{label}"
    await bot.send_message(chat_id, text, reply_markup=markup)


async def _send(bot_key, uid, text, markup):
    bot, tmp = RUNNING.get(bot_key), None
    if not bot:
        row = await db.one("SELECT token FROM bots WHERE key=? AND token IS NOT NULL", (bot_key,))
        if not row:
            return False
        from aiogram.client.default import DefaultBotProperties
        tmp = bot = Bot(row["token"], default=DefaultBotProperties(parse_mode="HTML"))
    try:
        await bot.send_message(uid, text, reply_markup=markup)
        return True
    except Exception:
        return False
    finally:
        if tmp:
            await tmp.session.close()


async def notify(bot_key, uid, text, markup=None):
    """Шлёт сообщение через нужного бота (даже если он запущен в другом процессе: токен берётся из базы)."""
    if await _send(bot_key, uid, text, markup):
        return True
    if bot_key != "control":
        return await _send("control", uid, text + f"\n\n(откройте бота: {BOTS.get(bot_key, bot_key)})", None)
    return False


async def notify_admins(text, markup=None, bot_key="control"):
    for a in ADMIN_IDS:
        await notify(bot_key, a, text, markup)


class Admin(BaseFilter):
    async def __call__(self, event):
        return bool(event.from_user) and event.from_user.id in ADMIN_IDS


class Access(BaseMiddleware):
    """Пускает админа и активных сотрудников нужной роли (руководитель 'lead' проходит везде)."""

    def __init__(self, roles=None):
        self.roles = roles

    async def __call__(self, handler, event, data):
        uid = event.from_user.id
        if uid in ADMIN_IDS:
            return await handler(event, data)
        u = await db.one("SELECT role,status FROM users WHERE id=?", (uid,))
        if u and u["status"] == "active" and (self.roles is None or u["role"] in self.roles or u["role"] == "lead"):
            return await handler(event, data)
        txt = "⛔ Нет доступа. Зарегистрируйтесь в боте Control и дождитесь одобрения администратора."
        if isinstance(event, CallbackQuery):
            await event.answer(txt, show_alert=True)
        else:
            await event.answer(txt)


async def change_status(oid, new, actor):
    o = await db.one("SELECT * FROM orders WHERE id=?", (oid,))
    if not o or new not in TRANSITIONS[o["status"]]:
        return None
    extra = ", executor_id=NULL" if (o["status"] == "assigned" and new == "wait_assign") else ""
    await db.run(f"UPDATE orders SET status=?{extra} WHERE id=?", (new, oid))
    await db.run("INSERT INTO order_log(order_id,actor,old,new) VALUES(?,?,?,?)", (oid, actor, o["status"], new))
    await db.audit(actor, f"order {oid}: {o['status']} -> {new}")
    if new == "fix" and o["executor_id"]:
        await notify("orders", o["executor_id"], f"↩️ Заказ #{oid} возвращён на правки. Откройте его в Orders.")
    if new == "review":
        await notify_admins(f"📤 Заказ #{oid} сдан на проверку. Откройте Orders → «На проверке».", bot_key="orders")
    if new == "done":
        await notify_admins(f"🏁 Заказ #{oid} завершён. Внесите оплату и расходы в Finance.")
    return o
