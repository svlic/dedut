import sqlite3
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

from PIL import Image
from telethon.tl.types import Document, Message, MessageMediaDocument, MessageMediaPhoto, PeerChannel

from dedut import initialize, scan

CHATS = {"source": -1000000000123, "oneshot": 1, "repeat": 2, "manual": 3}


def post(number, text="", group=None, media=None):
    return Message(id=number, peer_id=PeerChannel(123), message=text, grouped_id=group, media=media)


class Telegram:
    def __init__(self):
        self.messages = [post(1, "旧消息")]
        self.files = {}
        self.sent = []
        self.send_message = AsyncMock()

    async def get_messages(self, source, limit):
        return self.messages[-limit:]

    async def iter_messages(self, source, min_id, reverse):
        for message in self.messages if reverse else reversed(self.messages):
            if message.id > min_id:
                yield message

    async def forward_messages(self, target, ids, from_peer):
        self.sent.append((target, ids))
        return ids

    async def download_media(self, message, file):
        file.write(self.files[message.id])


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.db"
        self.client = Telegram()
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        await initialize(self.client, self.db, CHATS["source"])

    async def test_skip_old_then_resume_with_history(self):
        self.client.messages.append(post(2, "旧消息"))
        await scan(self.client, self.db, CHATS, None)
        self.db.close()
        self.client.messages.extend([post(3, "旧\u200b消 息"), post(4, "新消息")])
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        await initialize(self.client, db, CHATS["source"])
        await scan(self.client, db, CHATS, None)
        self.assertEqual(self.client.sent, [(1, [2]), (2, [3]), (1, [4])])

    async def test_album_waits_for_stable_tail_and_compares_only_against_history(self):
        image = Image.linear_gradient("L")
        for number, fmt in [(2, "PNG"), (3, "PNG"), (5, "BMP")]:
            stream = BytesIO()
            image.save(stream, format=fmt)
            self.client.files[number] = stream.getvalue()
        self.client.messages.append(post(2, "caf", 10, MessageMediaPhoto()))
        tail = await scan(self.client, self.db, CHATS, None)
        self.client.messages.append(post(3, "e\u0301", 10, MessageMediaPhoto()))
        tail = await scan(self.client, self.db, CHATS, tail)
        self.assertEqual(self.client.sent, [])
        await scan(self.client, self.db, CHATS, tail)
        self.assertEqual(self.client.sent, [(1, [2, 3])])
        self.client.messages.extend([post(4, "café"), post(5, "不同", media=MessageMediaPhoto())])
        await scan(self.client, self.db, CHATS, None)
        self.assertEqual(self.client.sent[1:], [(2, [4]), (2, [5])])

    async def test_one_hit_routes_whole_album_and_remembers_new_video(self):
        def video(number, group=None):
            doc = Document(number, 0, b"", None, "video/mp4", 3, 1, [])
            return post(number, group=group, media=MessageMediaDocument(document=doc))

        self.client.files = {2: b"abc", 3: b"xyz", 4: b"abc", 5: b"xyz", 6: b"xyz"}
        self.client.messages.extend([video(2), video(3, 20), video(4, 20), video(5), post(6, "xyz")])
        await scan(self.client, self.db, CHATS, None)
        self.assertEqual(self.client.sent, [(1, [2]), (2, [3, 4]), (2, [5]), (1, [6])])

    async def test_bad_attachment_does_not_poison_history(self):
        self.client.files[3] = b"bad photo"
        self.client.messages.extend([post(2, "标题", 30), post(3, "", 30, MessageMediaPhoto()), post(4, "标题")])
        with self.assertLogs("dedut", level="ERROR"):
            await scan(self.client, self.db, CHATS, None)
        self.assertEqual(self.client.sent, [(3, [2, 3]), (1, [4])])
        self.client.send_message.assert_awaited_once()

    async def test_partial_forward_and_failed_manual_report_keep_cursor(self):
        self.client.messages.append(post(2, "文字"))
        self.client.forward_messages = AsyncMock(side_effect=[[None], PermissionError(), [None], PermissionError()])
        self.client.send_message.side_effect = [OSError(), True]
        with self.assertLogs("dedut", level="ERROR"):
            with self.assertRaises(OSError):
                await scan(self.client, self.db, CHATS, None)
            await scan(self.client, self.db, CHATS, None)
            await scan(self.client, self.db, CHATS, None)
        self.assertEqual([c.args[0] for c in self.client.forward_messages.await_args_list], [1, 3, 1, 3])
        target, report = self.client.send_message.await_args.args
        self.assertEqual(target, 3)
        self.assertIn("https://t.me/c/123/2", report)
