# -*- coding: utf-8 -*-
"""가격이 빈 재료의 시세 근거를 식비세이버 카드에서 모은다 (쿠팡 우선, 없으면 다른 판매처).

- 재료 이름 그대로 검색(n=80) → 실패하면 small_pack.QUERY_ALIAS 의 다른 검색어.
- 괄호 밖 상품명에 재료 이름이 낱말로 들어 있어야 한다(pick2.title_ok).
- 결과: work/new_prices.json  {"items":{이름:레코드}, "fail":{이름:이유}}
사용: python3 work/fetch_prices.py --budget 250 [--workers 3] [--limit N]
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
sys.path.insert(0, os.path.join(HERE, "work"))

import collect_prices as cp          # noqa: E402
import pick2                          # noqa: E402
import siva                           # noqa: E402
import small_pack as spk              # noqa: E402

OUT = os.path.join(HERE, "work", "new_prices.json")
BOOK = os.path.join(HERE, "data", "prices.json")
FREE = {"물", "얼음", "찬물", "뜨거운물", "끓는물", "따뜻한물", "미지근한물", "정수물", "생수",
        "정수한물", "김치국물", "김칫국물"}
LOCK = threading.Lock()


def missing_names():
    import collections
    ing = collections.Counter()
    for i in range(11):
        p = os.path.join(HERE, "data", "menu_%d.json" % i)
        if not os.path.exists(p):
            continue
        for d in json.load(open(p, encoding="utf-8")):
            for it in d.get("items") or []:
                n = (it.get("n") or "").strip()
                if n:
                    ing[n] += 1
    book = json.load(open(BOOK, encoding="utf-8"))
    names = [n for n in ing if n not in book and n not in FREE]
    names.sort(key=lambda n: -ing[n])
    return names


def queries(name):
    q = [name]
    for alt in spk.QUERY_ALIAS.get(name, []):
        if alt not in q:
            q.append(alt)
    return q


def load():
    try:
        return json.load(open(OUT, encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        return {"at": None, "items": {}, "fail": {}}


def save(d):
    d["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with LOCK:
        tmp = OUT + ".tmp"
        json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        os.replace(tmp, OUT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=float, default=240)
    ap.add_argument("--delay", type=float, default=0.2)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--names")
    ap.add_argument("--retry-fail", action="store_true")
    a = ap.parse_args()
    cp.load_cat()
    d = load()
    if a.retry_fail:
        d["fail"] = {}
    names = [x.strip() for x in a.names.split(",")] if a.names else missing_names()
    todo = [n for n in names if n not in d["items"] and n not in d["fail"]]
    if a.limit:
        todo = todo[:a.limit]
    print("남은 대상 %d개 (성공 %d · 실패 %d)" % (len(todo), len(d["items"]), len(d["fail"])), flush=True)

    def work(n):
        t0 = time.time()
        tgt = cp.target_grams(n)
        why = ""
        for q in queries(n):
            if time.time() - t0 > 45:
                break
            try:
                cards = siva.parse(siva.fetch(q))
            except Exception as e:                   # noqa: BLE001
                why = "요청 실패 %r" % (e,)
                continue
            if not cards:
                why = "검색 0건(%s)" % q
                continue
            got = pick2.pick(n, cards, tgt, cp.CAT_CAP.get(cp.CAT.get(n) or "기타"), any_platform=True)
            if got:
                return n, got, None
            why = "맞는 카드 없음(%s)" % q
            time.sleep(a.delay)
        return n, None, why

    ok = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(work, n): n for n in todo}
        for i, fu in enumerate(as_completed(futs), 1):
            n, got, why = fu.result()
            if got:
                got["n"] = n
                d["items"][n] = got
                ok += 1
                print("[%d] %s: %s원 %s (%s원/100g, %s) %s" % (
                    i, n, got["price"], got["pack"], got["unit_price"],
                    got.get("platform"), got["prod"][:40]), flush=True)
            else:
                d["fail"][n] = why
                print("[%d] %s: 실패 - %s" % (i, n, why), flush=True)
            if i % 10 == 0:
                save(d)
            if time.time() - t0 > a.budget:
                print("예산 소진 — %d개 처리" % i, flush=True)
                for f in futs:
                    f.cancel()
                break
    save(d)
    print("성공 %d · 누적 %d · 실패 %d" % (ok, len(d["items"]), len(d["fail"])))


if __name__ == "__main__":
    main()
