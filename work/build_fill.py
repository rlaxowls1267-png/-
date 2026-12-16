# -*- coding: utf-8 -*-
"""가격표에 없는 재료 830개의 값을 정해 data/ing_price_fill.json 으로 만든다.

순서
 1) work/est_table.py 의 시세 어림값 (est=1, '어림값' 배지)
 2) work/alias.json 의 같은 재료(단가표 값 그대로) — 사진도 그 재료 사진
 3) 둘 다 없으면 같은 분류의 100g당 단가 중앙값으로 어림(est=1)
사용: python3 work/build_fill.py
"""
import collections
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
sys.path.insert(0, os.path.join(HERE, "work"))

from est_table import EST, IMG_ALIAS     # noqa: E402

BOOK = os.path.join(HERE, "data", "prices.json")
ALIAS = os.path.join(HERE, "work", "alias.json")
OUT = os.path.join(HERE, "data", "ing_price_fill.json")
CAT = os.path.join(HERE, "data", "ing_cat.json")
LPTAG = "AF0945470"
FREE = {"물", "얼음", "찬물", "뜨거운물", "끓는물", "따뜻한물", "미지근한물", "정수물", "생수",
        "정수한물", "김치국물", "김칫국물"}
# 분류별 기본 팩 (어림값을 만들 때)
DEF_PACK = {"채소": 300, "과일·견과": 200, "육류": 300, "해산물": 300, "곡물·면": 500,
            "양념·향신": 100, "양념·소스": 300, "장·소스": 500, "기름·오일": 500,
            "유제품·계란": 300, "빵·가공": 300, "음료·주류": 500, "기타": 300}


def search_url(name):
    import urllib.parse
    return "https://www.coupang.com/np/search?q=" + urllib.parse.quote(name) + "&lptag=" + LPTAG


def main():
    book = json.load(open(BOOK, encoding="utf-8"))
    alias = json.load(open(ALIAS, encoding="utf-8"))
    cat = json.load(open(CAT, encoding="utf-8"))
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
    # 분류별 100g당 단가 중앙값
    by = collections.defaultdict(list)
    for k, v in book.items():
        if v.get("unit_price"):
            by[cat.get(k) or "기타"].append(v["unit_price"])
    med = {k: int(statistics.median(v)) for k, v in by.items()}
    med_all = int(statistics.median([x for v in by.values() for x in v]))

    out, stats = {}, collections.Counter()
    FILL_SRC = ("시세 어림값", "같은 재료 단가", "분류 중앙 단가")
    for n in ing:
        if n in FREE:
            continue
        if n in book and (book[n].get("src") not in FILL_SRC):
            continue
        c = cat.get(n) or "기타"
        if n in EST:
            pack, pg, price, img_of = EST[n]
            rec = {"price": int(price), "pack": pack, "pack_g": int(pg), "est": 1,
                   "src": "시세 어림값", "url": search_url(n),
                   "img_of": img_of if img_of and img_of in book else (img_of or "")}
            stats["est_table"] += 1
        elif n in alias:
            b = book[alias[n]]
            rec = {"price": int(b["price"]), "pack": b.get("pack") or ("%dg" % b["pack_g"]),
                   "pack_g": int(b["pack_g"]), "est": 0, "src": "같은 재료 단가",
                   "from": alias[n], "url": search_url(n), "img_of": alias[n]}
            stats["alias"] += 1
        else:
            unit = med.get(c) or med_all
            pg = DEF_PACK.get(c, 300)
            price = max(500, int(round(unit * pg / 100.0 / 10.0) * 10))
            rec = {"price": price, "pack": "%dg" % pg, "pack_g": pg, "est": 1,
                   "src": "분류 중앙 단가", "url": search_url(n), "img_of": ""}
            stats["median"] += 1
        out[n] = rec
    # 사진: 빌릴 재료가 단가표에 있는지 확인
    for n, r in out.items():
        src = r.get("img_of") or ""
        if src and src not in book:
            src = IMG_ALIAS.get(src, "")
        r["img_of"] = src
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("채운 재료 %d개 (시세표 %d · 같은 재료 %d · 분류 중앙 %d)" % (
        len(out), stats["est_table"], stats["alias"], stats["median"]))
    rows = sum(ing[n] for n in out)
    print("영향받는 재료 행 %d개" % rows)
    no_img = [n for n, r in out.items() if not r.get("img_of")]
    print("사진 빌릴 곳 없는 재료 %d개: %s" % (len(no_img), ", ".join(no_img[:20])))


if __name__ == "__main__":
    main()
