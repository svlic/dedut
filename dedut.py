import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from telethon import TelegramClient, utils
from telethon.tl.types import Channel

from fingerprints import fingerprints

log = logging.getLogger("dedut")


async def initialize(client, db, source):
    db.execute("CREATE TABLE IF NOT EXISTS history (key TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS cursor (source INTEGER PRIMARY KEY, last_id INTEGER NOT NULL)")
    row = db.execute("SELECT source FROM cursor").fetchone()
    if row is None:
        latest = await client.get_messages(source, limit=1)
        with db:
            db.execute("INSERT INTO cursor VALUES (?, ?)", (source, latest[0].id if latest else 0))
    elif row[0] != source:
        raise ValueError("数据目录已绑定其他 source，请使用独立数据目录")


async def forward(client, target, source, ids):
    sent = await client.forward_messages(target, ids, from_peer=source)
    if len(sent) != len(ids) or not all(sent):
        raise RuntimeError("Telegram 未确认整组转发")


async def process(client, db, chats, messages):
    source = chats["source"]
    ids = [m.id for m in messages]
    try:
        keys = await fingerprints(client, messages)
        repeated = any(db.execute("SELECT 1 FROM history WHERE key=?", (k,)).fetchone() for k in keys)
        target = "repeat" if repeated else "oneshot"
        await forward(client, chats[target], source, ids)
        with db:
            db.executemany("INSERT OR IGNORE INTO history VALUES (?)", [(k,) for k in keys])
            db.execute("UPDATE cursor SET last_id=?", (ids[-1],))
        log.info("%s → %s", ids, target)
    except Exception as error:
        log.exception("%s → manual", ids)
        channel_id, _ = utils.resolve_id(source)
        report = f"https://t.me/c/{channel_id}/{ids[0]}\n消息 {ids}：{type(error).__name__}: {str(error)[:500]}"
        try:
            await forward(client, chats["manual"], source, ids)
        except Exception as fallback:
            log.exception("manual 原件转发失败")
            report += f"\n原件转发失败：{type(fallback).__name__}: {str(fallback)[:500]}"
        await client.send_message(chats["manual"], report, parse_mode=None, link_preview=False)
        with db:
            db.execute("UPDATE cursor SET last_id=?", (ids[-1],))


async def scan(client, db, chats, previous_tail):
    (last_id,) = db.execute("SELECT last_id FROM cursor").fetchone()
    album = []
    async for message in client.iter_messages(chats["source"], min_id=last_id, reverse=True):
        if album and message.grouped_id != album[0].grouped_id:
            await process(client, db, chats, album)
            album = []
        if message.action:
            with db:
                db.execute("UPDATE cursor SET last_id=?", (message.id,))
        elif message.grouped_id is None:
            await process(client, db, chats, [message])
        else:
            album.append(message)

    # The newest album may still be arriving. Wait for a stable second read.
    if album:
        tail = tuple(m.id for m in album)
        if tail != previous_tail:
            return tail
        await process(client, db, chats, album)


async def run():
    Path("data").mkdir(exist_ok=True)
    api_id = os.getenv("TELEGRAM_API_ID") or os.getenv("DEDUT_API_ID") or "16623"
    api_hash = os.getenv("TELEGRAM_API_HASH") or os.getenv("DEDUT_API_HASH") or "8c9dbfe58437d1739540f5d53c72ae4b"
    client = TelegramClient("data/dedut", int(api_id), api_hash)
    async with client:
        await client.get_dialogs()  # Cache access hashes for private channel IDs.
        chats = {}
        for role in ("source", "oneshot", "repeat", "manual"):
            value = os.environ["DEDUT_" + role.upper()].strip()
            channel = await client.get_entity(int(value) if value.startswith("-100") else value)
            if not isinstance(channel, Channel) or utils.get_peer_id(channel) in chats.values():
                raise ValueError(f"{role} 必须是独立的 Telegram 频道")
            chats[role] = utils.get_peer_id(channel)

        with closing(sqlite3.connect("data/dedut.db")) as db:
            await initialize(client, db, chats["source"])
            log.info("开始监听 %s", chats["source"])
            tail = None
            while client.is_connected():
                try:
                    tail = await scan(client, db, chats, tail)
                except Exception:
                    log.exception("读取或投递失败，将从上次成功位置重试")
                await asyncio.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run())
