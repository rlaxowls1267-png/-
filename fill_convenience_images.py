# -*- coding: utf-8 -*-
"""편의점 꿀조합 79개의 완성 사진을 채운다.

- 근거(ref)로 적어 둔 만개의레시피 레시피의 대표 사진(그 조합의 실제 완성 사진)을 받는다.
- 외부 주소를 그대로 쓰지 않고 저장소에 포함한다(깨짐 방지):
    static/dish_imgs/{k}.jpg          큰 사진 (가로 1200 기준, 기존 dish_imgs 와 같은 규칙)
    static/dish_imgs/thumbs/{k}.jpg   작은 사진 (긴 변 320, 기존 thumbs 와 같은 규칙)
- data/convenience.json 각 항목에 image, image_t, image_from 을 넣는다.
- 원본 사진 주소는 data/convenience_img_src.json 에 기록한다.

사용:
    python3 fill_convenience_images.py            # 이미 받은 항목은 건너뛰고 채운다
    python3 fill_convenience_images.py --force    # 전부 다시 받는다
"""
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
CONV = os.path.join(HERE, "data", "convenience.json")
SRC = os.path.join(HERE, "data", "convenience_img_src.json")
FULL_DIR = os.path.join(HERE, "static", "dish_imgs")
THUMB_DIR = os.path.join(FULL_DIR, "thumbs")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def fetch_bytes(url, timeout=30, tries=3):
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9",
                "Referer": "https://www.10000recipe.com/", "Accept": "image/*,*/*;q=0.8"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                ctype = str(r.headers.get("Content-Type") or "")
                data = r.read()
            if not ctype.startswith("image/"):
                raise ValueError("not image: " + ctype)
            return data
        except Exception as e:                      # noqa: BLE001
            last = e
            time.sleep(1.5)
    raise last


def make_versions(raw):
    """원본 바이트 → (큰 사진 JPEG 바이트, 작은 사진 JPEG 바이트)."""
    im = Image.open(io.BytesIO(raw))
    im.load()
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    # 큰 사진: 가로 1200 기준(작으면 그대로)
    w, h = im.size
    if w > 1200:
        im = im.resize((1200, max(1, round(h * 1200 / w))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85, optimize=True)
    full = buf.getvalue()
    # 작은 사진: 긴 변 320
    tw, th = im.size
    scale = 320.0 / max(tw, th)
    if scale < 1:
        th_im = im.resize((max(1, round(tw * scale)), max(1, round(th * scale))), Image.LANCZOS)
    else:
        th_im = im
    buf2 = io.BytesIO()
    th_im.save(buf2, "JPEG", quality=82, optimize=True)
    return full, buf2.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()

    conv = json.load(open(CONV, encoding="utf-8"))
    dishes = conv.get("dishes") or []
    src = json.load(open(SRC, encoding="utf-8"))
    os.makedirs(THUMB_DIR, exist_ok=True)

    todo = []
    for d in dishes:
        k = d["k"]
        meta = src.get(k) or {}
        if not meta.get("image"):
            print("SKIP(no source image):", k)
            continue
        full_path = os.path.join(FULL_DIR, k + ".jpg")
        thumb_path = os.path.join(THUMB_DIR, k + ".jpg")
        if (not a.force) and os.path.exists(full_path) and os.path.exists(thumb_path) \
                and os.path.getsize(full_path) > 10000 and os.path.getsize(thumb_path) > 2000:
            continue
        todo.append((d, meta, full_path, thumb_path))

    errors = []

    def work(item):
        d, meta, full_path, thumb_path = item
        k = d["k"]
        try:
            raw = fetch_bytes(meta["image"])
            full, thumb = make_versions(raw)
            with open(full_path, "wb") as f:
                f.write(full)
            with open(thumb_path, "wb") as f:
                f.write(thumb)
            return k, len(full), len(thumb), None
        except Exception as e:                      # noqa: BLE001
            return k, 0, 0, repr(e)

    if todo:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            for k, nf, nt, err in ex.map(work, todo):
                if err:
                    errors.append((k, err))
                    print("FAIL", k, err)
                else:
                    print("OK  ", k, nf, nt)
        time.sleep(0.2)

    filled = 0
    for d in dishes:
        k = d["k"]
        meta = src.get(k) or {}
        full_path = os.path.join(FULL_DIR, k + ".jpg")
        thumb_path = os.path.join(THUMB_DIR, k + ".jpg")
        if not (os.path.exists(full_path) and os.path.exists(thumb_path)):
            continue
        d["image"] = "/static/dish_imgs/%s.jpg" % k
        d["image_t"] = "/static/dish_imgs/thumbs/%s.jpg" % k
        d["image_from"] = {
            "site": "만개의레시피",
            "title": meta.get("title") or "",
            "url": "https://www.10000recipe.com/recipe/%s" % meta.get("seq"),
        }
        filled += 1

    conv["at"] = time.strftime("%Y-%m-%d")
    tmp = CONV + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(conv, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONV)
    print("사진 채운 항목 %d / %d · 실패 %d" % (filled, len(dishes), len(errors)))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
