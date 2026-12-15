import asyncio
import hashlib
import math
import re
import statistics
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, UnidentifiedImageError
from telethon.tl.types import MessageMediaDocument, MessageMediaPhoto, MessageMediaWebPage


def _dct(values, count):
    # Pair symmetric samples so even frequencies recurse on sums and odd ones use differences.
    if count == 1:
        return [2 * sum(values)]
    n = len(values)
    pairs = list(zip(values[: n // 2], reversed(values)))
    result = [0.0] * count
    result[::2] = _dct([a + b for a, b in pairs], count // 2)
    for k in range(1, count, 2):
        result[k] = sum((a - b) * 2 * math.cos(math.pi * k * (2 * i + 1) / (2 * n)) for i, (a, b) in enumerate(pairs))
    return result


def media_key(path, video):
    try:
        with Image.open(path) as image:
            raw = image.convert("L").resize((32, 32), Image.Resampling.LANCZOS).tobytes()
    except UnidentifiedImageError:
        if not video:
            raise ValueError("不支持或损坏的附件") from None
        with path.open("rb") as stream:
            return "video:sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()

    columns = [_dct(raw[i::32], 8) for i in range(32)]
    coefficients = [value for row in zip(*columns) for value in _dct(row, 8)]
    median = statistics.median(coefficients)
    bits = sum((value > median) << (63 - i) for i, value in enumerate(coefficients))
    return f"image:phash:{bits:016x}"


async def fingerprints(client, messages):
    keys = set()
    text = "".join(m.raw_text or "" for m in messages)
    text = unicodedata.normalize("NFC", re.sub(r"[\s\u00ad\u200b\u2060\ufeff]+", "", text))
    if text:
        keys.add("text:sha256:" + hashlib.sha256(text.encode()).hexdigest())

    for message in messages:
        if message.media is None or isinstance(message.media, MessageMediaWebPage):
            continue
        if not isinstance(message.media, (MessageMediaPhoto, MessageMediaDocument)):
            raise TypeError("不支持的消息类型")
        video = bool(message.video or (message.document and message.document.mime_type.startswith("video/")))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "media.bin"
            with path.open("wb") as stream:
                await client.download_media(message, file=stream)
            size = path.stat().st_size
            if not size or (message.document and size != message.document.size):
                raise ValueError("附件下载不完整")
            keys.add(await asyncio.to_thread(media_key, path, video))
    if not keys:
        raise ValueError("没有可判重的内容")
    return keys
