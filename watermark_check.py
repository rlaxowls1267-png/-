# -*- coding: utf-8 -*-
"""밥값 사진 워터마크(출처 글자·블로그 주소·사이트 이름) 전수 점검기.

원칙
 - 사진 안에 박힌 '출처 글자'(blog.naver.com/..., tistory, 사이트 이름, copyright 문구)를 찾아낸다.
 - 사진은 외부(만개의레시피 등)에서 그대로 받아 OCR로 글자를 읽는다. 유료 API는 쓰지 않는다.
 - 결과는 data/watermark_scan.json 에 쌓고, 다시 돌리면 이미 본 사진은 건너뛴다(이어받기).

사용
    python3 watermark_check.py --download 300     # 사진 내려받기(이어받기)
    python3 watermark_check.py --ocr 300          # 내려받은 사진 OCR 점검
    python3 watermark_check.py --status
    python3 watermark_check.py --report           # 걸린 사진 목록
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OUT = os.path.join(DATA, "watermark_scan.json")
IMGDIR = "/workspace/tmp/wm_imgs"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 워터마크로 보는 글자 — 주소·사이트 이름·저작권 문구
SITE_WORDS = [
    "noodlefoodle", "yeye-foodbank", "foodbank", "tistory", "blog.naver", "blog.daum",
    "naver.com", "daum.net", "cafe.naver", "egloos", "brunch.co.kr", "wordpress",
    "instagram", "youtube.com", "10000recipe", "만개의레시피", "만개", "cookpad",
    "allrecipes", "copyright", "©", "(c)", "무단", "permission", "출처",
]
URL_RE = re.compile(r"(https?[:;/]{1,3}|www\.|\.com|\.co\.kr|\.kr/|blog\.|cafe\.)", re.I)
CJK_RE = re.compile(r"[\u3131-\u318E\u4E00-\u9FFF]")


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def img_path(url):
    return os.path.join(IMGDIR, hashlib.sha1(url.encode()).hexdigest() + ".jpg")


def load():
    try:
        return json.load(open(OUT, encoding="utf-8"))
    except Exception:
        return {}


def save(d):
    tmp = OUT + ".tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, OUT)


def rows():
    """사진 주소 → 그 사진을 쓰는 요리들."""
    idx = json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))
    m = {}
    for r in idx:
        u = r.get("image") or ""
        if u.startswith("http"):
            m.setdefault(u, []).append({"k": r.get("k"), "name": r.get("name")})
    return m


def download(url):
    p = img_path(url)
    if os.path.exists(p) and os.path.getsize(p) > 1024:
        return p, "cached"
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://www.10000recipe.com/", "Accept": "image/*"})
            data = urllib.request.urlopen(req, timeout=20).read()
            if len(data) < 1024:
                raise ValueError("tiny")
            os.makedirs(IMGDIR, exist_ok=True)
            open(p, "wb").write(data)
            return p, "ok"
        except Exception as e:                              # noqa: BLE001
            err = str(e)
            time.sleep(1.0)
    return None, err


def ocr_text(path):
    from rapidocr_onnxruntime import RapidOCR
    from PIL import Image
    import numpy as np
    global _OCR
    try:
        o = _OCR
    except NameError:
        o = RapidOCR()
        _OCR = o
    im = Image.open(path).convert("RGB")
    if max(im.size) > 1600:                 # 너무 큰 사진은 줄여서 읽는다(프로세스가 죽는 것을 막음)
        im.thumbnail((1600, 1600), Image.LANCZOS)
    res, _ = o(np.array(im))
    return [(round(s, 3), t) for _, t, s in (res or [])]


def verdict(texts):
    """(flag, 근거글자들) — flag: url / site / cjk / clean"""
    bad = []
    for score, t in texts:
        if score < 0.45 or len(t) < 3:
            continue
        low = t.lower()
        if URL_RE.search(t):
            bad.append(t)
        elif any(w in low for w in SITE_WORDS):
            bad.append(t)
        elif CJK_RE.search(t) and len(t) >= 4:
            # 한글 워터마크는 OCR이 깨져 한자·자모로 읽힌다(예: 品昌音 ← 쭈끼맘)
            bad.append(t)
    if not bad:
        return "clean", []
    if any(URL_RE.search(t) for t in bad):
        return "url", bad[:4]
    return "text", bad[:4]


def ocr_boxes(path):
    from rapidocr_onnxruntime import RapidOCR
    from PIL import Image
    import numpy as np
    global _OCR
    try:
        o = _OCR
    except NameError:
        o = RapidOCR()
        _OCR = o
    im = Image.open(path).convert("RGB")
    w, h = im.size
    if max(im.size) > 1600:
        im.thumbnail((1600, 1600), Image.LANCZOS)
        w, h = im.size
    res, _ = o(np.array(im))
    out = []
    for box, t, s in (res or []):
        xs = [pt[0] for pt in box]; ys = [pt[1] for pt in box]
        out.append({"t": t, "s": round(float(s), 3),
                    "x0": round(min(xs) / w, 3), "x1": round(max(xs) / w, 3),
                    "y0": round(min(ys) / h, 3), "y1": round(max(ys) / h, 3)})
    return out


def _boxes_job(item):
    u, p = item
    try:
        return u, {"boxes": ocr_boxes(p)}
    except Exception as e:                                  # noqa: BLE001
        return u, {"boxes_err": str(e)[:60]}


def _ocr_job(item):
    u, p = item
    try:
        texts = ocr_text(p)
        v, hits = verdict(texts)
        return u, {"verdict": v, "hits": hits, "texts": [t for _s, t in texts][:8]}
    except Exception as e:                                  # noqa: BLE001
        return u, {"error": str(e)[:80]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", type=int, default=0)
    ap.add_argument("--ocr", type=int, default=0)
    ap.add_argument("--boxes", type=int, default=0)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    map_ = rows()
    db = load()
    if a.status:
        urls = list(map_)
        got = [u for u in urls if db.get(u, {}).get("verdict")]
        err = [u for u in urls if db.get(u, {}).get("error")]
        print("사진 주소", len(urls), "| 점검 완료", len(got), "| 실패", len(err),
              "| 남음", len(urls) - len(got) - len(err))
        return
    if a.report:
        hits = [(u, v) for u, v in db.items() if v.get("verdict") in ("url", "text")]
        hits.sort(key=lambda x: -len(x[1].get("hits") or []))
        print("걸린 사진", len(hits))
        for u, v in hits[:80]:
            print(v["verdict"], "|", ",".join(v.get("hits") or [])[:60], "|",
                  map_.get(u, [{}])[0].get("name"), "|", u.split("/")[-1])
        return
    if a.download:
        todo = [u for u in map_ if not (os.path.exists(img_path(u)) and os.path.getsize(img_path(u)) > 1024)]
        todo = todo[:a.download]
        n = 0
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            futs = {ex.submit(download, u): u for u in todo}
            for f in as_completed(futs):
                u = futs[f]
                p, st = f.result()
                db.setdefault(u, {})["dl"] = st
                n += 1
                if n % 200 == 0:
                    print(n, flush=True)
        save(db)
        print("내려받기", n)
        return
    if a.boxes:
        todo = [u for u in map_ if db.get(u, {}).get("verdict") in ("url", "text")
                and not db.get(u, {}).get("boxes")]
        todo = todo[:a.boxes]
        from concurrent.futures import ProcessPoolExecutor
        n = 0
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            for u, res in ex.map(_boxes_job, [(u, img_path(u)) for u in todo], chunksize=8):
                db.setdefault(u, {}).update(res)
                n += 1
                if n % 100 == 0:
                    save(db)
                    print(n, flush=True)
        save(db)
        print("박스", n)
        return
    if a.ocr:
        todo = [u for u in map_ if os.path.exists(img_path(u)) and not db.get(u, {}).get("verdict")]
        todo = todo[:a.ocr]
        from concurrent.futures import ProcessPoolExecutor
        n = 0
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            for u, res in ex.map(_ocr_job, [(u, img_path(u)) for u in todo], chunksize=8):
                db.setdefault(u, {}).update(res)
                n += 1
                if n % 100 == 0:
                    save(db)
                    print(n, flush=True)
        save(db)
        print("점검", n)
        return
    ap.print_help()


if __name__ == "__main__":
    main()
