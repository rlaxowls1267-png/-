# -*- coding: utf-8 -*-
"""모든 재료의 쿠팡 최저가를 식비세이버에서 받아 data/live_prices.json 과 data/prices.json 을 갱신한다.

- 소분 우선: 요리에 1~2번 쓸 양(기준 사용량의 1.5~30배)에 들어오는 가장 작은 팩을 고른다.
- 결과는 기존 prices.json 과 같은 스키마 + unit_price·leftover_uses 를 저장.
- 실패한 재료는 기존 단가를 유지하고 목록을 남긴다.

사용:
    python3 collect_prices.py                 # menu.json items 의 모든 재료
    python3 collect_prices.py --limit 100 --workers 3
    python3 collect_prices.py --names 대파,마늘
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
import price_source as ps                            # noqa: E402
import recipe_sources as rs                          # noqa: E402
from qty import Q                                    # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
LIVE = os.path.join(HERE, "data", "live_prices.json")
BOOK = os.path.join(HERE, "data", "prices.json")
LPTAG = "AF0945470"


def target_grams(name):
    """그 재료를 요리 한 번에 쓰는 대략의 양(g)."""
    q = Q.get(name)
    if not q:
        return 100.0
    unit, side, main, gu = q
    amt = main or side or 1
    if unit in ("g", "ml"):
        return float(amt)
    return float(amt) * (gu or 1)


REF_BOOK = {}


def ref_unit(name):
    """참고 단가표의 100g당 가격 (있으면)."""
    v = REF_BOOK.get(name) or {}
    if v.get("price") and v.get("pack_g"):
        return v["price"] * 100.0 / v["pack_g"]
    return None


def pick_small(name, cards, target):
    bad = [w for w in ps.PROCESSED if w not in name]
    rows = []
    for c in cards:
        if "쿠팡" not in c["platform"]:
            continue
        t = c["title"]
        if name not in t:
            continue
        if t.find(name) > 30:
            continue
        if any(w in t for w in bad):
            continue
        if any(w in t for w in ("없이", "무첨가", "첨가", "풍미", "들어간", "사용한", "함유", "대신", "겸용")):
            continue
        pg = ps.pack_grams(c["spec"], name) if hasattr(ps, "pack_grams") else ps.pack_grams(c["spec"])
        if not pg:
            continue
        rows.append((pg, c["price"] * 100.0 / pg, c))
    if not rows:
        return None
    # 1~2번 쓸 수 있는 소분 중 '실제 결제 금액'이 작은 것 → 남는 양·단가 순
    lo, hi = target * 1.2, target * 80
    def ok_price(r):
        return r[2]["price"] <= 30000
    small = [r for r in rows if lo <= r[0] <= hi and ok_price(r)]
    if small:
        small.sort(key=lambda r: (r[2]["price"], r[0], r[1]))
        pg, per100, c = small[0]
    else:
        wide = [r for r in rows if lo <= r[0] <= hi]
        if wide:
            wide.sort(key=lambda r: (r[2]["price"], r[0]))
            pg, per100, c = wide[0]
        else:
            rows.sort(key=lambda r: (r[2]["price"], r[0], r[1]))
            pg, per100, c = rows[0]
    ru = ref_unit(name)
    if ru and not (ru * 0.35 <= per100 <= ru * 3.0):
        return None
    if c["price"] > 30000 and pg / max(1.0, target) > 40:
        return None
    return {
        "n": name,
        "pack": c["spec"],
        "pack_g": int(round(pg)),
        "price": c["price"],
        "prod": c["title"],
        "url": ("https://www.coupang.com/np/search?q="
                + urllib.parse.quote(c["title"]) + "&lptag=" + LPTAG),
        "unit_price": int(round(per100)),
        "leftover_uses": round(pg / max(1.0, target), 1),
        "checked": c.get("checked") or time.strftime("%m. %d."),
        "src": "sikbisaver",
        "via": "식비세이버 " + c["pid"],
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def names_from_menu():
    m = json.load(open(MENU, encoding="utf-8"))
    names = sorted({i["n"] for d in m for i in (d.get("items") or [])})
    return names


def collect(names, workers=3, delay=1.0, out=LIVE):
    try:
        REF_BOOK.update(json.load(open(BOOK, encoding="utf-8")))
    except Exception:
        pass
    try:
        data = json.load(open(out, encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        data = {"at": None, "items": {}}
    items = data.setdefault("items", {})
    ok, fail = 0, []

    def work(n):
        try:
            got = None
            for q in [n] + ([ps.ALIAS_QUERY[n]] if n in getattr(ps, "ALIAS_QUERY", {}) else []):
                page = ps.fetch(q)
                got = pick_small(n if q == n else q, [dict(c, title=c["title"]) for c in ps.parse_cards(page)], target_grams(n))
                if got:
                    got["n"] = n
                    break
            time.sleep(delay)
            return n, got, None
        except Exception as e:                       # noqa: BLE001
            time.sleep(delay)
            return n, None, repr(e)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(work, n): n for n in names}
        for i, fu in enumerate(as_completed(futs), 1):
            n, got, err = fu.result()
            if got:
                items[n] = got
                ok += 1
                print(f"[{i}/{len(names)}] {n}: {got['price']}원 {got['pack']} "
                      f"({got['unit_price']}원/100g, 약 {got['leftover_uses']}회분)", flush=True)
            else:
                fail.append((n, err or "쿠팡 카드 없음/용량 파싱 실패"))
                print(f"[{i}/{len(names)}] {n}: 실패", flush=True)
            if i % 25 == 0:
                data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                ps.save(data, out)
    data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    data["src"] = "sikbisaver"
    ps.save(data, out)
    return ok, fail


def merge_book(out=LIVE, book_path=BOOK):
    """수집값을 prices.json(참고 단가표)에 합쳐 오프라인에서도 최신값을 쓰게 한다."""
    live = json.load(open(out, encoding="utf-8")).get("items", {})
    book = json.load(open(book_path, encoding="utf-8"))
    if not os.path.exists(book_path + ".orig"):
        json.dump(book, open(book_path + ".orig", "w", encoding="utf-8"), ensure_ascii=False)
    changed = 0
    for n, v in live.items():
        cur = book.get(n) or {}
        if v.get("price") and v.get("pack_g"):
            book[n] = {
                "n": n, "pack": v["pack"], "pack_g": v["pack_g"], "price": v["price"],
                "prod": v["prod"], "url": v["url"], "src": "sikbisaver",
                "checked": v.get("checked"), "unit_price": v.get("unit_price"),
                "leftover_uses": v.get("leftover_uses"),
                "via": v.get("via"),
            }
            if (cur.get("price") != v["price"]) or (cur.get("pack") != v["pack"]):
                changed += 1
    json.dump(book, open(book_path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    return changed, len(book)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--no-merge", action="store_true")
    a = ap.parse_args()
    if a.names:
        names = [x.strip() for x in a.names.split(",") if x.strip()]
    else:
        names = names_from_menu()
    if a.limit:
        names = names[:a.limit]
    ok, fail = collect(names, workers=a.workers, delay=a.delay)
    print(f"\n성공 {ok} · 실패 {len(fail)}")
    for n, why in fail[:40]:
        print("  실패:", n, "-", why)
    if not a.no_merge:
        changed, total = merge_book()
        print(f"prices.json 갱신 {changed}건 · 총 {total}개 재료")


if __name__ == "__main__":
    main()
