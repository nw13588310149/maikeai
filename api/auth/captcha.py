"""图形验证码：4 位字符 PNG，答案只存哈希，一次性，5 分钟有效。"""
from __future__ import annotations

import base64
import io
import random
import secrets
import uuid
from datetime import timedelta

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.crypto import sha256_hex
from ..core.db import utcnow
from ..models import Captcha

ALPHABET = "ACDEFHJKLMNPRTUVWXY34679"
TEST_BYPASS: dict[str, str] = {}   # 测试里预置答案：captcha_id -> code


def _font(size: int):
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _render(code: str) -> bytes:
    w, h = 132, 48
    img = Image.new("RGB", (w, h), (240, 248, 250))
    draw = ImageDraw.Draw(img)
    rnd = random.Random(secrets.randbits(32))
    for _ in range(6):
        draw.line([(rnd.randint(0, w), rnd.randint(0, h)), (rnd.randint(0, w), rnd.randint(0, h))],
                  fill=(rnd.randint(120, 200), rnd.randint(150, 210), rnd.randint(160, 220)), width=1)
    font = _font(30)
    for i, ch in enumerate(code):
        glyph = Image.new("RGBA", (40, 46), (0, 0, 0, 0))
        ImageDraw.Draw(glyph).text((6, 4), ch, font=font,
                                   fill=(rnd.randint(10, 60), rnd.randint(60, 110), rnd.randint(90, 140)))
        glyph = glyph.rotate(rnd.randint(-25, 25), resample=Image.BICUBIC, expand=False)
        img.paste(glyph, (8 + i * 30 + rnd.randint(-3, 3), rnd.randint(-2, 4)), glyph)
    for _ in range(80):
        draw.point((rnd.randint(0, w - 1), rnd.randint(0, h - 1)), fill=(rnd.randint(80, 180),) * 3)
    img = img.filter(ImageFilter.SMOOTH)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def create(db: Session) -> dict:
    code = "".join(secrets.choice(ALPHABET) for _ in range(4))
    cid = uuid.uuid4().hex
    db.execute(delete(Captcha).where(Captcha.expires_at < utcnow()))
    db.add(Captcha(id=cid, answer_hash=sha256_hex(code.upper()), expires_at=utcnow() + timedelta(minutes=5)))
    db.commit()
    if get_settings().env == "test":
        TEST_BYPASS[cid] = code
    return {"id": cid, "image": "data:image/png;base64," + base64.b64encode(_render(code)).decode()}


def verify(db: Session, cid: str | None, code: str | None) -> bool:
    if not cid or not code:
        return False
    row = db.get(Captcha, cid)
    if not row or row.used or row.expires_at < utcnow():
        return False
    row.used = True
    db.flush()
    return secrets.compare_digest(row.answer_hash, sha256_hex(code.strip().upper()))
