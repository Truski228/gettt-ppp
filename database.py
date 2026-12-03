import time
import random
import aiosqlite
from datetime import timedelta
from config import get_now

DB_NAME = "memory.db"

def calculate_next_ping() -> float:
    """Рассчитывает случайное время, когда Гето захочет написать сам"""
    now = get_now()
    # Случайная пауза от 2.5 до 5.5 часов
    delay_seconds = random.randint(9000, 19800)
    target_time = now + timedelta(seconds=delay_seconds)

    # Если время выпадает на глубокую ночь (02:30 - 08:30)
    if 2 < target_time.hour < 8 or (target_time.hour == 2 and target_time.minute >= 30):
        # С шансом 80% он спит до утра (проснется между 08:30 и 11:00)
        # А с шансом 20% напишет ночью ("не спится / поздно лег")
        if random.random() < 0.80:
            target_time = target_time.replace(
                hour=random.randint(8, 10),
                minute=random.randint(15, 59)
            )
    return target_time.timestamp()

async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                role TEXT,
                content TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_state (
                user_id INTEGER PRIMARY KEY,
                last_active REAL,
                next_ping REAL,
                unanswered_count INTEGER DEFAULT 0
            )
        """)
        await db.commit()

async def add_message(user_id: int, role: str, content: str):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
            (user_id, role, content)
        )
        await db.execute("""
            DELETE FROM messages WHERE id NOT IN (
                SELECT id FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT 30
            ) AND user_id = ?
        """, (user_id, user_id))
        await db.commit()

async def register_user_activity(user_id: int):
    """Вызывается, когда пишешь ты — сбрасывает счетчик игнора и ставит новый таймер"""
    now_ts = time.time()
    next_ping = calculate_next_ping()
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT INTO user_state (user_id, last_active, next_ping, unanswered_count)
            VALUES (?, ?, ?, 0)
            ON CONFLICT(user_id) DO UPDATE SET
                last_active = excluded.last_active,
                next_ping = excluded.next_ping,
                unanswered_count = 0
        """, (user_id, now_ts, next_ping))
        await db.commit()

async def register_bot_proactive(user_id: int):
    """Вызывается, когда Гето написал первым"""
    # Следующее сообщение без ответа — через 5-9 часов
    next_ping = time.time() + random.randint(18000, 32400)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            UPDATE user_state
            SET next_ping = ?, unanswered_count = unanswered_count + 1
            WHERE user_id = ?
        """, (next_ping, user_id))
        await db.commit()

async def get_users_to_ping():
    """Ищет, кому пора написать первым (максимум 2 раза подряд без ответа)"""
    now_ts = time.time()
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT user_id, last_active, unanswered_count
            FROM user_state
            WHERE next_ping <= ? AND unanswered_count < 2
        """, (now_ts,)) as cursor:
            return await cursor.fetchall()

async def get_history(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT role, content FROM messages WHERE user_id = ? ORDER BY id ASC",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [{"role": r[0], "content": r[1]} for r in rows]

async def clear_history(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
        await db.commit()
