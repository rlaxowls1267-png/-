# -*- coding: utf-8 -*-
"""사진만 필요한 재료 — 정해 둔 검색어로 쿠팡 카드 사진을 받는다(상품명에 이름이 들어 있으면 채택).

첫 시도(work/fetch_imgs.py)에서 상품명 규칙을 통과하지 못한 이름들만 다룬다.
결과는 work/img_map.json 에 합친다.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
sys.path.insert(0, os.path.join(HERE, "work"))

import price_source as ps          # noqa: E402
import siva                         # noqa: E402

OUT = os.path.join(HERE, "work", "img_map.json")

# 이름: [검색어...] — 앞에서부터 시도
PLAN = {
    "라면": ["봉지라면", "라면 5입", "진라면"],
    "당면": ["자른당면", "당면 1kg", "납작당면"],
    "바지락": ["생물 바지락", "바지락 1kg"],
    "완두콩": ["완두콩", "냉동 완두콩"],
    "녹두": ["녹두", "깐녹두"],
    "콩": ["백태", "콩 1kg", "메주콩"],
    "대두": ["대두", "콩 1kg"],
    "메주콩": ["메주콩", "백태"],
    "흰콩": ["흰콩", "백태"],
    "갓": ["갓 1단", "청갓", "갓김치"],
    "멍게": ["멍게", "멍게 1kg"],
    "미더덕": ["미더덕", "미더덕 1kg"],
    "개조개": ["개조개", "모시조개"],
    "피조개": ["피조개", "새꼬막"],
    "맛조개": ["맛조개", "개조개"],
    "오돌뼈": ["오돌뼈", "돼지 오돌뼈"],
    "피시소스": ["피시소스", "남플라"],
    "타코시즈닝": ["타코시즈닝", "칠리파우더"],
    "카옌페퍼": ["카옌페퍼", "고춧가루"],
    "칠리가루": ["칠리가루", "고춧가루"],
    "칠리플레이크": ["칠리플레이크", "고춧가루"],
    "XO소스": ["XO소스", "굴소스"],
    "롱빈": ["롱빈", "줄콩"],
    "템페": ["템페", "콩단백"],
    "완두콩캔": ["완두콩 통조림", "완두콩"],
}


def main():
    try:
        got = json.load(open(OUT, encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        got = {}
    for n, queries in PLAN.items():
        if got.get(n):
            continue
        for q in queries:
            try:
                cards = siva.parse(siva.fetch(q))
            except Exception as e:                   # noqa: BLE001
                print(n, q, "요청 실패", repr(e), flush=True)
                continue
            for c in cards:
                if "쿠팡" not in c.get("platform", "") or not c.get("available", True):
                    continue
                img = ps.thumb(c.get("img") or "")
                if not ps.coupang_img(img) or n not in c["title"]:
                    continue
                if not ps.img_ok(img):
                    continue
                got[n] = img
                print("%s ← %s" % (n, c["title"][:50]), flush=True)
                break
            if got.get(n):
                break
            time.sleep(0.2)
        if not got.get(n):
            print("%s: 못 찾음" % n, flush=True)
    json.dump(got, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("총 %d개" % len(got))


if __name__ == "__main__":
    main()
