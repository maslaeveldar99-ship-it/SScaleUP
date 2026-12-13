import os
from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
import db
import webapp
from common import kb, esc, show, notify, notify_admins, chunks, RUNNING, SLOTS, BOTS, STATUSES, Admin
from config import ADMIN_IDS, MEDIA_DIR

DEPTS = {"sales": "Продажи", "traffic": "Трафик и контент", "creative": "Монтаж и дизайн",
         "copy": "Копирайтинг / SEO", "dev": "Разработка и автоматизация", "other": "Другое"}
ROLES = {"sales": "Менеджер продаж", "traffic": "Трафер", "executor": "Исполнитель", "lead": "Руководитель"}

ADMIN_MENU = kb([
    [("📊 Dashboard", "adm:dash"), ("🆕 Заявки", "adm:pending")],
    [("👥 Сотрудники", "adm:staff"), ("🤖 Боты", "adm:bots")],
    [("🧠 Ассистенты", "adm:agents"), ("🖼 Фото", "adm:pics")],
    [("💰 Финансы", "adm:fin")],
], home=False)
STAFF_MENU = kb([[("👤 Профиль", "me:profile"), ("📋 Мои заказы", "me:orders")],
                 [("🔗 Мои боты", "me:bots")]], home=False)


class Reg(StatesGroup):
    name = State()
    skills = State()


class Tok(StatesGroup):
    wait = State()


class Pic(StatesGroup):
    wait = State()


class AskAI(StatesGroup):
    wait = State()


class Reply(StatesGroup):
    wait = State()


async def menu(bot, uid):
    if uid in ADMIN_IDS:
        await show(bot, uid, "menu_admin", "🏢 <b>SCALEUP Control</b>\nПанель владельца. Всё управление кнопками.", webapp.with_app(ADMIN_MENU))
    else:
        await show(bot, uid, "menu_staff", "🏢 <b>SCALEUP</b>\nМеню сотрудника.", webapp.with_app(STAFF_MENU))


async def bot_links():
    rows = await db.q("SELECT key, username FROM bots WHERE enabled=1 AND username IS NOT NULL")
    return "\n".join(f"• {BOTS.get(r['key'], r['key'])}: https://t.me/{r['username']}" for r in rows) or "Боты ещё не подключены."


def build():
    pub, adm = Router(), Router()
    adm.message.filter(Admin())
    adm.callback_query.filter(Admin())

    # ---------- публичная часть: старт и регистрация ----------
    @pub.message(CommandStart())
    async def start(m: Message, state: FSMContext):
        await state.clear()
        uid = m.from_user.id
        if uid in ADMIN_IDS:
            await db.run("INSERT INTO users(id,name,username,role,status) VALUES(?,?,?,'admin','active') "
                         "ON CONFLICT(id) DO UPDATE SET status='active', role='admin'",
                         (uid, m.from_user.full_name, m.from_user.username))
            return await menu(m.bot, uid)
        u = await db.one("SELECT status FROM users WHERE id=?", (uid,))
        if u and u["status"] == "active":
            return await menu(m.bot, uid)
        if u and u["status"] == "pending":
            return await m.answer("⏳ Ваша заявка на рассмотрении. Мы напишем, когда её одобрят.")
        if u and u["status"] == "blocked":
            return await m.answer("⛔ Доступ закрыт.")
        await show(m.bot, uid, "register", "👋 Добро пожаловать в SCALEUP.\nЧтобы работать с нами, пройдите регистрацию (1 минута): откройте Mini App кнопкой ниже.",
                   webapp.with_app(kb([[("📝 Регистрация в чате", "reg:start")]], home=False)))

    @pub.callback_query(F.data == "home")
    async def home(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        await cb.answer()
        await menu(cb.bot, cb.from_user.id)

    @pub.callback_query(F.data == "reg:start")
    async def reg_start(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        await state.set_state(Reg.name)
        await cb.message.answer("Как вас зовут? (имя и фамилия)")

    @pub.message(Reg.name, F.text)
    async def reg_name(m: Message, state: FSMContext):
        await state.update_data(name=m.text.strip()[:80])
        await m.answer("Выберите направление:", reply_markup=kb([[(n, f"rd:{k}")] for k, n in DEPTS.items()], home=False))

    @pub.callback_query(F.data.startswith("rd:"))
    async def reg_dept(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        await state.update_data(dept=cb.data[3:])
        await state.set_state(Reg.skills)
        await cb.message.answer("Опишите навыки и опыт одним сообщением (можно ссылку на портфолио).")

    @pub.message(Reg.skills, F.text)
    async def reg_skills(m: Message, state: FSMContext):
        d = await state.get_data()
        uid = m.from_user.id
        await db.run("INSERT INTO users(id,name,username,dept,skills,status) VALUES(?,?,?,?,?,'pending') "
                     "ON CONFLICT(id) DO UPDATE SET name=excluded.name, dept=excluded.dept, skills=excluded.skills, status='pending'",
                     (uid, d.get("name"), m.from_user.username, d.get("dept"), m.text[:600]))
        await state.clear()
        await m.answer("✅ Заявка отправлена. Ожидайте решения администратора.")
        await notify_admins(f"🆕 <b>Новая заявка</b>\n{esc(d.get('name',''))} (@{esc(m.from_user.username or '-')})\n"
                            f"Направление: {DEPTS.get(d.get('dept'), '-')}\nНавыки: {esc(m.text[:500])}",
                            kb([[("✅ Принять", f"ap:{uid}"), ("❌ Отклонить", f"rj:{uid}")]], home=False))

    @pub.callback_query(F.data.startswith("me:"))
    async def me(cb: CallbackQuery):
        await cb.answer()
        uid, act = cb.from_user.id, cb.data[3:]
        if act == "profile":
            u = await db.one("SELECT * FROM users WHERE id=?", (uid,))
            if not u:
                return await cb.message.answer("Профиль не найден. Нажмите /start")
            await cb.message.answer(f"👤 <b>{esc(u['name'] or '')}</b>\nID: {uid}\nРоль: {ROLES.get(u['role'], u['role'])}\n"
                                    f"Отдел: {DEPTS.get(u['dept'], '-')}\nСтатус: {u['status']}", reply_markup=kb([]))
        elif act == "orders":
            rows = await db.q("SELECT id,status FROM orders WHERE executor_id=? ORDER BY id DESC LIMIT 15", (uid,))
            t = "\n".join(f"#{r['id']} — {STATUSES[r['status']]}" for r in rows) or "Заказов нет."
            await cb.message.answer(f"📋 <b>Мои заказы</b>\n{t}\n\nРабота с заказами идёт в боте Orders.", reply_markup=kb([]))
        else:
            await cb.message.answer("🔗 <b>Ваши боты</b>\nНажмите /start в каждом боте.\n" + await bot_links(), reply_markup=kb([]))

    # ---------- админ: заявки и сотрудники ----------
    @adm.callback_query(F.data.startswith("ap:"))
    async def approve(cb: CallbackQuery):
        await cb.answer()
        uid = int(cb.data[3:])
        await cb.message.answer("Выберите роль:", reply_markup=kb([[(n, f"ar:{uid}:{k}")] for k, n in ROLES.items()], home=False))

    @adm.callback_query(F.data.startswith("ar:"))
    async def approve_role(cb: CallbackQuery):
        await cb.answer()
        _, uid, role = cb.data.split(":")
        uid = int(uid)
        await db.run("UPDATE users SET role=?, status='active' WHERE id=?", (role, uid))
        await db.audit(cb.from_user.id, f"approve {uid} as {role}")
        await cb.message.answer(f"✅ Пользователь {uid} принят как «{ROLES[role]}».", reply_markup=kb([]))
        await notify("control", uid, f"✅ Вас приняли в SCALEUP. Роль: {ROLES[role]}.\n\nВаши боты:\n{await bot_links()}\n\nНажмите /start в каждом.")

    @adm.callback_query(F.data.startswith("rj:"))
    async def reject(cb: CallbackQuery):
        await cb.answer()
        uid = int(cb.data[3:])
        await db.run("UPDATE users SET status='blocked' WHERE id=?", (uid,))
        await db.audit(cb.from_user.id, f"reject {uid}")
        await cb.message.answer("Заявка отклонена.", reply_markup=kb([]))
        await notify("control", uid, "К сожалению, заявка отклонена.")

    @adm.callback_query(F.data == "adm:pending")
    async def pending(cb: CallbackQuery):
        await cb.answer()
        rows = await db.q("SELECT * FROM users WHERE status='pending'")
        if not rows:
            return await cb.message.answer("Новых заявок нет.", reply_markup=kb([]))
        for u in rows:
            await cb.message.answer(f"🆕 {esc(u['name'] or '')} (@{esc(u['username'] or '-')})\nНаправление: {DEPTS.get(u['dept'], '-')}\n"
                                    f"Навыки: {esc(u['skills'] or '')}",
                                    reply_markup=kb([[("✅ Принять", f"ap:{u['id']}"), ("❌ Отклонить", f"rj:{u['id']}")]], home=False))

    @adm.callback_query(F.data == "adm:staff")
    async def staff(cb: CallbackQuery):
        await cb.answer()
        rows = await db.q("SELECT id,name,role,status FROM users WHERE role!='admin' ORDER BY status, id DESC LIMIT 40")
        if not rows:
            return await cb.message.answer("Сотрудников пока нет.", reply_markup=kb([]))
        await cb.message.answer("👥 <b>Сотрудники</b>", reply_markup=kb(
            [[(f"{r['name']} · {ROLES.get(r['role'], r['role'])} · {r['status']}", f"su:{r['id']}")] for r in rows]))

    @adm.callback_query(F.data.startswith("su:"))
    async def staff_card(cb: CallbackQuery):
        await cb.answer()
        uid = int(cb.data[3:])
        u = await db.one("SELECT * FROM users WHERE id=?", (uid,))
        done = (await db.one("SELECT COUNT(*) n FROM orders WHERE executor_id=? AND status='done'", (uid,)))["n"]
        act = (await db.one("SELECT COUNT(*) n FROM orders WHERE executor_id=? AND status NOT IN ('done','cancel')", (uid,)))["n"]
        leads = (await db.one("SELECT COUNT(*) n FROM leads WHERE owner_id=?", (uid,)))["n"]
        vids = (await db.one("SELECT COUNT(*) n FROM videos WHERE user_id=?", (uid,)))["n"]
        rows = [[(f"→ {n}", f"sr:{uid}:{k}")] for k, n in ROLES.items()]
        rows.append([("🔓 Разблокировать" if u["status"] == "blocked" else "🚫 Заблокировать", f"sb:{uid}")])
        await cb.message.answer(f"👤 <b>{esc(u['name'] or '')}</b> @{esc(u['username'] or '-')}\nID {uid}\nРоль: {ROLES.get(u['role'], u['role'])}\n"
                                f"Статус: {u['status']}\nЗаказов: активных {act}, завершённых {done}\nЛидов: {leads}, видео: {vids}\n"
                                f"Навыки: {esc(u['skills'] or '-')}", reply_markup=kb(rows))

    @adm.callback_query(F.data.startswith("sr:"))
    async def set_role(cb: CallbackQuery):
        _, uid, role = cb.data.split(":")
        await db.run("UPDATE users SET role=? WHERE id=?", (role, int(uid)))
        await db.audit(cb.from_user.id, f"role {uid} -> {role}")
        await cb.answer("Роль изменена", show_alert=True)

    @adm.callback_query(F.data.startswith("sb:"))
    async def block(cb: CallbackQuery):
        uid = int(cb.data[3:])
        u = await db.one("SELECT status FROM users WHERE id=?", (uid,))
        new = "active" if u["status"] == "blocked" else "blocked"
        await db.run("UPDATE users SET status=? WHERE id=?", (new, uid))
        await db.audit(cb.from_user.id, f"status {uid} -> {new}")
        await cb.answer(f"Статус: {new}", show_alert=True)

    # ---------- админ: dashboard и финансы ----------
    @adm.callback_query(F.data == "adm:dash")
    async def dash(cb: CallbackQuery):
        await cb.answer()
        u = await db.one("SELECT COUNT(*) n, SUM(status='active') a, SUM(status='pending') p FROM users WHERE role!='admin'")
        o = await db.q("SELECT status, COUNT(*) n FROM orders GROUP BY status")
        l = await db.q("SELECT stage, COUNT(*) n FROM leads GROUP BY stage")
        v = await db.one("SELECT COUNT(*) n, COALESCE(SUM(views),0) s, COALESCE(SUM(leads),0) l FROM videos")
        f = await db.q("SELECT kind, currency, SUM(amount) s FROM finance GROUP BY kind, currency")
        fin = {}
        for x in f:
            fin.setdefault(x["currency"], {})[x["kind"]] = x["s"]
        ft = "\n".join(f"{c}: доход {d.get('in', 0):.2f}, расход {d.get('out', 0):.2f}, прибыль {d.get('in', 0) - d.get('out', 0):.2f}"
                       for c, d in fin.items()) or "записей нет"
        online = (await db.one("SELECT COUNT(*) n FROM bots WHERE last_seen > datetime('now','-3 minutes')"))["n"]
        txt = (f"📊 <b>Dashboard</b>\n\n👥 Сотрудники: всего {u['n']}, активных {u['a'] or 0}, заявок {u['p'] or 0}\n\n"
               f"📦 Заказы: " + (", ".join(f"{STATUSES[x['status']]} {x['n']}" for x in o) or "нет") +
               f"\n\n📇 Лиды: " + (", ".join(f"{x['stage']} {x['n']}" for x in l) or "нет") +
               f"\n\n🎬 Видео: {v['n']}, просмотры {v['s']} (ручной ввод), лиды с видео {v['l']}\n\n💰 Финансы (ручной ввод):\n{ft}\n\n"
               f"🤖 Ботов онлайн: {online}")
        await cb.message.answer(txt, reply_markup=kb([]))

    @adm.callback_query(F.data == "adm:fin")
    async def fin(cb: CallbackQuery):
        await cb.answer()
        await cb.message.answer("💰 Финансы ведутся в боте Finance (папка finance).\nСводка также в Dashboard.", reply_markup=kb([]))

    # ---------- админ: статус ботов ----------
    @adm.callback_query(F.data == "adm:bots")
    async def bots(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        await cb.answer()
        rows = {r["key"]: r for r in await db.q("SELECT key, username, (last_seen > datetime('now','-3 minutes')) AS online FROM bots")}
        lines = []
        for k, n in BOTS.items():
            r = rows.get(k)
            if not r:
                lines.append(f"❌ {n}: ещё не запускался")
            else:
                lines.append(f"{'🟢' if r['online'] else '🔴'} {n}: @{r['username']}")
        await show(cb.bot, cb.from_user.id, "bots",
                   "🤖 <b>Боты</b>\n🟢 работает · 🔴 остановлен · ❌ ещё не запускался\n\n" + "\n".join(lines) +
                   "\n\nЧтобы подключить бота: впишите его токен в файл .env его папки и запустите (см. README папки).",
                   kb([[("🔄 Обновить", "adm:bots")]]))

    # ---------- админ: фото ----------
    @adm.callback_query(F.data == "adm:pics")
    async def pics(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        await cb.answer()
        have = {r["key"] for r in await db.q("SELECT key FROM media")}
        await show(cb.bot, cb.from_user.id, "pics", "🖼 <b>Фото для экранов</b>\n✅ загружено · ➕ пусто. Выберите слот:",
                   kb([[(("✅ " if k in have else "➕ ") + v.replace("_", " "), f"pc:{k}")] for k, v in SLOTS.items()]))

    @adm.callback_query(F.data.startswith("pc:"))
    async def pic_pick(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        k = cb.data[3:]
        await state.set_state(Pic.wait)
        await state.update_data(key=k)
        await cb.message.answer(f"Пришлите фото или ссылку (https://...) для «{SLOTS[k].replace('_', ' ')}».",
                                reply_markup=kb([[("🗑 Убрать фото", f"pd:{k}")]]))

    @adm.callback_query(F.data.startswith("pd:"))
    async def pic_del(cb: CallbackQuery, state: FSMContext):
        await db.run("DELETE FROM media WHERE key=?", (cb.data[3:],))
        await state.clear()
        await cb.answer("Фото убрано", show_alert=True)

    @adm.message(Pic.wait, F.photo)
    async def pic_photo(m: Message, state: FSMContext):
        k = (await state.get_data())["key"]
        path = os.path.join(MEDIA_DIR, f"{k}.jpg")
        await m.bot.download(m.photo[-1], destination=path)
        await db.run("INSERT INTO media(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, path))
        await state.clear()
        await m.answer("✅ Фото сохранено.", reply_markup=kb([[("🖼 К фото", "adm:pics")]]))

    @adm.message(Pic.wait, F.text, ~F.text.startswith("/"))
    async def pic_url(m: Message, state: FSMContext):
        if not m.text.startswith("http"):
            return await m.answer("Нужна ссылка, начинающаяся с https:// или само фото.")
        k = (await state.get_data())["key"]
        await db.run("INSERT INTO media(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, m.text.strip()))
        await state.clear()
        await m.answer("✅ Ссылка сохранена.", reply_markup=kb([[("🖼 К фото", "adm:pics")]]))

    @adm.callback_query(F.data == "adm:agents")
    async def agents_link(cb: CallbackQuery):
        await cb.answer()
        r = await db.one("SELECT username FROM bots WHERE key='agents' AND username IS NOT NULL")
        txt = (f"🧠 ИИ-ассистенты работают в отдельном боте: https://t.me/{r['username']}" if r
               else "🧠 Бот ассистентов ещё не запускался (папка assistants).")
        await cb.message.answer(txt, reply_markup=kb([]))

    # ---------- админ: ответ на обращение клиента ----------
    @adm.callback_query(F.data.startswith("tk:"))
    async def ticket(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        await state.set_state(Reply.wait)
        await state.update_data(tid=int(cb.data[3:]))
        await cb.message.answer("Напишите ответ клиенту (уйдёт через бота Client).")

    @adm.message(Reply.wait, F.text, ~F.text.startswith("/"))
    async def ticket_reply(m: Message, state: FSMContext):
        tid = (await state.get_data())["tid"]
        t = await db.one("SELECT * FROM tickets WHERE id=?", (tid,))
        await state.clear()
        ok = await notify("client", t["client_id"], f"💬 Ответ по обращению #{tid}:\n\n{esc(m.text)}")
        await db.run("UPDATE tickets SET status='answered' WHERE id=?", (tid,))
        await m.answer("✅ Отправлено." if ok else "⚠️ Не удалось отправить (клиент не запускал бота).", reply_markup=kb([]))

    return [pub, adm]


async def on_start():
    """Запускает Mini App вместе с ботом."""
    await webapp.start()
