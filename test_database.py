import tempfile
import unittest
from pathlib import Path

from database import Database


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(str(Path(self.temp.name) / "test.sqlite3"))
        await self.db.init()
        await self.db.upsert_user(1, "anna", "female", "Россия", "Москва")
        await self.db.set_verification(1, "approved")
        await self.db.upsert_user(2, "ivan", "male", "Россия", "Москва")
        await self.db.upsert_user(3, "sam", "other", "Казахстан", "Алматы")

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_mutually_compatible_users_match(self):
        self.assertIsNone(await self.db.enqueue_and_match(1, "male", "Россия", "Москва"))
        match = await self.db.enqueue_and_match(2, "female", "Россия", "Москва")
        self.assertIsNotNone(match)
        self.assertEqual({match.first_id, match.second_id}, {1, 2})
        self.assertEqual((await self.db.get_partner(1))["partner_id"], 2)

    async def test_incompatible_filter_stays_queued(self):
        self.assertIsNone(await self.db.enqueue_and_match(1, "male", "Россия", "Москва"))
        self.assertIsNone(await self.db.enqueue_and_match(3, "any", None, None))
        self.assertTrue(await self.db.is_queued(1))
        self.assertTrue(await self.db.is_queued(3))

    async def test_report_ends_chat_and_prevents_rematch(self):
        await self.db.enqueue_and_match(1, "male", None, None)
        await self.db.enqueue_and_match(2, "female", None, None)
        self.assertEqual(await self.db.report_and_block(1), 2)
        await self.db.enqueue_and_match(1, "male", None, None)
        self.assertIsNone(await self.db.enqueue_and_match(2, "female", None, None))

    async def test_contacts_require_both_votes(self):
        await self.db.enqueue_and_match(1, "male", None, None)
        await self.db.enqueue_and_match(2, "female", None, None)
        self.assertEqual((await self.db.request_share(1))[0], "waiting")
        self.assertEqual((await self.db.request_share(2))[0], "matched")

    async def test_unverified_female_is_not_matched(self):
        await self.db.set_verification(1, "pending")
        self.assertIsNone(await self.db.enqueue_and_match(1, "male", None, None))
        self.assertIsNone(await self.db.enqueue_and_match(2, "female", None, None))

    async def test_visitor_is_new_only_once(self):
        self.assertTrue(await self.db.register_visitor(100, "new_user", "Новый человек"))
        self.assertFalse(await self.db.register_visitor(100, "renamed_user", "Новое имя"))

    async def test_init_creates_database_directory(self):
        nested_path = Path(self.temp.name) / "data" / "nested" / "bot.sqlite3"
        nested_db = Database(str(nested_path))
        await nested_db.init()
        self.assertTrue(nested_path.is_file())

    async def test_all_visitor_ids_are_available_for_broadcast(self):
        await self.db.register_visitor(101, "one", "Первый")
        await self.db.register_visitor(102, "two", "Второй")
        self.assertEqual(await self.db.get_all_visitor_ids(), [101, 102])


if __name__ == "__main__":
    unittest.main()
