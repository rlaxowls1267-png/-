# -*- coding: utf-8 -*-
"""사진이 없는 재료의 실제 상품 사진을 식비세이버 카드에서 받는다(가격은 쓰지 않는다).

상품명(괄호 밖)에 그 재료가 들어 있고, 앞에 붙은 말이 브랜드·수식어뿐이면 그 상품 사진을 쓴다.
사진이 실제로 열리는지(200 OK, image/*) 확인한 뒤 200x200 썸네일 주소만 남긴다.
결과: work/img_map.json {재료: 사진주소}
"""
import argparse
import collections
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
sys.path.insert(0, os.path.join(HERE, "work"))

import price_source as ps          # noqa: E402
import siva                         # noqa: E402
import small_pack as spk            # noqa: E402

BOOK = os.path.join(HERE, "data", "prices.json")
FILL = os.path.join(HERE, "data", "ing_price_fill.json")
OUT = os.path.join(HERE, "work", "img_map.json")
FREE = {"물", "얼음", "김치국물"}
MODS = ("햇", "국산", "국내산", "수입", "수입산", "국산산", "최상급", "최고급", "프리미엄", "특", "상",
        "중", "소", "왕", "미니", "알", "깐", "손질", "다진", "건", "말린", "생", "냉동", "냉장",
        "훈제", "자연", "황토", "당일", "무농약", "유기농", "친환경", "haccp", "가정용", "업소용",
        "슬라이스", "분말", "가루", "100", "완숙", "반숙", "제주", "한우", "한돈", "호주산", "미국산",
        "노르웨이산", "통", "참", "순", "매운", "순한", "보통", "굵은", "가는", "고운", "자른", "썬")
BAD_TAIL = ("시럽", "주스", "즙", "잼", "쨈", "차", "캔디", "과자", "쿠키", "케이크", "아이스크림",
            "스무디", "칩", "스낵", "선물", "세트", "통조림", "밀키트", "반찬", "도시락", "김밥",
            "볶음밥", "만두", "피클", "장아찌", "절임", "무침", "조림", "튀김", "구이", "스테이크",
            "젤리", "푸딩", "양갱", "부각", "튀각", "라면", "컵라면", "사발면", "스프")
MULTI = ("골라", "택1", "모둠", "혼합", "믹스", "증정", "선택", "1+1", "사은품")


def _noparen(s):
    return re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", str(s or ""))


def head_ok(name, title):
    """괄호 밖 상품명에서 그 재료가 '낱말'로 나오는가. 앞이 브랜드·수식어면 좋다."""
    t = _noparen(title).lower()
    tt = re.sub(r"\s+", "", t)
    if any(w in tt for w in MULTI):
        return False
    pat = re.compile(r"\s*".join(re.escape(c) for c in name.lower().strip()))
    for m in pat.finditer(t):
        before = t[:m.start()]
        after = t[m.end():m.end() + 4]
        ok_head = (not before.strip()) or before.endswith(" ")
        if not ok_head:
            tok = re.split(r"[\s,\(\)\[\]·/\-]", before.strip())[-1] if before.strip() else ""
            ok_head = any(tok.lower().endswith(w) for w in MODS)
        if not ok_head:
            continue
        if any(after.lstrip().startswith(w) for w in BAD_TAIL):
            continue
        return True
    return False


def targets():
    book = json.load(open(BOOK, encoding="utf-8"))
    fill = json.load(open(FILL, encoding="utf-8"))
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
    want = set()
    for n in ing:
        if n in FREE:
            continue
        f = fill.get(n) or {}
        src = f.get("img_of") or ""
        cand = (book.get(n) or {}).get("img") or ((book.get(src) or {}).get("img") if src else "")
        if not cand:
            want.add(n)
    for n, v in book.items():
        if not v.get("img"):
            want.add(n)
    return sorted(want, key=lambda n: -ing.get(n, 0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=float, default=250)
    a = ap.parse_args()
    todo = targets()
    try:
        got = json.load(open(OUT, encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        got = {}
    todo = [n for n in todo if n not in got]
    print("사진이 필요한 재료 %d개" % len(todo), flush=True)
    t0 = time.time()
    for i, n in enumerate(todo, 1):
        if time.time() - t0 > a.budget:
            print("예산 소진", flush=True)
            break
        found = ""
        for q in [n] + [x for x in spk.QUERY_ALIAS.get(n, []) if x != n]:
            try:
                cards = siva.parse(siva.fetch(q))
            except Exception as e:                   # noqa: BLE001
                print("  %s: 요청 실패 %r" % (n, e), flush=True)
                continue
            for c in cards:
                if "쿠팡" not in c.get("platform", "") or not c.get("available", True):
                    continue
                img = ps.thumb(c.get("img") or "")
                if not ps.coupang_img(img) or not head_ok(n, c["title"]):
                    continue
                if not ps.img_ok(img):
                    continue
                found = img
                print("[%d/%d] %s ← %s" % (i, len(todo), n, c["title"][:46]), flush=True)
                break
            if found:
                break
            time.sleep(0.15)
        if not found:
            print("[%d/%d] %s: 사진 못 찾음" % (i, len(todo), n), flush=True)
        else:
            got[n] = found
        json.dump(got, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        time.sleep(0.15)
    print("사진 확보 %d개" % len(got))


if __name__ == "__main__":
    main()
