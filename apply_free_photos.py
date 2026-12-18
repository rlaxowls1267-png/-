# -*- coding: utf-8 -*-
"""무료 라이선스 음식 사진(검수 통과 배치)을 밥값 앱 데이터·정적 사진에 반영한다.

mapping.json (marketing/babgap-photo-audit/free-batch-01/mapping.json) 의 각 항목에 대해
 1. 원본 사진을 static/dish_imgs/free/{k}.jpg (긴 변 1200px 이하) 로 저장
 2. 썸네일을 static/dish_imgs/thumbs/{k}.jpg (320px 이하) 로 재생성
 3. data/menu_index.json · data/menu.json · data/menu_0..10.json · data/menu_10k_staging.json
    에서 그 요리(k)의 image / image_t / image_from 을 새 사진·출처로 교체
 4. data/dish_images.json · data/dish_images_10k_staging.json 의 dishes[k] 도 함께 교체

사용
    python3 apply_free_photos.py [--mapping <mapping.json>] [--dry]
"""
import argparse
import json
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
FREE_DIR = os.path.join(HERE, "static", "dish_imgs", "free")
THUMB_DIR = os.path.join(HERE, "static", "dish_imgs", "thumbs")
DEFAULT_MAPPING = os.path.join(HERE, "..", "marketing", "babgap-photo-audit",
                               "free-batch-01", "mapping.json")
MENU_FILES = ["menu_index.json", "menu.json", "menu_10k_staging.json"] + [
    "menu_%d.json" % i for i in range(11)]


def _resolve(local_path, mapping_path):
    """mapping.json 의 local_path(작업 폴더 기준 상대경로)를 실제 파일 경로로."""
    cands = [local_path,
             os.path.join(HERE, local_path),
             os.path.join(os.path.dirname(os.path.abspath(mapping_path)), local_path)]
    for c in cands:
        if os.path.exists(c):
            return c
    # local_path 가 marketing/... 로 시작하는데 mapping 폴더의 상위에서 찾는 경우
    base = os.path.basename(local_path)
    alt = os.path.join(os.path.dirname(os.path.abspath(mapping_path)), "photos", base)
    if os.path.exists(alt):
        return alt
    raise FileNotFoundError(local_path)


def save_images(src_path, k):
    im = Image.open(src_path)
    im.load()
    if im.mode != "RGB":
        im = im.convert("RGB")
    full = im.copy()
    if full.width > 1200:
        full = full.resize((1200, round(full.height * 1200 / full.width)), Image.LANCZOS)
    os.makedirs(FREE_DIR, exist_ok=True)
    full.save(os.path.join(FREE_DIR, "%s.jpg" % k), "JPEG", quality=82, optimize=True)
    th = im.copy()
    th.thumbnail((320, 320), Image.LANCZOS)
    os.makedirs(THUMB_DIR, exist_ok=True)
    th.save(os.path.join(THUMB_DIR, "%s.jpg" % k), "JPEG", quality=82, optimize=True)


def image_from_of(rec):
    """앱 image_from — 사진 밑 출처 배지(사이트·원문 링크)와 저작권 고지에 쓴다."""
    return {
        "site": "Wikimedia Commons",
        "author": rec.get("author") or "",
        "title": rec.get("author") or "",
        "license": rec.get("license") or "",
        "license_url": rec.get("license_url") or "",
        "url": rec.get("url") or "",
        "attribution": rec.get("attribution") or "",
    }


def _style_of(text):
    """기존 파일의 JSON 표기(콤마 뒤 공백 유무)를 유지한다."""
    return (", ", ": ") if '": "' in text[:80] else (",", ":")


def _dump(obj, style):
    sep, kv = style
    return json.dumps(obj, ensure_ascii=False, separators=(sep, kv))


def patch_menu_files(by_k, dry=False):
    changed = {}
    for fn in MENU_FILES:
        p = os.path.join(DATA, fn)
        if not os.path.exists(p):
            continue
        raw = open(p, encoding="utf-8").read()
        style = _style_of(raw)
        d = json.loads(raw)
        n = 0

        def walk(x):
            nonlocal n
            if isinstance(x, dict):
                k = x.get("k")
                if k in by_k and ("image" in x or "image_t" in x):
                    rec = by_k[k]
                    x["image"] = "/static/dish_imgs/free/%s.jpg" % k
                    x["image_t"] = "/static/dish_imgs/thumbs/%s.jpg" % k
                    x["image_from"] = image_from_of(rec)
                    n += 1
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        walk(d)
        if n:
            changed[fn] = n
            if not dry:
                tmp = p + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(_dump(d, style))
                os.replace(tmp, p)
    return changed


def patch_dish_image_caches(by_k, dry=False):
    """dish_images*.json 의 dishes[k] (image·thumb·from) 도 같은 값으로 맞춘다."""
    changed = {}
    for fn in ("dish_images.json", "dish_images_10k_staging.json"):
        p = os.path.join(DATA, fn)
        if not os.path.exists(p):
            continue
        raw = open(p, encoding="utf-8").read()
        style = _style_of(raw)
        d = json.loads(raw)
        dishes = d.get("dishes") or {}
        n = 0
        for k, rec in by_k.items():
            v = dishes.get(k)
            if not isinstance(v, dict):
                continue
            v["image"] = "/static/dish_imgs/free/%s.jpg" % k
            v["thumb"] = "/static/dish_imgs/thumbs/%s.jpg" % k
            v["from"] = image_from_of(rec)
            n += 1
        if n:
            changed[fn] = n
            if not dry:
                tmp = p + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(_dump(d, style))
                os.replace(tmp, p)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mapping", default=DEFAULT_MAPPING)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    items = json.load(open(a.mapping, encoding="utf-8"))
    by_k = {x["k"]: x for x in items}
    for x in items:
        src = _resolve(x["local_path"], a.mapping)
        if not a.dry:
            save_images(src, x["k"])
    print("사진 %d장 저장%s" % (len(items), " (dry)" if a.dry else ""))
    print("메뉴 파일:", patch_menu_files(by_k, a.dry))
    print("사진 캐시:", patch_dish_image_caches(by_k, a.dry))


if __name__ == "__main__":
    sys.exit(main())
