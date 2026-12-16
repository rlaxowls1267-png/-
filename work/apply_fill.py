# -*- coding: utf-8 -*-
"""채운 단가를 데이터에 반영한다.

1) prices.json — 가격이 없던 재료 830개의 단가를 넣고, 사진이 없던 11종에 사진을 붙인다
2) menu_0..10.json — items 의 price·pack·pack_g·img·url·cost 를 새 단가로 다시 계산
   (오늘 가격(live_prices)에 있는 재료는 상세 화면과 똑같이 그 값으로 맞춘다)
3) menu_index.json — 1인분 값을 상세 합계(=sum(cost)/인분, 10원 단위)와 똑같이 다시 쓴다
4) 물·얼음·김치국물 같은 무료 재료에는 사진만 붙인다(금액은 그대로 비움)
사용: python3 work/apply_fill.py [--dry]
"""
import argparse
import collections
import json
import os
import re
import sys
import urllib.parse

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
sys.path.insert(0, os.path.join(HERE, "work"))

import recipe_sources as rs      # noqa: E402
from qty import Q                # noqa: E402

BOOK = os.path.join(HERE, "data", "prices.json")
FILL = os.path.join(HERE, "data", "ing_price_fill.json")
IMGM = os.path.join(HERE, "work", "img_map.json")
LIVE = os.path.join(HERE, "data", "live_prices.json")
INDEX = os.path.join(HERE, "data", "menu_index.json")
LPTAG = "AF0945470"
PARTS = 11
FREE_LOCAL = {"물": "/static/ing_imgs/water.jpg", "찬물": "/static/ing_imgs/water.jpg",
              "뜨거운물": "/static/ing_imgs/water.jpg", "끓는물": "/static/ing_imgs/water.jpg",
              "따뜻한물": "/static/ing_imgs/water.jpg", "미지근한물": "/static/ing_imgs/water.jpg",
              "정수물": "/static/ing_imgs/water.jpg", "정수한물": "/static/ing_imgs/water.jpg",
              "생수": "/static/ing_imgs/water.jpg", "얼음": "/static/ing_imgs/ice.jpg"}
FREE_KIMCHI = {"김치국물", "김칫국물"}
# 사진을 빌릴 곳 (그 재료 사진이 따로 없을 때 같은 결의 재료 사진)
BORROW = {
    "흰콩": "서리태", "콩": "서리태", "대두": "서리태", "메주콩": "서리태", "완두콩": "서리태",
    "완두콩캔": "서리태", "녹두": "서리태", "콩단백": "서리태", "콩고기": "서리태", "템페": "서리태",
    "롱빈": "서리태",
    "멍게": "굴", "미더덕": "바지락살", "개조개": "모시조개", "피조개": "모시조개", "맛조개": "모시조개",
    "바지락": "바지락살",
    "피시소스": "액젓", "XO소스": "굴소스",
    "타코시즈닝": "고춧가루", "카옌페퍼": "고춧가루", "칠리가루": "고춧가루", "칠리플레이크": "고춧가루",
    "갓": "청갓", "라면": "우동면", "당면": "납작당면", "오돌뼈": "등갈비",
}


# 개·장·쪽 같은 '낱개' 단위가 터무니없이 무겁게 잡힌 재료 — 낱개 무게를 바로잡는다(잎·김·향신)
UNIT_G = {"김밥용김": 3.7, "조미김": 2.5, "돌김": 3.0, "김가루": 0.5, "후리카게": 0.5,
          "로즈마리잎": 0.3, "로즈마리": 0.5, "바질": 0.5, "바질잎": 0.5, "민트": 0.3,
          "타임": 0.3, "딜": 0.5, "고수": 1.0, "고수잎": 1.0, "건바질": 0.2, "오레가노": 0.2,
          "오레가노가루": 0.2, "로즈마리가루": 0.2, "파슬리가루": 0.2, "차이브": 0.5,
          "라임잎": 0.5, "월계수잎": 0.2, "산초": 0.1, "정향": 0.05, "카시아": 0.1,
          "스타아니스": 0.5, "페페론치노": 0.5, "베트남고추": 1.0, "태국고추": 1.0,
          "감초": 1.0, "진피": 1.0, "울금": 1.0, "구기자": 0.3, "알감자": 50.0,
          "완두콩": 0.5, "녹두": 0.05}
COUNT_UNIT = ("개", "장", "쪽", "마리", "대", "알", "미", "모", "줄", "단", "봉", "팩")
USE_RE = re.compile(r"(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*(개|장|쪽|마리|대|알|미|모|줄|단|봉|팩)")


def fix_gu(it):
    """낱개 단위가 터무니없는 재료의 사용량(g)을 계량표(recipe_sources.grams_of)대로 바로잡는다."""
    if it.get("n") not in UNIT_G:
        return False
    m = USE_RE.search(it.get("use") or "")
    if not m:
        return False
    v = m.group(1)
    v = (float(v.split("/")[0]) / float(v.split("/")[1])) if "/" in v else float(v)
    want = round(rs.grams_of(it["n"], v, m.group(2), Q), 1)
    if not it.get("gu") or abs(it["gu"] - want) > max(0.5, want * 0.2):
        it["gu"] = want
        return True
    return False


def search_url(name):
    return "https://www.coupang.com/np/search?q=" + urllib.parse.quote(name) + "&lptag=" + LPTAG


def cost_of(price, pg, gu):
    if not price or not pg or gu is None:
        return None
    return max(10, int(round(price * gu / float(pg) / 10.0) * 10))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    book = json.load(open(BOOK, encoding="utf-8"))
    fill = json.load(open(FILL, encoding="utf-8"))
    try:
        imgm = json.load(open(IMGM, encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        imgm = {}
    live = (json.load(open(LIVE, encoding="utf-8")).get("items") or {})
    index = json.load(open(INDEX, encoding="utf-8"))

    def img_for(n):
        if n in imgm:
            return imgm[n]
        if (book.get(n) or {}).get("img"):
            return book[n]["img"]
        src = (fill.get(n) or {}).get("img_of") or BORROW.get(n) or ""
        if src and (book.get(src) or {}).get("img"):
            return book[src]["img"]
        return ""

    # 1) prices.json
    FILL_SRC = ("시세 어림값", "같은 재료 단가", "분류 중앙 단가")
    added, imgs = 0, 0
    for n, f in fill.items():
        if n in book and book[n].get("src") not in FILL_SRC:
            continue
        img = img_for(n)
        rec = {"n": n, "pack": f["pack"], "pack_g": int(f["pack_g"]), "price": int(f["price"]),
               "prod": "" if f.get("est") else "", "url": search_url(n),
               "src": f.get("src") or "시세 어림값", "checked": "2026-12-16 기준 시세",
               "unit_price": int(round(f["price"] * 100.0 / f["pack_g"])), "img": img}
        if f.get("est"):
            rec["est"] = 1
        if f.get("from"):
            rec["from"] = f["from"]
        if n in book:
            book[n].update(rec)
            if not rec.get("est"):
                book[n].pop("est", None)
        else:
            book[n] = rec
        added += 1
    for n, v in book.items():
        if not v.get("img"):
            u = img_for(n)
            if u:
                v["img"] = u
                imgs += 1
    print("prices.json: 새 재료 %d개 · 사진 채움 %d개 (총 %d개)" % (added, imgs, len(book)))

    # 2) menu 조각
    stat = collections.Counter()
    for c in range(PARTS):
        p = os.path.join(HERE, "data", "menu_%d.json" % c)
        rows = json.load(open(p, encoding="utf-8"))
        for d in rows:
            for it in d.get("items") or []:
                n = (it.get("n") or "").strip()
                if not n:
                    continue
                if n in FREE_LOCAL or n in FREE_KIMCHI:
                    u = FREE_LOCAL.get(n) or img_for("김치")
                    if u and it.get("img") != u:
                        it["img"] = u
                        stat["free_img"] += 1
                    continue
                v = live.get(n) if (live.get(n) or {}).get("price") and (live.get(n) or {}).get("pack_g") else None
                f = fill.get(n)
                if v:
                    it.update({"price": v["price"], "pack": v.get("pack"), "pack_g": v["pack_g"],
                               "prod": v.get("prod") or "", "url": v.get("url") or search_url(n),
                               "img": v.get("img") or it.get("img") or img_for(n),
                               "checked": v.get("checked"), "src": "live"})
                    it.pop("est", None)
                    it.pop("cands", None)
                    stat["live"] += 1
                elif f:
                    it.update({"price": int(f["price"]), "pack": f["pack"], "pack_g": int(f["pack_g"]),
                               "prod": "", "url": search_url(n), "img": img_for(n),
                               "unit_price": int(round(f["price"] * 100.0 / f["pack_g"])),
                               "src": f.get("src") or "시세 어림값"})
                    it.pop("cands", None)
                    if f.get("est"):
                        it["est"] = 1
                    else:
                        it.pop("est", None)
                    stat["fill"] += 1
                else:
                    if not it.get("img"):
                        u = img_for(n)
                        if u:
                            it["img"] = u
                            stat["img_only"] += 1
                fix_gu(it)
                if it.get("price") and it.get("pack_g") and it.get("gu") is not None:
                    cc = cost_of(it["price"], it["pack_g"], it.get("gu"))
                    if cc is not None and cc != it.get("cost"):
                        it["cost"] = cc
                        stat["cost"] += 1
        if not a.dry:
            json.dump(rows, open(p, "w", encoding="utf-8"), ensure_ascii=False,
                      separators=(",", ":"))
    print("menu 조각: %s" % dict(stat))

    # 3) index 1인분 값 동기화
    per_by_k = {}
    for c in range(PARTS):
        rows = json.load(open(os.path.join(HERE, "data", "menu_%d.json" % c), encoding="utf-8"))
        for d in rows:
            tot = sum(int(i.get("cost") or 0) for i in d.get("items") or [])
            serv = d.get("servings") or 2
            per_by_k[d["k"]] = int(round(tot / float(serv) / 10.0) * 10) if tot else 0
    changed = 0
    for r in index:
        want = per_by_k.get(r["k"], 0)
        if r.get("per") != want:
            changed += 1
            r["per"] = want
    if not a.dry:
        json.dump(index, open(INDEX, "w", encoding="utf-8"), ensure_ascii=False,
                  separators=(",", ":"))
    print("menu_index: 1인분 값 %d행 갱신 (총 %d행)" % (changed, len(index)))

    if not a.dry:
        json.dump(book, open(BOOK, "w", encoding="utf-8"), ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
