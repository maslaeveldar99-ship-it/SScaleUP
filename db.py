import os
import aiosqlite
from config import DB_PATH, MEDIA_DIR

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, username TEXT, role TEXT DEFAULT 'none',
  dept TEXT, skills TEXT, status TEXT DEFAULT 'pending', created TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS bots(key TEXT PRIMARY KEY, token TEXT, username TEXT, enabled INTEGER DEFAULT 1, last_seen TEXT);
CREATE TABLE IF NOT EXISTS media(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, client TEXT, service TEXT, descr TEXT,
  price REAL, deadline TEXT, status TEXT DEFAULT 'new', manager_id INTEGER, executor_id INTEGER, result TEXT,
  client_chat INTEGER, lang TEXT, ref TEXT,
  created TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS order_log(id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, actor INTEGER,
  old TEXT, new TEXT, ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT, contact TEXT, source TEXT,
  basis TEXT, service TEXT, stage TEXT DEFAULT 'found', owner_id INTEGER, note TEXT, client_chat INTEGER, ref TEXT,
  created TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS interactions(id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, user_id INTEGER,
  text TEXT, ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS videos(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, platform TEXT, url TEXT,
  views INTEGER DEFAULT 0, leads INTEGER DEFAULT 0, label TEXT DEFAULT 'manual', proof TEXT, sha TEXT, ai_views INTEGER,
  ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS finance(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, amount REAL, currency TEXT,
  note TEXT, order_id INTEGER, actor INTEGER, ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS clients(id INTEGER PRIMARY KEY, name TEXT, username TEXT, consent INTEGER DEFAULT 0, lang TEXT, ref TEXT,
  created TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS offers(id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, title_ru TEXT, title_en TEXT,
  desc_ru TEXT, desc_en TEXT, price TEXT, active INTEGER DEFAULT 1, created TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, total INTEGER, positive INTEGER,
  meetings INTEGER, note TEXT, proof TEXT, sha TEXT, ai_note TEXT, flag TEXT, status TEXT DEFAULT 'pending',
  reviewed_by INTEGER, ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS payouts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, amount REAL, currency TEXT,
  note TEXT, actor INTEGER, ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER, text TEXT,
  status TEXT DEFAULT 'open', ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS ai_log(id INTEGER PRIMARY KEY AUTOINCREMENT, agent TEXT, ts TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, actor INTEGER, action TEXT,
  ts TEXT DEFAULT (datetime('now')));
"""


async def init():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    os.makedirs(MEDIA_DIR, exist_ok=True)
    async with aiosqlite.connect(DB_PATH, timeout=20) as d:
        await d.execute("PRAGMA journal_mode=WAL")
        await d.executescript(SCHEMA)
        for table, col in [("users", "experience TEXT"), ("users", "portfolio TEXT"), ("users", "availability TEXT"),
                           ("orders", "payout REAL"), ("orders", "payout_cur TEXT")]:
            cols = [r[1] for r in await (await d.execute(f"PRAGMA table_info({table})")).fetchall()]
            if col.split()[0] not in cols:
                await d.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        await d.commit()


async def q(sql, args=()):
    async with aiosqlite.connect(DB_PATH, timeout=20) as d:
        d.row_factory = aiosqlite.Row
        c = await d.execute(sql, args)
        return [dict(r) for r in await c.fetchall()]


async def one(sql, args=()):
    r = await q(sql, args)
    return r[0] if r else None


async def run(sql, args=()):
    async with aiosqlite.connect(DB_PATH, timeout=20) as d:
        c = await d.execute(sql, args)
        await d.commit()
        return c.lastrowid


async def audit(actor, action):
    await run("INSERT INTO audit(actor,action) VALUES(?,?)", (actor, action))
