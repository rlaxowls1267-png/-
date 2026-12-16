# -*- coding: utf-8 -*-
"""요리(완성 요리) 사진을 외부 레시피 사이트에서 받아 data/dish_images.json 에 쌓고 menu.json 에 붙인다.

원칙
 - 사진은 '그 요리'의 사진이어야 한다. 근거(ref)로 쓰는 레시피의 제목이 요리 이름(별칭 포함)을
   담고 있으면 그 레시피의 대표 사진을 쓴다.
 - 제목이 요리 이름과 맞지 않는 근거(엉뚱한 레시피)는 사진을 쓰지 않고, 요리 이름으로 다시
   검색해 제목이 이름과 맞는 레시피의 사진만 쓴다. 그래도 없으면 사진 없음(플레이스홀더).
 - 사진을 쓰면 그 레시피(제목·주소)를 함께 남겨 화면에 출처로 표시한다.

사용
    python3 attach_dish_images.py --limit 120 --seconds 240   # 이어받기(캐시)
    python3 attach_dish_images.py --status
    python3 attach_dish_images.py --apply                     # menu.json 에 반영
"""
import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import recipe_sources as rs                             # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
SRC = os.path.join(HERE, "data", "recipe_src.json")
OUT = os.path.join(HERE, "data", "dish_images.json")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def norm(s):
    return re.sub(r"[\s·,\-\(\)\[\]/]", "", str(s or "")).lower()


def names_of(d):
    return [n for n in [d.get("name")] + list(d.get("alias") or []) if n]


def title_has(d, title):
    t = norm(title)
    return any(n and norm(n) in t for n in names_of(d))


def head_ok(url, timeout=15):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200 and str(r.headers.get("Content-Type") or "").startswith("image")
    except Exception:                                  # noqa: BLE001
        return False


def thumb_of(url, want="m"):
    """10000recipe 사진 URL 의 작은 판(_m 300x300, _s 230x150). 없으면 원본."""
    if not re.search(r"/cache/recipe/", url):
        return url
    for suf in ([want, "s", "f"] if want == "m" else [want, "m", "f"]):
        cand = re.sub(r"(_[fms])?\.(jpg|jpeg|png)$", "_" + suf + r".\2", url)
        if cand != url and head_ok(cand):
            return cand
    return url


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                  # noqa: BLE001
        return default


def save(data, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def page_image(seq, pages):
    """레시피 번호 → {image, title, url}. 이미 받은 페이지는 캐시."""
    seq = str(seq)
    if seq in pages:
        return pages[seq]
    rec = None
    try:
        d = rs.detail_10000(seq)
        if d and d.get("image"):
            rec = {"image": d["image"], "title": d.get("title") or "",
                   "url": "https://www.10000recipe.com/recipe/" + seq}
    except Exception:                                  # noqa: BLE001
        rec = None
    pages[seq] = rec
    return rec


def find_for(d, src, cache):
    """그 요리의 사진 → {"image","thumb","from"} 또는 None."""
    name = d.get("name") or ""
    # 1) 근거 레시피의 제목이 요리 이름과 맞으면 그 사진
    for s in (src.get(d["k"], {}) or {}).get("sources") or []:
        if not (s.get("seq") and title_has(d, s.get("title"))):
            continue
        rec = page_image(s["seq"], cache["pages"])
        if rec and rec.get("image"):
            return {"image": rec["image"], "from": {"site": "밥값 레시피 검증", "title": rec["title"],
                                                    "url": rec["url"]}, "how": "ref"}
    # 2) 요리 이름으로 다시 검색해 제목이 맞는 레시피의 사진
    for q in names_of(d):
        try:
            hits = rs.search_10000(q)
        except Exception:                              # noqa: BLE001
            hits = []
        time.sleep(0.1)
        good = [h for h in hits if title_has(d, h.get("title"))]
        # 이름으로 시작하는 레시피를 먼저
        good.sort(key=lambda h: (0 if norm(h["title"]).startswith(norm(q)) else 1, len(h["title"])))
        for h in good[:2]:
            rec = page_image(h["seq"], cache["pages"])
            if rec and rec.get("image"):
                return {"image": rec["image"], "from": {"site": "밥값 레시피 검증", "title": rec["title"],
                                                        "url": rec["url"]}, "how": "search"}
    return None


def status(data, menu):
    got = data.get("dishes", {})
    ok = sum(1 for d in menu if (got.get(d["k"]) or {}).get("image"))
    tried = sum(1 for d in menu if got.get(d["k"]) is not None)
    print(f"사진 있음 {ok} · 확인함 {tried} · 남음 {len(menu) - tried} / {len(menu)}")


def apply_to_menu(data, menu, path=MENU):
    got = data.get("dishes", {})
    n = 0
    for d in menu:
        v = got.get(d["k"]) or {}
        img = v.get("image")
        if img:
            d["image"] = img
            if v.get("thumb"):
                d["image_t"] = v["thumb"]
            if v.get("from"):
                d["image_from"] = v["from"]
            n += 1
        else:
            for key in ("image", "image_t", "image_from"):
                d.pop(key, None)
    save(menu, path)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--seconds", type=float, default=240)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--redo", action="store_true", help="사진 없는 요리를 다시 시도")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()

    menu = json.load(open(MENU, encoding="utf-8"))
    cache = load(OUT, {"at": None, "dishes": {}, "pages": {}})
    cache.setdefault("dishes", {})
    cache.setdefault("pages", {})
    if a.status:
        status(cache, menu)
        return
    if a.apply:
        n = apply_to_menu(cache, menu)
        cache["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        save(cache, OUT)
        print(f"menu.json 에 사진 {n}개 반영")
        status(cache, menu)
        return

    src = load(SRC, {"dishes": {}}).get("dishes", {})
    done = cache["dishes"]
    todo = [d for d in menu if (d["k"] not in done) or (a.redo and not (done.get(d["k"]) or {}).get("image"))]
    if a.limit:
        todo = todo[:a.limit]
    t0 = time.time()
    lock = threading.Lock()

    def work(d):
        got = find_for(d, src, cache)
        if got:
            got["thumb"] = thumb_of(got["image"])
            if got["thumb"] == got["image"] and not head_ok(got["image"]):
                got = None
        rec = got or {"image": None, "tried_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        with lock:
            done[d["k"]] = rec
        return d, got

    ex = ThreadPoolExecutor(max_workers=max(1, a.workers))
    futs = []
    for d in todo:
        if time.time() - t0 > a.seconds or len(futs) >= len(todo):
            break
        if len(futs) - sum(1 for f in futs if f.done()) >= a.workers * 3:
            time.sleep(0.2)
            continue
        futs.append(ex.submit(work, d))
        time.sleep(0.15)
    n = 0
    for fu in as_completed(futs):
        d, got = fu.result()
        n += 1
        if n % 10 == 0 or n == len(futs):
            cache["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            save(cache, OUT)
        print(f"[{n}/{len(futs)}] {d['name']}: {'사진 O ' + got['from']['title'][:26] if got else '사진 없음'}", flush=True)
    ex.shutdown(wait=False)
    cache["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save(cache, OUT)
    status(cache, menu)


if __name__ == "__main__":
    main()
