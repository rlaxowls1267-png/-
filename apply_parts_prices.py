# -*- coding: utf-8 -*-
"""오늘 단가(prices.json)를 라이브 앱이 실제로 쓰는 분할 데이터에 다시 붙인다.

라이브 앱은 `data/menu_index.json`(목록·검색·순위) + `data/menu_0..10.json`(요리 상세)을 읽는다.
`menu.json`(옛 970개)만 다시 계산하면 10,560개 요리의 목록 금액·재료 사진이 옛 단가로 남는다.

    python3 apply_parts_prices.py            # 반영 + 검사
    python3 apply_parts_prices.py --dry      # 무엇이 얼마나 바뀌는지 보기

규칙
 · 요리 내용(재료·조리순서·인분)은 건드리지 않는다. 단가·사진·금액만 새 값으로 맞춘다.
 · 단가표(prices.json)에 값이 없는 재료는 지금 값을 그대로 둔다(비우지 않는다).
 · 재료 사진은 쿠팡 CDN 사진만 붙인다. 다른 쇼핑몰 사진이 붙어 있으면 지운다.
 · 1인분 값(index.per)은 재료비 합계 ÷ 인분 으로 다시 계산한다.
"""
import argparse
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
sys.path.insert(0, HERE)
sys.path.insert(0, DATA)
import recipe_sources as rs          # noqa: E402
import validate_split as vsplit      # noqa: E402
from qty import Q                    # noqa: E402

LPTAG = "AF0945470"
OFFICIAL_LINK = "https://link.coupang.com/a/jz0sMaaSBg"   # 모든 쿠팡 상품 클릭 링크(공식 추적 링크)
BOOK = os.path.join(DATA, "prices.json")
INDEX = os.path.join(DATA, "menu_index.json")
PARTS = int(os.environ.get("MENU_PARTS", "11"))

# v89.5: 물값 0원 원칙 — 순수 물·얼음은 단가표·오늘 가격을 붙이지 않고 항상 0원 (app.py WATER_FREE 와 같은 목록)
WATER_FREE = {"물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "끓는물", "뜨거운물",
              "따뜻한물", "미지근한물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물"}


def is_water_free(name):
    n = "".join(str(name or "").split())
    return bool(n) and n in WATER_FREE


def search_url(name):
    return OFFICIAL_LINK


def coupang_img(url):
    return "coupangcdn.com" in str(url or "")


def ok_ing_img(url):
    """재료 사진으로 써도 되는 주소 — 쿠팡 CDN 사진 또는 앱이 직접 서빙하는 대체 사진."""
    u = str(url or "")
    return "coupangcdn.com" in u or u.startswith("/static/ing_imgs/")


def cost_of(name, use, price, pg):
    """validate_split.py 와 같은 식으로 금액을 계산한다."""
    pu = vsplit.parse_use(use)
    if not pu:
        return None
    g = rs.grams_of(name, pu[0], pu[1], Q)
    if not g:
        return None
    want = int(round(price * g / pg / 10.0) * 10)
    return max(10, want)


def per_serving(d):
    total = sum(int(i.get("cost") or 0) for i in (d.get("items") or []))
    serv = d.get("servings") or 2
    if not total or not serv:
        return 0
    return int(round(total / float(serv) / 10.0) * 10)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    book = json.load(open(BOOK, encoding="utf-8"))
    # 앱은 상세 화면에서 '오늘 가격'(live_prices)을 단가표보다 먼저 쓴다 — 목록 금액이
    # 상세와 어긋나지 않도록 여기서도 같은 순서로 고른다(2026-12-16).
    try:
        live = json.load(open(os.path.join(DATA, "live_prices.json"), encoding="utf-8")).get("items") or {}
    except Exception:                                # noqa: BLE001
        live = {}
    index = json.load(open(INDEX, encoding="utf-8"))
    chunks = [json.load(open(os.path.join(DATA, "menu_%d.json" % c), encoding="utf-8"))
              for c in range(PARTS)]

    stat = {"items": 0, "priced": 0, "cost": 0, "photo": 0, "photo_clear": 0, "url": 0, "gu": 0}
    for rows in chunks:
        for d in rows:
            for it in d.get("items") or []:
                stat["items"] += 1
                n = it.get("n")
                if is_water_free(n):                     # v89.5: 물은 가격을 보지 않고 0원 고정
                    if it.get("cost") != 0:
                        it["cost"] = 0
                        stat["cost"] += 1
                    continue
                v = live.get(n) or {}
                if not (v.get("price") and v.get("pack_g")):
                    v = book.get(n) or {}
                price, pg = v.get("price"), v.get("pack_g")
                if not price or not pg:
                    continue                     # 단가표에 없으면 지금 값 유지
                price, pg = int(price), int(pg)
                prod = v.get("prod") or it.get("prod") or n
                url = str(v.get("url") or "")
                if url != OFFICIAL_LINK:
                    url = search_url(prod)
                    stat["url"] += 1
                if it.get("price") != price or it.get("pack") != v.get("pack") or it.get("pack_g") != pg:
                    stat["priced"] += 1
                it["price"], it["pack"], it["pack_g"] = price, v.get("pack"), pg
                it["prod"], it["url"] = prod, url
                it["src"] = "live" if n in live else "참고"
                if v.get("est"):
                    it["est"] = 1
                else:
                    it.pop("est", None)
                img = v.get("img") or ""
                if ok_ing_img(img):
                    if it.get("img") != img:
                        stat["photo"] += 1
                    it["img"] = img
                elif it.get("img") and not ok_ing_img(it["img"]):
                    it.pop("img", None)
                    stat["photo_clear"] += 1
                # gu(쓰는 양의 그램)를 계량표에서 다시 세고, 화면과 같은 식(gu 기준)으로 금액을 낸다
                pu = vsplit.parse_use(it.get("use"))
                if pu:
                    g = rs.grams_of(n, pu[0], pu[1], Q)
                    if g and it.get("gu") != round(g, 1):
                        it["gu"] = round(g, 1)
                        stat["gu"] += 1
                gu = it.get("gu") or 0
                cost = max(10, int(round(price * float(gu) / pg / 10.0) * 10)) if (pu and gu) else cost_of(n, it.get("use"), price, pg)
                if cost is not None and it.get("cost") != cost:
                    it["cost"] = cost
                    stat["cost"] += 1

    per = {}
    for rows in chunks:
        for d in rows:
            per[d.get("k")] = per_serving(d)
    changed_per = 0
    for r in index:
        p = per.get(r.get("k"), 0)
        if p != (r.get("per") or 0):
            r["per"] = p
            changed_per += 1

    print("항목 %d · 단가 바뀜 %d · 금액 바뀜 %d · 쓰는 양(gu) 바뀜 %d · 사진 붙임 %d · 사진 지움 %d · 링크 보정 %d · 1인분 값 바뀜 %d"
          % (stat["items"], stat["priced"], stat["cost"], stat["gu"], stat["photo"], stat["photo_clear"],
             stat["url"], changed_per))
    if a.dry:
        print("(미리보기 — 저장하지 않음)")
        return 0

    for c, rows in enumerate(chunks):
        p = os.path.join(DATA, "menu_%d.json" % c)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, p)
    tmp = INDEX + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, INDEX)
    print("저장 완료 · 조각", PARTS, "개 · index", len(index), "행")
    return 0


if __name__ == "__main__":
    sys.exit(main())
