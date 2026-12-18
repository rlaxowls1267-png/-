# -*- coding: utf-8 -*-
"""밥값 아이콘·파비콘·링크 미리보기 — 웜피치(A1 미니멀 웜피치 · B1 대표 배너) 기준 (2026-12-18).

    python make_icons.py

규칙
- 홈 화면 아이콘(icon-512 / icon-192 / apple-touch-icon)은 A1 미니멀 웜피치(웜 피치 바탕 + 크림 글로우 +
  그릇·'밥값' 세로 조합)를 그 크기 그대로 다시 그린다.
  (marketing/brand-refresh-v1/assets/a1-profile-1080.png 와 같은 코드 — build_logo.a1_asset)
- 파비콘(favicon.ico)은 16·32·48px 이라 글씨가 뭉개지므로 A1 의 밥그릇+가격표 표식만
  웜 피치 바탕에 크게 놓는다.
- 링크 미리보기(og-image.png)는 B1 대표 배너(1200×630)를 그대로 쓴다.
"""
import os
import struct
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "marketing", "brand-refresh-v1", "src"))
import bfkit as K  # noqa: E402

B1 = os.path.join(ROOT, "marketing", "brand-refresh-v1", "assets", "b1-banner-1200x630.png")


def write_ico(path, items):
    """크기마다 따로 그린 PNG 를 한 ICO 파일에 담는다(PIL 은 한 장을 줄여 쓰기 때문)."""
    import io as _io
    blobs = []
    for size, im in items:
        buf = _io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        blobs.append((size, buf.getvalue()))
    head = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, body = b"", b""
    for size, data in blobs:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        body += data
        offset += len(data)
    with open(path, "wb") as f:
        f.write(head + entries + body)


def a1_tile(size):
    """A1 미니멀 웜피치 — 앱 아이콘용 정사각 타일 (1080 자산과 같은 비율)."""
    c = K.bg_peach(size, size).convert("RGBA")
    K.logo_lockup(c, size / 2, size * 0.50, size * 0.52, gap_ratio=0.10)
    return c.convert("RGB")


def a1_bowl(size):
    """A1 의 밥그릇+가격표 표식만 크게 — 작은 파비콘용."""
    c = K.bg_peach(size, size).convert("RGBA")
    bowl = K.sign_piece("bowl")
    bw = int(round(size * 0.80))
    bh = int(round(bw * bowl.height / bowl.width))
    K.paste_multiply(c, bowl, ((size - bw) / 2, (size - bh) / 2), (bw, bh))
    return c.convert("RGB")


def main():
    made = []
    # 홈 화면 아이콘 — A1 미니멀 웜피치
    for name, size in (("icon-512.png", 512), ("icon-192.png", 192), ("apple-touch-icon.png", 180)):
        a1_tile(size).save(os.path.join(HERE, name), "PNG", optimize=True)
        made.append(name)
    # 파비콘 — 16·32·48 한 파일에. 작은 칸은 밥그릇+가격표 표식만 크게.
    write_ico(os.path.join(HERE, "favicon.ico"),
              [(16, a1_bowl(16)),
               (32, a1_bowl(32)),
               (48, a1_bowl(48))])
    made.append("favicon.ico")

    # 링크 미리보기 — B1 대표 배너(1200×630)를 그대로
    og = Image.open(B1).convert("RGB")
    if og.size != (1200, 630):
        raise SystemExit("B1 배너 크기가 1200×630 이 아닙니다: %s" % (og.size,))
    og.save(os.path.join(HERE, "og-image.png"), "PNG", optimize=True)
    made.append("og-image.png")

    print("만들었습니다: " + ", ".join(made))


if __name__ == "__main__":
    sys.exit(main())
