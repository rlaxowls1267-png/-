# -*- coding: utf-8 -*-
"""검색이 빈 화면을 내지 않는지 자동 검사한다 (커밋 전 게이트).

    python3 test_search.py
"""
import json
import sys

from app import app

REAL = ["소고기 미역국", "미역국", "김치찌개", "제육볶음", "알리오올리오", "고추장찌개",
        "쯔란양꼬치", "팟타이", "까르보나라", "타코", "비리야니", "마늘", "양파", "두부",
        "돼지고기", "쌀", "계란", "양고기", "피시소스", "쯔란", "김치", "감자탕", "짜장면"]
WEIRD = ["화성인 라면", "우주 김밥", "달에서 온 찌개", "시간여행자 파스타", "무한 떡볶이",
         "asdfqwer", "ㅁㄴㅇㄹ", "김치찌게", "오징어볶임", "된장찌게", "쏘고기 미역국",
         "마라탕면", "치킨", "피자", "순두부 찌개", "제육", "된장", "국밥", "돈까스", "카레"]

INGREDIENTS = ["마늘", "양파", "두부", "돼지고기", "쌀", "계란", "양고기", "피시소스", "쯔란", "김치"]


def main():
    c = app.test_client()
    bad = []
    for q in REAL + WEIRD:
        r = c.get("/api/search?q=" + q).get_json()
        n = len(r.get("results") or [])
        print(f"{q:14s} mode={r.get('mode'):9s} 결과 {n}건 "
              f"{(r.get('results') or [{}])[0].get('name', '')}")
        if n == 0 and not (r.get("suggestions") or []):
            bad.append((q, "결과·제안 모두 없음"))
        elif n == 0:
            print(f"   → 제안만: {[x['name'] for x in r['suggestions'][:3]]} (빈 화면 아님)")

    menu = {d["k"]: d for d in json.load(open("data/menu.json", encoding="utf-8"))}
    for q in INGREDIENTS:
        r = c.get("/api/search?q=" + q).get_json()
        rows = r.get("results") or []
        main_hits = [x for x in rows if x.get("match") == "주재료"]
        print(f"[재료] {q}: 주재료 {len(main_hits)}건 · 전체 {len(rows)}건")
        if len(main_hits) < 1 and r.get("mode") not in ("sub", "generated"):
            bad.append((q, "주재료 결과 없음"))

    if bad:
        print("\n실패:", bad)
        return 1
    print("\n검색 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
