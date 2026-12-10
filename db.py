import asyncio
import time

import aiosqlite

_db: aiosqlite.Connection | None = None
_lock = asyncio.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT, full_name TEXT,
  balance REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active',      -- active | banned | frozen
  status_reason TEXT, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transactions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount REAL NOT NULL,
  kind TEXT NOT NULL, reason TEXT, admin_id INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS plans(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, price REAL NOT NULL,
  days INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS vpn_keys(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL, key_text TEXT NOT NULL,
  used_by INTEGER, used_at INTEGER);
CREATE TABLE IF NOT EXISTS subscriptions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, plan_name TEXT NOT NULL,
  key_text TEXT NOT NULL, expires_at INTEGER NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS topups(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',     -- pending | approved | rejected
  reason TEXT, created_at INTEGER NOT NULL);
"""


async def init(path: str):
    global _db
    _db = await aiosqlite.connect(path)
    _db.row_factory = aiosqlite.Row
    await _db.executescript(SCHEMA)
    row = await fetchone("SELECT COUNT(*) c FROM plans")
    if row["c"] == 0:
        await _db.executemany(
            "INSERT INTO plans(name, price, days) VALUES(?,?,?)",
            [("1 месяц", 199, 30), ("3 месяца", 499, 90), ("12 месяцев", 1499, 365)],
        )
    await _db.commit()


async def fetchone(q, args=()):
    async with _db.execute(q, args) as c:
        return await c.fetchone()


async def fetchall(q, args=()):
    async with _db.execute(q, args) as c:
        return await c.fetchall()


async def execute(q, args=()):
    async with _lock:
        cur = await _db.execute(q, args)
        await _db.commit()
        return cur


# ---------- users ----------
async def get_or_create_user(uid, username, full_name):
    async with _lock:
        await _db.execute(
            "INSERT OR IGNORE INTO users(id, username, full_name, created_at) VALUES(?,?,?,?)",
            (uid, username, full_name, int(time.time())),
        )
        await _db.execute("UPDATE users SET username=?, full_name=? WHERE id=?", (username, full_name, uid))
        await _db.commit()
    return await get_user(uid)


async def get_user(uid):
    return await fetchone("SELECT * FROM users WHERE id=?", (uid,))


async def search_user(q: str):
    q = q.strip().lstrip("@")
    if q.isdigit():
        return await get_user(int(q))
    return await fetchone("SELECT * FROM users WHERE LOWER(username)=LOWER(?)", (q,))


async def users_page(page: int, size: int = 8):
    total = (await fetchone("SELECT COUNT(*) c FROM users"))["c"]
    rows = await fetchall("SELECT * FROM users ORDER BY created_at DESC LIMIT ? OFFSET ?", (size, page * size))
    return rows, total


async def broadcast_ids():
    rows = await fetchall("SELECT id FROM users WHERE status != 'banned'")
    return [r["id"] for r in rows]


async def set_status(uid: int, status: str, reason: str | None):
    await execute("UPDATE users SET status=?, status_reason=? WHERE id=?", (status, reason, uid))


async def change_balance(uid: int, delta: float, reason: str, admin_id: int | None = None, kind: str = "admin"):
    """Возвращает новый баланс; None — нет пользователя; False — не хватает средств."""
    async with _lock:
        u = await fetchone("SELECT balance FROM users WHERE id=?", (uid,))
        if u is None:
            return None
        new = round(u["balance"] + delta, 2)
        if new < 0:
            return False
        await _db.execute("UPDATE users SET balance=? WHERE id=?", (new, uid))
        await _db.execute(
            "INSERT INTO transactions(user_id, amount, kind, reason, admin_id, created_at) VALUES(?,?,?,?,?,?)",
            (uid, delta, kind, reason, admin_id, int(time.time())),
        )
        await _db.commit()
        return new


async def last_transactions(uid: int, limit: int = 5):
    return await fetchall(
        "SELECT * FROM transactions WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)
    )


# ---------- plans / keys ----------
async def plans(only_active=True):
    q = "SELECT p.*, (SELECT COUNT(*) FROM vpn_keys k WHERE k.plan_id=p.id AND k.used_by IS NULL) stock FROM plans p"
    if only_active:
        q += " WHERE p.active=1"
    return await fetchall(q + " ORDER BY p.price")


async def get_plan(pid: int):
    return await fetchone(
        "SELECT p.*, (SELECT COUNT(*) FROM vpn_keys k WHERE k.plan_id=p.id AND k.used_by IS NULL) stock "
        "FROM plans p WHERE p.id=?", (pid,))


async def add_plan(name, price, days):
    cur = await execute("INSERT INTO plans(name, price, days) VALUES(?,?,?)", (name, price, days))
    return cur.lastrowid


async def toggle_plan(pid: int):
    await execute("UPDATE plans SET active = 1 - active WHERE id=?", (pid,))


async def add_keys(pid: int, keys: list[str]):
    async with _lock:
        await _db.executemany("INSERT INTO vpn_keys(plan_id, key_text) VALUES(?,?)", [(pid, k) for k in keys])
        await _db.commit()


async def buy_plan(uid: int, pid: int):
    """Атомарная покупка. Возвращает (status, data)."""
    async with _lock:
        plan = await fetchone("SELECT * FROM plans WHERE id=? AND active=1", (pid,))
        user = await fetchone("SELECT balance FROM users WHERE id=?", (uid,))
        if not plan or not user:
            return "no_plan", None
        if user["balance"] < plan["price"]:
            return "no_money", plan
        key = await fetchone("SELECT * FROM vpn_keys WHERE plan_id=? AND used_by IS NULL LIMIT 1", (pid,))
        if not key:
            return "no_stock", plan
        now = int(time.time())
        exp = now + plan["days"] * 86400
        new = round(user["balance"] - plan["price"], 2)
        await _db.execute("UPDATE users SET balance=? WHERE id=?", (new, uid))
        await _db.execute("UPDATE vpn_keys SET used_by=?, used_at=? WHERE id=?", (uid, now, key["id"]))
        await _db.execute(
            "INSERT INTO subscriptions(user_id, plan_name, key_text, expires_at, created_at) VALUES(?,?,?,?,?)",
            (uid, plan["name"], key["key_text"], exp, now))
        await _db.execute(
            "INSERT INTO transactions(user_id, amount, kind, reason, created_at) VALUES(?,?,?,?,?)",
            (uid, -plan["price"], "purchase", "Покупка: " + plan["name"], now))
        await _db.commit()
        return "ok", {"key": key["key_text"], "expires": exp, "plan": plan, "balance": new}


async def user_subscriptions(uid: int):
    return await fetchall("SELECT * FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,))


# ---------- topups ----------
async def create_topup(uid, amount):
    cur = await execute("INSERT INTO topups(user_id, amount, created_at) VALUES(?,?,?)",
                        (uid, amount, int(time.time())))
    return cur.lastrowid


async def get_topup(tid):
    return await fetchone("SELECT * FROM topups WHERE id=?", (tid,))


async def pending_topups():
    return await fetchall("SELECT * FROM topups WHERE status='pending' ORDER BY id")


async def resolve_topup(tid: int, status: str, reason: str | None = None) -> bool:
    cur = await execute("UPDATE topups SET status=?, reason=? WHERE id=? AND status='pending'",
                        (status, reason, tid))
    return cur.rowcount > 0


# ---------- stats ----------
async def stats():
    g = lambda q: fetchone(q)
    u = await g("SELECT COUNT(*) total, SUM(status='banned') banned, SUM(status='frozen') frozen, "
                "COALESCE(SUM(balance),0) bal FROM users")
    s = await g("SELECT COUNT(*) n, COALESCE(-SUM(amount),0) revenue FROM transactions WHERE kind='purchase'")
    t = await g("SELECT COUNT(*) n FROM topups WHERE status='pending'")
    k = await g("SELECT COUNT(*) n FROM vpn_keys WHERE used_by IS NULL")
    return {"users": u["total"], "banned": u["banned"] or 0, "frozen": u["frozen"] or 0, "balance": u["bal"],
            "sales": s["n"], "revenue": s["revenue"], "pending": t["n"], "stock": k["n"]}
