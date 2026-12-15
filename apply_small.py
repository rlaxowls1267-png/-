# -*- coding: utf-8 -*-
"""소분 상품으로 고른 값을 data/live_prices.json · data/prices.json · data/menu.json 에 반영한다.

태진님 지시(2026-12-16): "대용량 말고 소분 상품 기준. 처음 장 볼 때 합계가 배달값보다 싸야 한다."
고르는 규칙은 small_pack.py, 후보 수집은 collect_prices.py(식비세이버) 가 맡고,
이 스크립트는 그 결과(JSON)를 세 데이터 파일에 같은 값으로 새겨 넣는다.

    python3 apply_small.py /workspace/tmp/final_picks.json          # 미리보기
    python3 apply_small.py /workspace/tmp/final_picks.json --write  # 실제 반영
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
import recipe_sources as rs                                 # noqa: E402
from qty import Q                                           # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
LIVE = os.path.join(HERE, "data", "live_prices.json")
BOOK = os.path.join(HERE, "data", "prices.json")
LPTAG = "AF0945470"


def name_search(name):
    import urllib.parse
    return ("https://www.coupang.com/np/search?q=" + urllib.parse.quote(name)
            + "&sorter=salePriceAsc&lptag=" + LPTAG)


def cost_of(name, use, price, pg):
    """validate.py 와 같은 식으로 금액을 다시 계산한다."""
    import validate as vd
    p = vd.parse_use(use)
    if not p:
        return None
    g = rs.grams_of(name, p[0], p[1], Q)
    want = int(round(price * g / pg / 10.0) * 10)
    return max(10, min(want, price))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("picks")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    picks = json.load(open(a.picks, encoding="utf-8"))

    live = json.load(open(LIVE, encoding="utf-8"))
    book = json.load(open(BOOK, encoding="utf-8"))
    menu = json.load(open(MENU, encoding="utf-8"))

    # 1) live_prices.json — 재료별 소분 상품
    items = {}
    for n, v in picks.items():
        items[n] = {
            "n": n, "pack": v["pack"], "pack_g": int(v["pack_g"]), "price": int(v["price"]),
            "prod": v["prod"], "url": v["url"], "img": v.get("img") or "",
            "unit_price": v.get("unit_price"), "leftover_uses": v.get("leftover_uses"),
            "checked": v.get("checked") or "", "src": "sikbisaver",
            "via": v.get("via") or "", "at": live.get("at") or "",
            "cands": v.get("cands") or [],
        }
    new_live = {"at": live.get("at"), "src": "sikbisaver", "items": items}

    # 2) prices.json(참고 단가표) — 같은 값으로
    new_book = {}
    for n, v in items.items():
        new_book[n] = {k: v[k] for k in ("n", "pack", "pack_g", "price", "prod", "url", "src",
                                         "checked", "unit_price", "leftover_uses", "via", "img")
                       if k in v}

    # 3) menu.json items — pack · price · prod · url · cost 만 소분 기준으로
    changed = 0
    blanked = 0
    for d in menu:
        for it in d.get("items") or []:
            n = it["n"]
            v = items.get(n)
            if v:
                it["pack"], it["pack_g"], it["price"] = v["pack"], v["pack_g"], v["price"]
                it["prod"], it["url"] = v["prod"], v["url"]
                it["cost"] = cost_of(n, it.get("use"), v["price"], v["pack_g"])
                changed += 1
            else:
                if it.get("price"):
                    blanked += 1
                it["price"] = None
                it["pack"] = None
                it["pack_g"] = None
                it["prod"] = None
                it["cost"] = None
                if not str(it.get("url") or "").startswith("http") or LPTAG not in it["url"]:
                    it["url"] = name_search(n)
                elif "coupang.com/np/search" not in it["url"]:
                    it["url"] = name_search(n)
    print(f"menu items 갱신 {changed}줄 · 가격 비움 {blanked}줄 · 재료 {len(items)}개")
    if not a.write:
        print("(미리보기 — 파일은 그대로)")
        return
    # 파일 모양은 원래대로 — menu.json 은 한 줄, 가격표는 항목마다 한 줄
    json.dump(new_live, open(LIVE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    json.dump(new_book, open(BOOK, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    json.dump(menu, open(MENU, "w", encoding="utf-8"), ensure_ascii=False)
    print("저장 완료")


if __name__ == "__main__":
    main()
