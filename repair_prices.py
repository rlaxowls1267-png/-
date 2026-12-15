# -*- coding: utf-8 -*-
"""가격표(live_prices.json · prices.json) 전수 점검 — 엉뚱한 상품·대용량 박스 정리.

태진님 지적(2026-12-15): 닭갈비 장보기에
  · 고구마 → '말랑고구마 20g×100개' 116,130원
  · 청양고추 → 닭가슴살 제품, 감자 → 감자옹심이, 채소 → 쌈채소 12,000원
같은 상품이 붙어 '처음 장 볼 때 실제 결제'가 15만~21만 원으로 나왔다.

이 스크립트가 하는 일
 1) 모든 재료를 새 규칙(생재료·소분·단가 상한)으로 다시 고른다.
 2) 새로 못 골랐으면, 예전에 저장된 값이 규칙에 맞는지 검사해 어긋나면 지운다(가격 없음 → 링크만).
 3) prices.json(참고 단가표)까지 같은 기준으로 정리하고 결과를 보고한다.

사용:
    python3 repair_prices.py --workers 3            # 점검 + 정리
    python3 repair_prices.py --report               # 현재 상태만 보고
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import price_source as ps                                # noqa: E402
import collect_prices as cp                              # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
LIVE = os.path.join(HERE, "data", "live_prices.json")
BOOK = os.path.join(HERE, "data", "prices.json")


HARD_BAD = ("말랑", "옹심이", "동그랑땡", "홈런볼", "크래커", "편육", "맛기름", "꽃게액", "비빔면",
            "낙새볶음", "납작당면", "오트", "씨앗", "팝콘", "츄", "사탕", "젤리", "스낵", "츄러스",
            "핫도그", "돈까스", "돈가스", "탕수육", "너겟", "미트볼", "만두", "라면", "국수", "칼국수",
            "큐브", "이유식", "스테비아", "2단계", "3단계", "유아", "아기")


def bad_title(name, title):
    """그 재료 자리에 완성식품·간식이 들어왔는지 (이름에 든 낱말은 빼고 본다)."""
    t = str(title or "")
    return any(w in t for w in HARD_BAD if w not in name)


def entry_sane(name, v):
    """저장된 값이 지금 기준에 맞는가."""
    price, pg, spec, prod = v.get("price"), v.get("pack_g"), v.get("pack"), v.get("prod")
    if not price or not pg:
        return False, "가격없음"
    if price > cp.PACK_PRICE_CAP:
        return False, f"한 팩 {price:,}원"
    if pg > cp.PACK_GRAMS_CAP:
        return False, f"{pg:,}g 대용량"
    if cp._multipack(spec):
        return False, f"묶음 {spec}"
    if bad_title(name, prod):
        return False, "가공·완성식품"
    if pg > cp.CAT_GRAMS_CAP.get(cp.CAT.get(name) or "", 5000):
        return False, f"{pg:,}g 대용량"
    if price > cp.CAT_PRICE_CAP.get(cp.CAT.get(name) or "", 30000):
        return False, f"한 팩 {price:,}원"
    return True, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--delay", type=float, default=0.7)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--only-bad", action="store_true", help="가격이 있는데 기준 위반인 것만")
    a = ap.parse_args()

    cp.load_cat()
    cp.load_deny()
    cp.REF_BOOK.update(json.load(open(BOOK, encoding="utf-8")))
    menu = json.load(open(MENU, encoding="utf-8"))
    names = sorted({i["n"] for d in menu for i in (d.get("items") or [])})
    live = json.load(open(LIVE, encoding="utf-8"))
    items = live.setdefault("items", {})

    dropped = []
    if a.report:
        for n in names:
            ok, why = entry_sane(n, items.get(n) or {})
            if items.get(n) and not ok:
                dropped.append((n, items[n].get("prod", "")[:40], why))
        print(f"기준 위반 {len(dropped)}건")
        for n, p, why in dropped[:40]:
            print(f"  {n}: {why} · {p}")
        return

    if a.only_bad:
        todo = [n for n in names if (items.get(n) or {}).get("price") and not entry_sane(n, items[n])[0]]
    else:
        todo = [n for n in names if not entry_sane(n, items.get(n) or {})[0]]
    if a.limit:
        todo = todo[:a.limit]
    print(f"다시 고를 재료 {len(todo)}개", flush=True)
    fixed, gone = 0, []
    for i, n in enumerate(todo, 1):
        got = None
        try:
            cards = ps.parse_cards(ps.fetch(n))
            got = cp.pick_cands(n, cards, cp.target_grams(n), want=3)
            if not got:
                got = cp.pick_cands(n, cards, cp.target_grams(n), want=1, relax=True)
        except Exception as e:                            # noqa: BLE001
            print(f"[{i}/{len(todo)}] {n}: 검색 실패 {e!r}", flush=True)
        time.sleep(a.delay)
        if got:
            got["n"] = n
            items[n] = got
            fixed += 1
            print(f"[{i}/{len(todo)}] {n}: {got['price']:,}원 {got['pack']} {got['prod'][:40]}",
                  flush=True)
        else:
            old = items.pop(n, None)
            if old:
                gone.append((n, old.get("prod", ""), old.get("price")))
            print(f"[{i}/{len(todo)}] {n}: 살 만한 상품 없음 → 가격 비움(링크만)", flush=True)
        if i % 10 == 0:
            live["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            ps.save(live, LIVE)
    live["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    ps.save(live, LIVE)

    # prices.json(참고 단가표)도 같은 기준으로 정리
    book = json.load(open(BOOK, encoding="utf-8"))
    book_drop = []
    for n in list(book):
        v = book[n] or {}
        if not v.get("price"):
            continue
        if not entry_sane(n, v)[0]:
            book_drop.append((n, v.get("prod", ""), v.get("price")))
            book.pop(n)
    json.dump(book, open(BOOK, "w", encoding="utf-8"), ensure_ascii=False, indent=0)

    print(f"\n새로 고름 {fixed} · 가격 비움 {len(gone)} · 참고표 정리 {len(book_drop)}")
    for n, p, pr in gone[:20]:
        print(f"  비움: {n} ← {pr:,}원 {p[:40]}")
    for n, p, pr in book_drop[:20]:
        print(f"  참고표 제거: {n} ← {pr:,}원 {p[:40]}")


if __name__ == "__main__":
    main()
