"""밥값 아이콘·파비콘·링크 미리보기 이미지를 새 로고에서 다시 만든다.

    python make_icons.py            # marketing/babgap-profile-logo-3d.png, babgap-sign.png 로 생성
    python make_icons.py --logo ../marketing/babgap-profile-logo-3d.png --sign babgap-sign.png

규칙
- 홈 화면 아이콘(icon-512 / icon-192 / apple-touch-icon)은 로고 전체(밥그릇 + '밥값' 글씨)를
  흰 배경 가운데에 놓는다. 로고의 흰 여백은 잘라 내고 타일의 78%를 채운다.
- 파비콘(favicon.ico)은 16·32·48px 이라 글씨가 뭉개지므로 밥그릇+가격표 표식만 쓴다.
- 링크 미리보기(og-image.png)는 간판(babgap-sign.png)을 1200×630 순백 배경 가운데에 놓는다.
"""
import argparse
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
DEF_LOGO = os.path.join(HERE, "..", "marketing", "babgap-profile-logo-3d.png")
DEF_SIGN = os.path.join(HERE, "babgap-sign.png")
WHITE = (255, 255, 255)


def _mask(im):
    """흰 배경을 뺀 실제 그림 영역(마스크)."""
    g = im.convert("RGB")
    px = g.load()
    w, h = g.size
    m = Image.new("L", (w, h), 0)
    mp = m.load()
    for y in range(h):
        for x in range(w):
            r, gg, b = px[x, y]
            if max(255 - r, 255 - gg, 255 - b) > 12:
                mp[x, y] = 255
    return m


def bbox_of(im, y_from=0, y_to=None):
    m = _mask(im)
    if y_to is None:
        y_to = im.size[1]
    box = m.crop((0, y_from, im.size[0], y_to)).getbbox()
    if not box:
        raise SystemExit("로고에서 그림 영역을 찾지 못했습니다.")
    x0, y0, x1, y1 = box
    return x0, y0 + y_from, x1, y1 + y_from


def tile(logo, box, size, fill):
    x0, y0, x1, y1 = box
    crop = logo.crop((x0, y0, x1, y1))
    w, h = crop.size
    s = (size * fill) / max(w, h)
    crop = crop.resize((max(1, round(w * s)), max(1, round(h * s))), Image.LANCZOS)
    canvas = Image.new("RGB", (size, size), WHITE)
    canvas.paste(crop, ((size - crop.size[0]) // 2, (size - crop.size[1]) // 2), crop)
    return canvas


def write_ico(path, items):
    """크기마다 따로 그린 PNG 를 한 ICO 파일에 담는다(PIL 은 한 장을 줄여 쓰기 때문)."""
    import io as _io
    import struct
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logo", default=DEF_LOGO)
    ap.add_argument("--sign", default=DEF_SIGN)
    a = ap.parse_args()

    logo = Image.open(a.logo).convert("RGBA")
    full = bbox_of(logo)                       # 밥그릇 + '밥값'
    bowl = bbox_of(logo, 0, int(full[3] * 0.72))   # 밥그릇 + 가격표만 (글씨 위까지)

    made = []
    # 홈 화면 아이콘 — 로고 전체
    for name, size in (("icon-512.png", 512), ("icon-192.png", 192), ("apple-touch-icon.png", 180)):
        tile(logo, full, size, 0.78).save(os.path.join(HERE, name), "PNG", optimize=True)
        made.append(name)
    # 파비콘 — 16·32·48 한 파일에. 작은 칸은 그림을 조금 더 키워야 알아보인다.
    write_ico(os.path.join(HERE, "favicon.ico"),
              [(16, tile(logo, bowl, 16, 0.96)),
               (32, tile(logo, bowl, 32, 0.88)),
               (48, tile(logo, bowl, 48, 0.86))])
    made.append("favicon.ico")

    # 링크 미리보기 — 간판을 순백 배경 가운데에
    sign = Image.open(a.sign).convert("RGBA")
    sw, sh = sign.size
    og = Image.new("RGB", (1200, 630), WHITE)
    k = min((1200 * 0.90) / sw, (630 * 0.80) / sh)
    rs = sign.resize((round(sw * k), round(sh * k)), Image.LANCZOS)
    og.paste(rs, ((1200 - rs.size[0]) // 2, (630 - rs.size[1]) // 2), rs)
    og.save(os.path.join(HERE, "og-image.png"), "PNG", optimize=True)
    made.append("og-image.png")

    print("만들었습니다: " + ", ".join(made))


if __name__ == "__main__":
    sys.exit(main())
