from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import aiosqlite


@dataclass(slots=True)
class Match:
    first_id: int
    second_id: int


class Database:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self._match_lock = asyncio.Lock()

    @asynccontextmanager
    async def connect(self):
        db = await aiosqlite.connect(self.path)
        try:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys = ON")
            await db.execute("PRAGMA journal_mode = WAL")
            yield db
        finally:
            await db.close()

    async def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        logging.info("Using SQLite database: %s", self.path.resolve())
        async with self.connect() as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    gender TEXT NOT NULL CHECK(gender IN ('male','female','other')),
                    country TEXT NOT NULL,
                    city TEXT NOT NULL,
                    verification_status TEXT NOT NULL DEFAULT 'not_required',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS visitors (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS queue (
                    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                    gender_filter TEXT NOT NULL CHECK(gender_filter IN ('any','male','female','other')),
                    country_filter TEXT,
                    city_filter TEXT,
                    joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS chats (
                    chat_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user1_id INTEGER NOT NULL REFERENCES users(user_id),
                    user2_id INTEGER NOT NULL REFERENCES users(user_id),
                    active INTEGER NOT NULL DEFAULT 1,
                    user1_share INTEGER NOT NULL DEFAULT 0,
                    user2_share INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    ended_at TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_chat_user1
                    ON chats(user1_id) WHERE active = 1;
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_chat_user2
                    ON chats(user2_id) WHERE active = 1;
                CREATE TABLE IF NOT EXISTS blocks (
                    blocker_id INTEGER NOT NULL,
                    blocked_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(blocker_id, blocked_id)
                );
                CREATE TABLE IF NOT EXISTS reports (
                    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporter_id INTEGER NOT NULL,
                    reported_id INTEGER NOT NULL,
                    reason TEXT NOT NULL DEFAULT 'chat_report',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            columns = await db.execute_fetchall("PRAGMA table_info(users)")
            if "verification_status" not in {column[1] for column in columns}:
                await db.execute("ALTER TABLE users ADD COLUMN verification_status TEXT NOT NULL DEFAULT 'not_required'")
                await db.execute("UPDATE users SET verification_status='pending' WHERE gender='female'")
            await db.commit()

    async def register_visitor(self, user_id: int, username: str | None, full_name: str) -> bool:
        """Save a /start visitor and return True only on their first visit."""
        async with self.connect() as db:
            cur = await db.execute("SELECT 1 FROM visitors WHERE user_id=?", (user_id,))
            is_new = await cur.fetchone() is None
            await db.execute(
                """INSERT INTO visitors(user_id, username, full_name) VALUES(?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
                     full_name=excluded.full_name, last_seen_at=CURRENT_TIMESTAMP""",
                (user_id, username, full_name),
            )
            await db.commit()
            return is_new

    async def get_all_visitor_ids(self) -> list[int]:
        async with self.connect() as db:
            cur = await db.execute("SELECT user_id FROM visitors ORDER BY first_seen_at")
            rows = await cur.fetchall()
            return [int(row["user_id"]) for row in rows]

    async def upsert_user(self, user_id: int, username: str | None, gender: str, country: str, city: str) -> None:
        async with self.connect() as db:
            await db.execute(
                """INSERT INTO users(user_id, username, gender, country, city, verification_status)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
                     gender=excluded.gender, country=excluded.country, city=excluded.city,
                     verification_status=CASE WHEN excluded.gender='female' THEN 'pending' ELSE 'not_required' END,
                     updated_at=CURRENT_TIMESTAMP""",
                (user_id, username, gender, country.strip(), city.strip(), "pending" if gender == "female" else "not_required"),
            )
            await db.commit()

    async def set_verification(self, user_id: int, status: str) -> None:
        if status not in {"approved", "rejected", "pending"}:
            raise ValueError("Invalid verification status")
        async with self.connect() as db:
            await db.execute(
                "UPDATE users SET verification_status=?, updated_at=CURRENT_TIMESTAMP WHERE user_id=? AND gender='female'",
                (status, user_id),
            )
            await db.commit()

    async def update_username(self, user_id: int, username: str | None) -> None:
        async with self.connect() as db:
            await db.execute("UPDATE users SET username=?, updated_at=CURRENT_TIMESTAMP WHERE user_id=?", (username, user_id))
            await db.commit()

    async def get_user(self, user_id: int):
        async with self.connect() as db:
            cur = await db.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
            return await cur.fetchone()

    async def get_partner(self, user_id: int):
        async with self.connect() as db:
            cur = await db.execute(
                """SELECT chat_id,
                     CASE WHEN user1_id=? THEN user2_id ELSE user1_id END AS partner_id
                   FROM chats WHERE active=1 AND (user1_id=? OR user2_id=?)""",
                (user_id, user_id, user_id),
            )
            return await cur.fetchone()

    async def is_queued(self, user_id: int) -> bool:
        async with self.connect() as db:
            cur = await db.execute("SELECT 1 FROM queue WHERE user_id=?", (user_id,))
            return await cur.fetchone() is not None

    async def leave_queue(self, user_id: int) -> None:
        async with self.connect() as db:
            await db.execute("DELETE FROM queue WHERE user_id=?", (user_id,))
            await db.commit()

    async def enqueue_and_match(self, user_id: int, gender_filter: str, country_filter: str | None, city_filter: str | None) -> Match | None:
        async with self._match_lock:
            async with self.connect() as db:
                await db.execute("BEGIN IMMEDIATE")
                await db.execute("DELETE FROM queue WHERE user_id=?", (user_id,))
                await db.execute(
                    "INSERT INTO queue(user_id, gender_filter, country_filter, city_filter) VALUES(?,?,?,?)",
                    (user_id, gender_filter, country_filter or None, city_filter or None),
                )
                cur = await db.execute(
                    """SELECT q.user_id
                       FROM queue q
                       JOIN users candidate ON candidate.user_id=q.user_id
                       JOIN users seeker ON seeker.user_id=?
                       WHERE q.user_id != ?
                         AND (candidate.gender != 'female' OR candidate.verification_status = 'approved')
                         AND NOT EXISTS (SELECT 1 FROM chats c WHERE c.active=1 AND (c.user1_id=q.user_id OR c.user2_id=q.user_id))
                         AND (?='any' OR candidate.gender=?)
                         AND (? IS NULL OR lower(candidate.country)=lower(?))
                         AND (? IS NULL OR lower(candidate.city)=lower(?))
                         AND (q.gender_filter='any' OR q.gender_filter=seeker.gender)
                         AND (q.country_filter IS NULL OR lower(q.country_filter)=lower(seeker.country))
                         AND (q.city_filter IS NULL OR lower(q.city_filter)=lower(seeker.city))
                         AND NOT EXISTS (
                           SELECT 1 FROM blocks b
                           WHERE (b.blocker_id=? AND b.blocked_id=q.user_id)
                              OR (b.blocker_id=q.user_id AND b.blocked_id=?)
                         )
                       ORDER BY RANDOM() LIMIT 1""",
                    (user_id, user_id, gender_filter, gender_filter,
                     country_filter, country_filter, city_filter, city_filter,
                     user_id, user_id),
                )
                row = await cur.fetchone()
                if not row:
                    await db.commit()
                    return None
                partner_id = row["user_id"]
                await db.execute("DELETE FROM queue WHERE user_id IN (?,?)", (user_id, partner_id))
                await db.execute("INSERT INTO chats(user1_id,user2_id) VALUES(?,?)", (user_id, partner_id))
                await db.commit()
                return Match(user_id, partner_id)

    async def end_chat(self, user_id: int) -> int | None:
        async with self.connect() as db:
            cur = await db.execute(
                "SELECT CASE WHEN user1_id=? THEN user2_id ELSE user1_id END FROM chats WHERE active=1 AND (user1_id=? OR user2_id=?)",
                (user_id, user_id, user_id),
            )
            row = await cur.fetchone()
            if not row:
                return None
            await db.execute("UPDATE chats SET active=0, ended_at=CURRENT_TIMESTAMP WHERE active=1 AND (user1_id=? OR user2_id=?)", (user_id, user_id))
            await db.commit()
            return int(row[0])

    async def request_share(self, user_id: int) -> tuple[str, int | None]:
        async with self.connect() as db:
            cur = await db.execute("SELECT * FROM chats WHERE active=1 AND (user1_id=? OR user2_id=?)", (user_id, user_id))
            chat = await cur.fetchone()
            if not chat:
                return "no_chat", None
            mine = "user1_share" if chat["user1_id"] == user_id else "user2_share"
            theirs = "user2_share" if mine == "user1_share" else "user1_share"
            partner = chat["user2_id"] if chat["user1_id"] == user_id else chat["user1_id"]
            await db.execute(f"UPDATE chats SET {mine}=1 WHERE chat_id=?", (chat["chat_id"],))
            await db.commit()
            if chat[theirs]:
                return "matched", partner
            return "waiting", partner

    async def report_and_block(self, reporter_id: int) -> int | None:
        partner = await self.end_chat(reporter_id)
        if partner is None:
            return None
        async with self.connect() as db:
            await db.execute("INSERT OR IGNORE INTO blocks(blocker_id,blocked_id) VALUES(?,?)", (reporter_id, partner))
            await db.execute("INSERT INTO reports(reporter_id,reported_id) VALUES(?,?)", (reporter_id, partner))
            await db.commit()
        return partner
