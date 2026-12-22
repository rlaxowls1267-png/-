# -*- coding: utf-8 -*-
"""검색이 빈 화면을 내지 않는지 + 홈 숫자·실시간 순위가 실제 데이터와 맞는지 검사한다
(커밋 전 게이트).

    python3 test_search.py
"""
import json
import sys

import app as appmod
from app import app, show_stats

REAL = ["소고기 미역국", "미역국", "김치찌개", "제육볶음", "알리오올리오", "고추장찌개",
        "쯔란양꼬치", "팟타이", "까르보나라", "타코", "비리야니", "마늘", "양파", "두부",
        "돼지고기", "쌀", "계란", "양고기", "피시소스", "쯔란", "김치", "감자탕", "짜장면"]
WEIRD = ["화성인 라면", "우주 김밥", "달에서 온 찌개", "시간여행자 파스타", "무한 떡볶이",
         "asdfqwer", "ㅁㄴㅇㄹ", "김치찌게", "오징어볶임", "된장찌게", "쏘고기 미역국",
         "마라탕면", "치킨", "피자", "순두부 찌개", "제육", "된장", "국밥", "돈까스", "카레"]

INGREDIENTS = ["마늘", "양파", "두부", "돼지고기", "쌀", "계란", "양고기", "피시소스", "쯔란", "김치"]

SEED = ["김치찌개", "제육볶음", "된장찌개", "미역국", "닭갈비",
        "계란말이", "알리오올리오", "떡볶이", "순두부찌개", "볶음밥"]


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

    # ── 실시간 순위 · 홈 숫자 ────────────────────────────────
    st = show_stats()
    print(f"\n[유튜브] 영상 {st['videos']}건 · 요리 {st['dishes']}/{st['menu']}개 연결 · 누적 {st['views']:,}회")
    if st["videos"] < 700:
        bad.append(("shows", f"영상 {st['videos']}건 (확장본 705건이 아님)"))
    # v76: 노출 요리 1,753종 기준 — 영상 연결 요리 329종(18.8%). 절대 하한 500 대신 노출 요리의 15% 이상.
    if st["dishes"] < min(500, int(st["menu"] * 0.15)):
        bad.append(("shows", f"영상 붙은 요리 {st['dishes']}개 (너무 적음)"))

    # 집계를 비우고 기본 인기 10개가 그대로 나오는지
    appmod._TREND["at"] = 0.0
    tr = c.get("/api/trending").get_json()
    rows = tr.get("trending") or []
    print("[순위] " + " · ".join(f"{x['rank']}.{x['name']}" for x in rows))
    if len(rows) != 10:
        bad.append(("trending", f"{len(rows)}개 (10개가 아님)"))
    if [x["rank"] for x in rows] != list(range(1, len(rows) + 1)):
        bad.append(("trending", "순위 번호가 1부터 이어지지 않음"))
    if [x["name"] for x in rows] != SEED:
        bad.append(("trending", f"기본 인기 순서가 다름 {[x['name'] for x in rows]}"))
    live_keys = {d["k"] for d in appmod.dataset()[0]}
    for x in rows:
        if not x.get("k") or x["k"] not in live_keys:
            bad.append(("trending", f"{x.get('name')} 키가 요리 목록에 없음"))
    if (tr.get("stats") or {}).get("videos") != st["videos"]:
        bad.append(("trending", "/api/trending 의 stats 가 show_stats 와 다름"))

    # 상세 화면의 '조회수 100만 넘는 영상' — 다른 요리 영상이 섞이지 않는지
    for nm in ("김치찌개", "제육볶음", "피자"):
        sh = c.get("/api/shows?dish=" + nm).get_json().get("shows") or []
        off = [x for x in sh if nm not in (x.get("dish") or "") and nm not in (x.get("name") or "")]
        print(f"[영상] {nm}: {len(sh)}건" + (f" (이름 다른 영상 {len(off)}건)" if off else ""))
        if sh and off and len(off) == len(sh):
            bad.append(("shows", f"{nm} 상세에 다른 요리 영상만 나옴"))

    # 실제 검색이 그 자리에서 순위에 반영되는지 (기본 인기에 없는 요리)
    names = {d["name"] for d in appmod.dataset()[0]}
    target = next((n for n in ["가지볶음", "잔치국수", "순대볶음", "오이무침"] if n in names), None)
    if target:
        c.get("/api/search?q=" + target)
        rows2 = c.get("/api/trending").get_json().get("trending") or []
        print(f"[실시간] '{target}' 검색 후 1위: {rows2[0]['name']} (반영 {rows2[0].get('hits')}회)")
        if rows2[0]["name"] != target:
            bad.append(("trending", f"검색한 '{target}' 가 1위로 반영되지 않음"))
    appmod._TREND["at"] = 0.0

    if bad:
        print("\n실패:", bad)
        return 1
    print("\n검색 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
