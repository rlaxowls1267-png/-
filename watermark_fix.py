# -*- coding: utf-8 -*-
"""워터마크(출처 글자) 박힌 요리 사진을 '같은 요리의 깨끗한 사진'으로 바꾼다.

동작
 1. data/watermark_scan.json 에서 걸린 사진(url/text) 목록을 읽는다.
 2. 그 사진을 쓰는 요리마다 만개의레시피에서 같은 요리 이름이 제목에 든 레시피를 다시 찾는다.
 3. 후보 사진을 받아 OCR로 '출처 글자 없음'을 확인한 첫 사진을 쓴다(유료 API 없음).
 4. 큰 사진은 원본 주소를 image 에, 작은 사진(긴 변 320)은 static/dish_imgs/thumbs/{k}.jpg 에 넣는다.
 5. data 전체(menu_index, menu_*, dish_images*, 10k staging)에서 그 요리의 image/image_t/image_from 을 함께 고친다.
 6. 처리 내역은 data/watermark_fix_log.json 에 남긴다(이어받기).

사용
    python3 watermark_fix.py --limit 50
    python3 watermark_fix.py --status
"""
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import recipe_sources as rs                              # noqa: E402

DATA = os.path.join(HERE, "data")
SCAN = os.path.join(DATA, "watermark_scan.json")
LOG = os.path.join(DATA, "watermark_fix_log.json")
FULL_DIR = os.path.join(HERE, "static", "dish_imgs")
THUMB_DIR = os.path.join(FULL_DIR, "thumbs")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
from PIL import Image                                    # noqa: E402

_URL_RE = re.compile(r"(https?[:;/]{1,3}|www\.|\.com|\.co\.kr|blog\.|cafe\.)", re.I)
_WORDS = ["noodlefoodle", "foodbank", "tistory", "blog.naver", "naver.com", "daum.net",
          "cafe.naver", "egloos", "brunch", "copyright", "©", "무단", "permission", "출처"]


def norm(s):
    return re.sub(r"[\s·,\-\(\)\[\]/]", "", str(s or "")).lower()


def fetch_img(url):
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://www.10000recipe.com/", "Accept": "image/*"})
            b = urllib.request.urlopen(req, timeout=20).read()
            if len(b) < 2048:
                raise ValueError("tiny")
            return b
        except Exception:                                # noqa: BLE001
            time.sleep(0.8)
    return None


def ocr_ok(raw):
    """사진에 출처 글자가 없으면 True. OCR 실패는 보수적으로 False."""
    from rapidocr_onnxruntime import RapidOCR
    global _OCR
    try:
        o = _OCR
    except NameError:
        o = RapidOCR()
        _OCR = o
    try:
        res, _ = o(Image.open(io.BytesIO(raw)).convert("RGB"))
    except Exception:                                    # noqa: BLE001
        return False, ["ocr-error"]
    # 사진에 글자가 하나라도 읽히면 쓰지 않는다.
    # 출처 글자·블로그 주소뿐 아니라 'Dining Table' 같은 사이트 이름 로고도 걸러야 하기 때문.
    bad = [t for _b, t, s in (res or []) if s >= 0.5 and len(t.strip()) >= 2]
    return (not bad), bad[:3]


def save_versions(raw, k):
    im = Image.open(io.BytesIO(raw))
    im.load()
    if im.mode != "RGB":
        im = im.convert("RGB")
    full = im.copy()
    if full.width > 1200:
        full = full.resize((1200, round(full.height * 1200 / full.width)), Image.LANCZOS)
    os.makedirs(THUMB_DIR, exist_ok=True)
    th = im.copy()
    th.thumbnail((320, 320), Image.LANCZOS)
    tp = os.path.join(THUMB_DIR, "%s.jpg" % k)
    th.save(tp, "JPEG", quality=82, optimize=True)
    return tp


def candidates(name):
    """같은 요리 이름이 제목에 든 만개의레시피 레시피들."""
    out, seen = [], set()
    for q in (name, name + " 만들기", name + " 레시피", name + " 황금레시피", name + " 집밥"):
        try:
            hits = rs.search_10000(q)
        except Exception:                                # noqa: BLE001
            hits = []
        for h in hits:
            n = norm(h["title"])
            if norm(name) and norm(name) in n and h["seq"] not in seen:
                seen.add(h["seq"])
                out.append(h)
        if len(out) >= 12:
            break
    return out[:12]


def fix_one(k, name, bad_url):
    for h in candidates(name):
        try:
            page = rs.fetch(h["url"])
            img = rs._image_of(page, rs._ld_recipe(page))
        except Exception:                                # noqa: BLE001
            continue
        if not img or img == bad_url:
            continue
        raw = fetch_img(img)
        if not raw:
            continue
        ok, why = ocr_ok(raw)
        if not ok:
            continue
        tp = save_versions(raw, k)
        return {"k": k, "name": name, "old": bad_url, "image": img,
                "image_t": "/static/dish_imgs/thumbs/%s.jpg" % k,
                "ref": {"site": "만개의레시피", "title": h["title"], "url": h["url"]}}
    return None


def patch_data(fixes):
    """data 전체에서 요리 k 의 image/image_t/image_from 을 새 값으로 바꾼다."""
    by_k = {f["k"]: f for f in fixes}
    # 메뉴·사진 데이터만 손댄다(가격·쿠팡 등 다른 데이터는 건드리지 않음)
    files = [f for f in os.listdir(DATA) if re.fullmatch(
        r"(menu|menu_\d+|menu_index|menu_10k_staging|menu_10k_excluded|dish_images|"
        r"dish_images_10k_staging|dish_images_10k|convenience)\.json", f)]
    changed = {}
    for fn in files:
        p = os.path.join(DATA, fn)
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:                                # noqa: BLE001
            continue
        n = 0

        def walk(x):
            nonlocal n
            if isinstance(x, dict):
                if x.get("k") in by_k and ("image" in x or "image_t" in x):
                    f = by_k[x["k"]]
                    x["image"] = f["image"]
                    x["image_t"] = f["image_t"]
                    if "image_from" in x or fn.startswith("menu_"):
                        x["image_from"] = f["ref"]
                    n += 1
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        if fn in ("watermark_scan.json", "watermark_fix_log.json"):
            continue
        walk(d)
        if n:
            tmp = p + ".tmp"
            json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
            os.replace(tmp, p)
            changed[fn] = n
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--only-k", default=None, help="이 요리 하나만 고친다")
    a = ap.parse_args()
    scan = json.load(open(SCAN, encoding="utf-8"))
    try:
        log = json.load(open(LOG, encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        log = {"done": {}, "failed": {}}
    idx = json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))
    by_url = {}
    for r in idx:
        by_url.setdefault(r.get("image") or "", []).append(r)

    todo = []
    for u, v in scan.items():
        if v.get("verdict") not in ("url", "text"):
            continue
        if u in log["done"] or u in log["failed"]:
            continue
        for r in by_url.get(u, []):
            todo.append((r["k"], r["name"], u))
    if a.status:
        print("고칠 요리", len(todo), "| 끝", len(log["done"]), "| 실패", len(log["failed"]))
        return
    if a.only_k:
        todo = [t for t in todo if t[0] == a.only_k]
    batch = todo[:a.limit]
    fixes = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(fix_one, k, n, u): (k, u) for k, n, u in batch}
        for f in as_completed(futs):
            k, u = futs[f]
            try:
                got = f.result()
            except Exception:                            # noqa: BLE001
                got = None
            if got:
                fixes.append(got)
                log["done"][u] = got
            else:
                log["failed"][u] = {"k": k, "at": time.strftime("%Y-%m-%d %H:%M")}
            print(("OK  " if got else "FAIL"), k, flush=True)
    changed = patch_data(fixes) if fixes else {}
    json.dump(log, open(LOG, "w", encoding="utf-8"), ensure_ascii=False)
    print("교체", len(fixes), "/", len(batch), changed)


if __name__ == "__main__":
    main()


# ── 테두리에 박힌 출처 글자 잘라내기 ─────────────────────────────────────
def crop_plan(boxes, w, h):
    """출처 글자가 테두리에 있으면 잘라낼 좌표를 돌려준다. (left, top, right, bottom)"""
    ys0 = min(b["y0"] for b in boxes) * h
    ys1 = max(b["y1"] for b in boxes) * h
    xs0 = min(b["x0"] for b in boxes) * w
    xs1 = max(b["x1"] for b in boxes) * w
    m = max(6, int(h * 0.012))                       # 글자 위 여유
    if ys1 <= h * 0.12:                              # 위쪽
        top = int(ys1 + m)
        if top <= h * 0.15:
            return (0, top, w, h)
    if ys0 >= h * 0.86:                              # 아래쪽
        bottom = int(ys0 - m)
        if bottom >= h * 0.80:
            return (0, 0, w, bottom)
    if xs1 <= w * 0.18:                              # 왼쪽
        left = int(xs1 + m)
        if left <= w * 0.20:
            return (left, 0, w, h)
    if xs0 >= w * 0.82:                              # 오른쪽
        right = int(xs0 - m)
        if right >= w * 0.80:
            return (0, 0, right, h)
    return None


def save_local(raw_or_path, k, box):
    """잘라낸 사진을 static/dish_imgs/fixed/{k}.jpg + thumbs/{k}.jpg 로 저장."""
    im = Image.open(raw_or_path)
    im.load()
    if im.mode != "RGB":
        im = im.convert("RGB")
    im = im.crop(box)
    if im.width > 800:
        im = im.resize((800, round(im.height * 800 / im.width)), Image.LANCZOS)
    d = os.path.join(FULL_DIR, "fixed")
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, "%s.jpg" % k)
    im.save(fp, "JPEG", quality=78, optimize=True)
    th = im.copy()
    th.thumbnail((320, 320), Image.LANCZOS)
    os.makedirs(THUMB_DIR, exist_ok=True)
    tp = os.path.join(THUMB_DIR, "%s.jpg" % k)
    th.save(tp, "JPEG", quality=82, optimize=True)
    return "/static/dish_imgs/fixed/%s.jpg" % k, "/static/dish_imgs/thumbs/%s.jpg" % k
