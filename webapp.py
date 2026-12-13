"""Mini App основного бота: веб-сервер, проверка входа через Telegram, данные для админа и сотрудников."""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qsl
from aiohttp import web
from aiogram.types import InlineKeyboardButton, MenuButtonWebApp, WebAppInfo
import db
from common import ADMIN_IDS, TRANSITIONS, STATUSES, change_status, notify, notify_admins, kb, RUNNING

HERE = Path(__file__).resolve().parent
URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
PORT = int(os.getenv("WEBAPP_PORT", "8080"))
TOKEN = os.getenv("CONTROL_TOKEN", "")
DEPTS = {"sales": "Продажи", "traffic": "Трафик и контент", "creative": "Монтаж и дизайн",
         "copy": "Копирайтинг / SEO", "dev": "Разработка и автоматизация", "other": "Другое"}
ROLES = {"sales": "Менеджер продаж", "traffic": "Трафер", "executor": "Исполнитель", "lead": "Руководитель"}


# ---------------- безопасность ----------------
def check_init(init):
    try:
        data = dict(parse_qsl(init, keep_blank_values=True))
        h = data.pop("hash")
        s = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, s.encode(), hashlib.sha256).hexdigest(), h):
            return None
        if time.time() - int(data.get("auth_date", 0)) > 86400:
            return None
        return json.loads(data["user"])
    except Exception:
        return None


def num(v, default=None):
    try:
        return float(str(v).replace(",", "."))
    except Exception:
        return default


def days(n=14):
    t = date.today()
    return [(t - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


# ---------------- общие расчёты ----------------
EVENTS = ("SELECT actor u, ts FROM order_log UNION ALL SELECT user_id u, ts FROM interactions UNION ALL "
          "SELECT user_id u, ts FROM videos UNION ALL SELECT user_id u, ts FROM reports UNION ALL SELECT actor u, ts FROM audit")


async def earnings_all():
    out = {}

    def add(u, c, k, v):
        out.setdefault(u, {}).setdefault(c or "USD", {"earned": 0, "paid": 0})[k] += v or 0

    for r in await db.q("SELECT executor_id u, COALESCE(payout_cur,'USD') c, SUM(payout) s FROM orders WHERE status='done' "
                        "AND payout IS NOT NULL AND executor_id IS NOT NULL GROUP BY executor_id, c"):
        add(r["u"], r["c"], "earned", r["s"])
    for r in await db.q("SELECT user_id u, currency c, kind k, SUM(amount) s FROM payouts GROUP BY user_id, currency, kind"):
        add(r["u"], r["c"], "earned" if r["k"] == "bonus" else "paid", r["s"])
    for u in out:
        for c in out[u]:
            out[u][c]["balance"] = round(out[u][c]["earned"] - out[u][c]["paid"], 2)
    return out


async def series(uid=None, n=14):
    ds = days(n)
    w, a = ("WHERE u=? AND ts>=date('now','-%d day')" % (n - 1), (uid,)) if uid else ("WHERE ts>=date('now','-%d day')" % (n - 1), ())
    rows = await db.q(f"SELECT date(ts) d, COUNT(*) n FROM ({EVENTS}) {w} GROUP BY d", a)
    m = {r["d"]: r["n"] for r in rows}
    return ds, [m.get(d, 0) for d in ds]


def level(n7):
    return "none" if n7 == 0 else "low" if n7 < 5 else "mid" if n7 < 20 else "high"


async def metrics_all():
    users = await db.q("SELECT * FROM users WHERE role!='admin' AND status IN ('active','blocked') ORDER BY name")
    g = lambda rows: {r["u"]: r for r in rows}
    orders = g(await db.q("SELECT executor_id u, SUM(status='done') done, SUM(status NOT IN ('done','cancel')) active, "
                          "SUM(status NOT IN ('done','cancel') AND deadline GLOB '[0-9]*' AND deadline < date('now')) overdue "
                          "FROM orders WHERE executor_id IS NOT NULL GROUP BY executor_id"))
    leads = g(await db.q("SELECT owner_id u, COUNT(*) n, SUM(stage='won') won FROM leads WHERE owner_id IS NOT NULL GROUP BY owner_id"))
    inter = g(await db.q("SELECT user_id u, COUNT(*) n FROM interactions WHERE ts>=datetime('now','-7 day') GROUP BY user_id"))
    rep = g(await db.q("SELECT user_id u, SUM(CASE WHEN kind='calls' THEN total END) calls, SUM(CASE WHEN kind='messages' THEN total END) msgs, "
                       "SUM(status='approved') ok, COUNT(*) n FROM reports WHERE ts>=datetime('now','-7 day') GROUP BY user_id"))
    vid = g(await db.q("SELECT user_id u, COUNT(*) n, COALESCE(SUM(views),0) v FROM videos GROUP BY user_id"))
    act = g(await db.q(f"SELECT u, SUM(ts>=datetime('now','-7 day')) n7, MAX(ts) last FROM ({EVENTS}) GROUP BY u"))
    earn = await earnings_all()
    res = []
    for u in users:
        i = u["id"]
        o, l, a = orders.get(i, {}), leads.get(i, {}), act.get(i, {})
        n7 = a.get("n7") or 0
        res.append({"id": i, "name": u["name"], "username": u["username"], "role": u["role"], "dept": u["dept"], "status": u["status"],
                    "done": o.get("done") or 0, "active": o.get("active") or 0, "overdue": o.get("overdue") or 0,
                    "leads": l.get("n") or 0, "won": l.get("won") or 0, "contacts7": (inter.get(i) or {}).get("n") or 0,
                    "calls7": (rep.get(i) or {}).get("calls") or 0, "msgs7": (rep.get(i) or {}).get("msgs") or 0,
                    "reports7": (rep.get(i) or {}).get("n") or 0, "reports_ok7": (rep.get(i) or {}).get("ok") or 0,
                    "videos": (vid.get(i) or {}).get("n") or 0, "views": (vid.get(i) or {}).get("v") or 0,
                    "n7": n7, "last": a.get("last"), "level": level(n7), "earn": earn.get(i, {})})
    return res


# ---------------- методы для всех ----------------
async def me(c, b):
    u = c["u"]
    role = "admin" if c["admin"] else ("new" if not u else u["status"])
    out = {"role": role, "tg": {"id": c["uid"], "name": c["tg"].get("first_name", ""), "username": c["tg"].get("username")},
           "user": u, "depts": DEPTS, "roles": ROLES, "statuses": STATUSES}
    if c["admin"]:
        out["pending"] = (await db.one("SELECT COUNT(*) n FROM users WHERE status='pending'"))["n"]
    return out


async def register(c, b):
    if c["admin"]:
        return {"ok": True}
    if c["u"] and c["u"]["status"] in ("active", "blocked"):
        raise ValueError("Вы уже зарегистрированы")
    name = (b.get("name") or "").strip()[:80]
    skills = (b.get("skills") or "").strip()[:600]
    dept = b.get("dept") if b.get("dept") in DEPTS else "other"
    if len(name) < 2 or len(skills) < 3:
        raise ValueError("Заполните имя и навыки")
    await db.run("INSERT INTO users(id,name,username,dept,skills,experience,portfolio,availability,status) VALUES(?,?,?,?,?,?,?,?,'pending') "
                 "ON CONFLICT(id) DO UPDATE SET name=excluded.name, dept=excluded.dept, skills=excluded.skills, experience=excluded.experience, "
                 "portfolio=excluded.portfolio, availability=excluded.availability, status='pending'",
                 (c["uid"], name, c["tg"].get("username"), dept, skills, (b.get("experience") or "")[:300],
                  (b.get("portfolio") or "")[:300], (b.get("availability") or "")[:100]))
    await notify_admins(f"🆕 <b>Новая заявка (Mini App)</b>\n{name} (@{c['tg'].get('username') or '-'})\nНаправление: {DEPTS[dept]}\n"
                        f"Навыки: {skills[:300]}\nОпыт: {(b.get('experience') or '-')[:150]}\nОткройте Mini App → Ещё → Заявки.",
                        kb([[("✅ Принять", f"ap:{c['uid']}"), ("❌ Отклонить", f"rj:{c['uid']}")]], home=False))
    return {"ok": True}


# ---------------- сотрудник ----------------
async def s_home(c, b):
    uid = c["uid"]
    ds, vals = await series(uid)
    m = next((x for x in await metrics_all() if x["id"] == uid), None) or {}
    return {"days": ds, "activity": vals, "m": m, "earn": (await earnings_all()).get(uid, {})}


async def s_orders(c, b):
    rows = await db.q("SELECT id, service, descr, deadline, status, payout, payout_cur FROM orders WHERE executor_id=? ORDER BY id DESC LIMIT 50", (c["uid"],))
    return {"orders": rows}


async def s_earnings(c, b):
    uid = c["uid"]
    done = await db.q("SELECT o.id, o.service, o.payout, COALESCE(o.payout_cur,'USD') cur, (SELECT ts FROM order_log WHERE order_id=o.id AND new='done' "
                      "ORDER BY id DESC LIMIT 1) ts FROM orders o WHERE o.executor_id=? AND o.status='done' AND o.payout IS NOT NULL ORDER BY o.id DESC LIMIT 50", (uid,))
    pay = await db.q("SELECT kind, amount, currency, note, ts FROM payouts WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,))
    pending = await db.q("SELECT id, service, payout, COALESCE(payout_cur,'USD') cur, status FROM orders WHERE executor_id=? AND status NOT IN ('done','cancel') AND payout IS NOT NULL", (uid,))
    return {"totals": (await earnings_all()).get(uid, {}), "done": done, "payments": pay, "pending": pending}


# ---------------- админ ----------------
async def a_overview(c, b):
    ms = await metrics_all()
    ds, team = await series(None)
    st = await db.q("SELECT status, COUNT(*) n FROM orders GROUP BY status")
    funnel = await db.q("SELECT stage, COUNT(*) n FROM leads GROUP BY stage")
    fin = await db.q("SELECT currency c, kind k, SUM(amount) s, SUM(ts>=date('now','-29 day')) x FROM finance GROUP BY currency, kind")
    t30 = await db.q("SELECT currency c, kind k, SUM(amount) s FROM finance WHERE ts>=date('now','-29 day') GROUP BY currency, kind")
    fday = await db.q("SELECT date(ts) d, currency c, kind k, SUM(amount) s FROM finance WHERE ts>=date('now','-13 day') GROUP BY d, c, k")
    cur = {}
    for r in t30:
        cur.setdefault(r["c"], {"in": 0, "out": 0})[r["k"]] = r["s"]
    for r in fin:
        cur.setdefault(r["c"], {"in": 0, "out": 0})
    fseries = {}
    for r in fday:
        fseries.setdefault(r["c"], {})[(r["d"], r["k"])] = r["s"]
    out_series = {k: {"in": [v.get((d, "in"), 0) for d in ds], "out": [v.get((d, "out"), 0) for d in ds]} for k, v in fseries.items()}
    now = time.time()
    inactive = [m["name"] for m in ms if m["status"] == "active" and m["role"] != "admin" and
                (not m["last"] or now - time.mktime(time.strptime(m["last"], "%Y-%m-%d %H:%M:%S")) > 3 * 86400)]
    overdue = (await db.one("SELECT COUNT(*) n FROM orders WHERE status NOT IN ('done','cancel') AND deadline GLOB '[0-9]*' AND deadline < date('now')"))["n"]
    top = sorted([m for m in ms if m["status"] == "active"], key=lambda x: -x["n7"])[:6]
    return {"days": ds, "team": team, "orders": st, "funnel": funnel, "money30": cur, "fin_series": out_series,
            "staff_active": sum(1 for m in ms if m["status"] == "active"), "pending": (await db.one("SELECT COUNT(*) n FROM users WHERE status='pending'"))["n"],
            "reports_pending": (await db.one("SELECT COUNT(*) n FROM reports WHERE status='pending'"))["n"], "overdue": overdue,
            "inactive": inactive, "top": [{"id": m["id"], "name": m["name"], "n7": m["n7"], "level": m["level"]} for m in top]}


async def a_staff(c, b):
    return {"staff": await metrics_all()}


async def a_staff_card(c, b):
    uid = int(b["id"])
    m = next((x for x in await metrics_all() if x["id"] == uid), None)
    u = await db.one("SELECT * FROM users WHERE id=?", (uid,))
    ds, vals = await series(uid)
    pay = await db.q("SELECT kind, amount, currency, note, ts FROM payouts WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,))
    orders = await db.q("SELECT id, service, status, deadline, payout, payout_cur FROM orders WHERE executor_id=? ORDER BY id DESC LIMIT 15", (uid,))
    return {"m": m, "u": u, "days": ds, "activity": vals, "payments": pay, "orders": orders}


async def a_set_role(c, b):
    uid, role = int(b["id"]), b.get("role")
    if role not in ROLES:
        raise ValueError("Неизвестная роль")
    await db.run("UPDATE users SET role=? WHERE id=?", (role, uid))
    await db.audit(c["uid"], f"role {uid} -> {role}")
    return {"ok": True}


async def a_block(c, b):
    uid = int(b["id"])
    u = await db.one("SELECT status FROM users WHERE id=?", (uid,))
    new = "active" if u["status"] == "blocked" else "blocked"
    await db.run("UPDATE users SET status=? WHERE id=?", (new, uid))
    await db.audit(c["uid"], f"status {uid} -> {new}")
    return {"status": new}


async def a_apps(c, b):
    return {"apps": await db.q("SELECT * FROM users WHERE status='pending' ORDER BY created DESC")}


async def a_decide(c, b):
    uid = int(b["id"])
    if b.get("approve"):
        role = b.get("role")
        if role not in ROLES:
            raise ValueError("Выберите роль")
        await db.run("UPDATE users SET status='active', role=? WHERE id=?", (role, uid))
        await db.audit(c["uid"], f"approve {uid} as {role}")
        await notify("control", uid, f"✅ Вас приняли в SCALEUP. Роль: {ROLES[role]}. Откройте Mini App (кнопка меню) и приступайте к работе.")
    else:
        await db.run("UPDATE users SET status='blocked' WHERE id=?", (uid,))
        await db.audit(c["uid"], f"reject {uid}")
        await notify("control", uid, "К сожалению, заявка отклонена.")
    return {"ok": True}


async def a_orders(c, b):
    f = b.get("status")
    q = ("SELECT o.id, o.client, o.service, o.status, o.deadline, o.price, o.payout, o.payout_cur, o.executor_id, u.name ex FROM orders o "
         "LEFT JOIN users u ON u.id=o.executor_id ")
    rows = await db.q(q + ("WHERE o.status=? " if f else "") + "ORDER BY o.id DESC LIMIT 60", (f,) if f else ())
    cnt = await db.q("SELECT status, COUNT(*) n FROM orders GROUP BY status")
    return {"orders": rows, "counts": cnt}


async def a_order(c, b):
    oid = int(b["id"])
    o = await db.one("SELECT o.*, u.name ex FROM orders o LEFT JOIN users u ON u.id=o.executor_id WHERE o.id=?", (oid,))
    log = await db.q("SELECT old, new, ts FROM order_log WHERE order_id=? ORDER BY id DESC LIMIT 15", (oid,))
    people = await db.q("SELECT id, name, role FROM users WHERE status='active' AND role!='admin'")
    return {"o": o, "log": log, "people": people, "next": [s for s in TRANSITIONS[o["status"]] if s != "assigned"]}


async def a_order_set(c, b):
    oid = int(b["id"])
    o = await db.one("SELECT * FROM orders WHERE id=?", (oid,))
    if "payout" in b:
        p = num(b.get("payout"))
        await db.run("UPDATE orders SET payout=?, payout_cur=? WHERE id=?", (p, (b.get("cur") or "USD")[:6], oid))
    if b.get("executor_id"):
        ex = int(b["executor_id"])
        await db.run("UPDATE orders SET executor_id=? WHERE id=?", (ex, oid))
        if o["status"] == "wait_assign":
            await change_status(oid, "assigned", c["uid"])
        await notify("orders", ex, f"📦 Вам назначен заказ #{oid}. Откройте бота Orders.")
    await db.audit(c["uid"], f"order {oid} edited")
    return {"ok": True}


async def a_order_status(c, b):
    r = await change_status(int(b["id"]), b["status"], c["uid"])
    if not r:
        raise ValueError("Этот переход недоступен")
    return {"ok": True}


async def a_finance(c, b):
    ds = days(14)
    tot = await db.q("SELECT currency c, kind k, SUM(amount) s, SUM(CASE WHEN ts>=date('now','-29 day') THEN amount ELSE 0 END) m FROM finance GROUP BY currency, kind")
    byday = await db.q("SELECT date(ts) d, currency c, kind k, SUM(amount) s FROM finance WHERE ts>=date('now','-13 day') GROUP BY d, c, k")
    last = await db.q("SELECT id, kind, amount, currency, note, order_id, ts FROM finance ORDER BY id DESC LIMIT 15")
    earn = await earnings_all()
    names = {u["id"]: u["name"] for u in await db.q("SELECT id, name FROM users")}
    owed = [{"id": u, "name": names.get(u, str(u)), "cur": cc, **v} for u, d in earn.items() for cc, v in d.items() if v["balance"] != 0]
    tmap = {}
    for r in tot:
        tmap.setdefault(r["c"], {"in": 0, "out": 0, "in30": 0, "out30": 0})
        tmap[r["c"]][r["k"]] = r["s"]
        tmap[r["c"]][r["k"] + "30"] = r["m"]
    sm = {}
    for r in byday:
        sm.setdefault(r["c"], {})[(r["d"], r["k"])] = r["s"]
    ser = {k: {"in": [v.get((d, "in"), 0) for d in ds], "out": [v.get((d, "out"), 0) for d in ds]} for k, v in sm.items()}
    people = await db.q("SELECT id, name FROM users WHERE status='active' AND role!='admin'")
    return {"totals": tmap, "days": ds, "series": ser, "last": last, "owed": owed, "people": people}


async def a_fin_add(c, b):
    kind, amt = b.get("kind"), num(b.get("amount"))
    if kind not in ("in", "out") or not amt or amt <= 0:
        raise ValueError("Проверьте сумму")
    oid = int(b["order_id"]) if str(b.get("order_id") or "").isdigit() else None
    await db.run("INSERT INTO finance(kind,amount,currency,note,order_id,actor) VALUES(?,?,?,?,?,?)",
                 (kind, amt, (b.get("cur") or "USD")[:6], (b.get("note") or "")[:300], oid, c["uid"]))
    await db.audit(c["uid"], f"finance {kind} {amt}")
    return {"ok": True}


async def a_pay_add(c, b):
    uid, kind, amt = int(b["user_id"]), b.get("kind"), num(b.get("amount"))
    if kind not in ("bonus", "payment") or not amt or amt <= 0:
        raise ValueError("Проверьте сумму")
    cur = (b.get("cur") or "USD")[:6]
    await db.run("INSERT INTO payouts(user_id,kind,amount,currency,note,actor) VALUES(?,?,?,?,?,?)", (uid, kind, amt, cur, (b.get("note") or "")[:200], c["uid"]))
    await db.audit(c["uid"], f"payout {kind} {amt} {cur} to {uid}")
    word = "начислен бонус" if kind == "bonus" else "зафиксирована выплата"
    await notify("control", uid, f"💰 Вам {word}: {amt} {cur}." + (f"\n{b.get('note')}" if b.get("note") else ""))
    return {"ok": True}


async def a_sales(c, b):
    funnel = await db.q("SELECT stage, COUNT(*) n FROM leads GROUP BY stage")
    mgr = [m for m in await metrics_all() if m["role"] in ("sales", "lead")]
    unassigned = (await db.one("SELECT COUNT(*) n FROM leads WHERE owner_id IS NULL"))["n"]
    return {"funnel": funnel, "mgr": mgr, "unassigned": unassigned}


async def a_traffic(c, b):
    ms = [m for m in await metrics_all() if m["role"] in ("traffic", "lead") or m["videos"]]
    for m in ms:
        q = "ref = ? OR ref IN (SELECT 'v' || id FROM videos WHERE user_id = ?)"
        a = (await db.one(f"SELECT COUNT(*) n FROM leads WHERE {q}", (f"t{m['id']}", m["id"])))["n"]
        m["auto"] = a + (await db.one(f"SELECT COUNT(*) n FROM orders WHERE {q}", (f"t{m['id']}", m["id"])))["n"]
    plat = await db.q("SELECT platform p, COUNT(*) n, COALESCE(SUM(views),0) v FROM videos GROUP BY platform ORDER BY v DESC")
    top = await db.q("SELECT v.id, v.platform, v.views, v.url, u.name FROM videos v LEFT JOIN users u ON u.id=v.user_id ORDER BY v.views DESC LIMIT 5")
    flagged = (await db.one("SELECT COUNT(*) n FROM videos WHERE ai_views IS NOT NULL AND ABS(ai_views-views) > 0.2*MAX(ai_views,views,1)"))["n"]
    return {"staff": ms, "platforms": plat, "top": top, "flagged": flagged}


async def a_reports(c, b):
    pend = await db.q("SELECT r.id, r.kind, r.total, r.positive, r.meetings, r.note, r.ai_note, r.flag, r.ts, u.name FROM reports r "
                      "LEFT JOIN users u ON u.id=r.user_id WHERE r.status='pending' ORDER BY r.id DESC LIMIT 30")
    board = await db.q("SELECT u.name n, r.kind k, COUNT(*) c, SUM(r.total) t, COALESCE(SUM(CASE WHEN r.status='approved' THEN r.total END),0) ok "
                       "FROM reports r JOIN users u ON u.id=r.user_id WHERE r.ts>datetime('now','-7 day') GROUP BY u.id, r.kind ORDER BY ok DESC")
    miss = await db.q("SELECT name FROM users WHERE status='active' AND role IN ('sales','lead') AND id NOT IN (SELECT user_id FROM reports WHERE date(ts)=date('now'))")
    return {"pending": pend, "board": board, "missing": [m["name"] for m in miss]}


async def a_report_decide(c, b):
    rid, st = int(b["id"]), "approved" if b.get("ok") else "rejected"
    r = await db.one("SELECT user_id FROM reports WHERE id=?", (rid,))
    await db.run("UPDATE reports SET status=?, reviewed_by=? WHERE id=?", (st, c["uid"], rid))
    await db.audit(c["uid"], f"report {rid} {st}")
    if r:
        await notify("reports", r["user_id"], f"Ваш отчёт #{rid} {'принят ✅' if st == 'approved' else 'отклонён ❌'}.")
    return {"ok": True}


METHODS = {f.__name__: f for f in [me, register, s_home, s_orders, s_earnings, a_overview, a_staff, a_staff_card, a_set_role, a_block, a_apps,
                                    a_decide, a_orders, a_order, a_order_set, a_order_status, a_finance, a_fin_add, a_pay_add, a_sales,
                                    a_traffic, a_reports, a_report_decide]}


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except ValueError as e:
        return web.json_response({"error": str(e)})
    except Exception:
        logging.exception("webapp error")
        return web.json_response({"error": "Ошибка сервера"}, status=500)


async def api(request):
    name = request.match_info["m"]
    user = check_init(request.headers.get("X-Init-Data", ""))
    if not user:
        return web.json_response({"error": "auth"}, status=401)
    fn = METHODS.get(name)
    if not fn:
        return web.json_response({"error": "unknown"}, status=404)
    uid = user["id"]
    admin = uid in ADMIN_IDS
    u = await db.one("SELECT * FROM users WHERE id=?", (uid,))
    if name.startswith("a_") and not admin:
        return web.json_response({"error": "forbidden"}, status=403)
    if name.startswith("s_") and not (admin or (u and u["status"] == "active")):
        return web.json_response({"error": "forbidden"}, status=403)
    try:
        body = await request.json()
    except Exception:
        body = {}
    return web.json_response(await fn({"uid": uid, "tg": user, "admin": admin, "u": u}, body or {}))


async def media(request):
    user = check_init(request.query.get("i", ""))
    if not user or user["id"] not in ADMIN_IDS:
        raise web.HTTPForbidden()
    r = await db.one("SELECT proof FROM reports WHERE id=?", (int(request.match_info["id"]),))
    if not r or not r["proof"] or not os.path.exists(r["proof"]):
        raise web.HTTPNotFound()
    return web.FileResponse(r["proof"])


async def index(request):
    return web.FileResponse(HERE / "app.html", headers={"Cache-Control": "no-store"})


# ---------------- запуск ----------------
def with_app(markup):
    """Добавляет кнопку Mini App первой строкой."""
    from aiogram.types import InlineKeyboardMarkup
    if not URL:
        return markup
    btn = InlineKeyboardButton(text="📱 Открыть Mini App", web_app=WebAppInfo(url=URL))
    rows = markup.inline_keyboard if markup else []
    return InlineKeyboardMarkup(inline_keyboard=[[btn]] + rows)


async def _tunnel():
    exe = shutil.which("cloudflared")
    if not exe:
        return None
    proc = await asyncio.create_subprocess_exec(exe, "tunnel", "--url", f"http://localhost:{PORT}",
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)

    async def find():
        while True:
            line = await proc.stderr.readline()
            if not line:
                return None
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line.decode(errors="ignore"))
            if m:
                asyncio.create_task(_drain(proc))
                return m.group(0)
    try:
        return await asyncio.wait_for(find(), 45)
    except Exception:
        return None


async def _drain(proc):
    while await proc.stderr.readline():
        pass


async def start():
    global URL
    app = web.Application(middlewares=[errors])
    app.router.add_get("/", index)
    app.router.add_post("/api/{m}", api)
    app.router.add_get("/media/report/{id}", media)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    logging.info("Mini App сервер: порт %s", PORT)
    if not URL:
        URL = await _tunnel() or ""
    bot = RUNNING.get("control")
    if URL and bot:
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Mini App", web_app=WebAppInfo(url=URL)))
        except Exception:
            logging.exception("menu button")
        await notify_admins(f"📱 Mini App запущен:\n{URL}\nКнопка «Mini App» появилась в меню бота.")
    else:
        await notify_admins("📱 Mini App не открыт: нужен адрес HTTPS. Установите cloudflared (см. README папки main_bot) или впишите WEBAPP_URL в settings.env.")
