# -*- coding: utf-8 -*-
"""v89.27: 홈 「전체 요리」 카탈로그 빌드 — 노출 1,802종 전체를 8개 구분 탭으로 매핑.
v89.28: 한식 우선 정렬용 cuisine(메뉴 원문 cuisine: 한식·양식·일식…) 필드 추가 — 화면 정렬은 index.html(homeAllOrdered) 담당.
v89.29: 동일이름 중복 120그룹 정리(제외 74) 후 노출 1,728종 기준으로 재빌드.
v89.30: 정통 영상 교체 16종 + 변형 영상에서 분리한 신규 레시피 8종 → 노출 1,736종.
v89.33: HOLD 2종 삭제(sasimi·hanse-bananauyu-yt) → 노출 1,734종.
v89.40: HOLD 34종 재검색 — 교체 15종 + 삭제 19종 → 노출 1,715종.
v89.42: 2차 전수점검(MED·의심·보류) — 교체 49종 + 삭제 9종 → 노출 1,706종.
v89.46: 오늘의 레시피 신규 9종 정식 추가 → 노출 1,715종.
v89.60: 오늘의 레시피 2026-12-28 신규 9종 정식 추가 → 노출 1,251종.
v89.71: 오늘의 레시피 2026-12-29 신규 10종 정식 추가 → 노출 1,261종.
v89.83: 오늘의 레시피 2026-12-30 신규 10종 정식 추가 → 노출 1,271종.
v89.92: 오늘의 레시피 2026-12-31 신규 10종 정식 추가 → 노출 1,381종.
v89.93: 도자기 계란찜 신규 1종 정식 추가 → 노출 1,382종.
v89.95: 오늘의 레시피 2027-01-01 신규 10종 정식 추가 → 노출 1,392종.
v89.98: 대파 닭구이 덮밥 신규 1종 정식 추가 → 노출 1,393종.
v90.00: 자취생 1순위 참치덮밥 신규 1종 정식 추가 → 노출 1,394종.
v90.01: 분식집 황금비율 비빔국수 신규 1종 정식 추가 → 노출 1,395종.
v90.02: 오늘의 레시피 2027-01-02 신규 10종 정식 추가 → 노출 1,405종.

입력 (읽기만):
  data/shorts.json      노출 1,715종 목록(키) + 쇼츠 조회수(views)
  data/menu_index.json  이름·cuisine·idtype·1인분 원가(per)·대표 사진 경로
  data/calories.json    칼로리(kcal) — dishes[k][0]
  data/menu_*.json      조리시간(cook_min, 영상 연결 280종)

출력:
  data/catalog.json

구분 탭 8개: 밥 · 찌개 · 국·탕 · 면 · 볶음 · 구이·찜 · 반찬·무침 · 간식
  - idtype 이 하나로 분명한 요리는 idtype → 구분 1:1 매핑.
  - idtype 이 '기타·요리·메인·양식·두부' 인 요리(217종)만 이름 키워드 규칙으로 배정.
  - 모든 노출 요리가 정확히 1개 구분에 배정(누락 0·중복 0), 8개 구분 모두 1종 이상.

정렬: 조회수 내림차순 → 1인분 원가 오름차순 → 이름(그래서 앞 9종이 그 구분의 인기 9종).

사용:
  python3 build_catalog.py
"""
import collections
import glob
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

CATS = ["밥", "찌개", "국·탕", "면", "볶음", "구이·찜", "반찬·무침", "간식"]

# ── 1) idtype 1:1 (분명한 것) ────────────────────────────────────────────────
DIRECT = {
    "밥": ["밥", "덮밥", "김밥", "카레", "죽"],
    "찌개": ["찌개", "국·찌개"],
    "국·탕": ["국탕", "탕", "국", "전골", "해장국", "만둣국", "떡국"],
    "면": ["면", "라면", "칼국수"],
    "볶음": ["볶음"],
    "구이·찜": ["구이", "찜", "조림", "스테이크", "수육"],
    "반찬·무침": ["무침", "전", "반찬", "김치", "김치·절임", "장아찌", "양념"],
    "간식": ["디저트", "음료", "샐러드", "튀김", "떡볶이", "토스트", "분식", "라볶이", "만두"],
}
ID2CAT = {}
for _c, _ms in DIRECT.items():
    for _m in _ms:
        assert _m not in ID2CAT, "duplicate idtype: " + _m
        ID2CAT[_m] = _c

# 못박은 예외(이름 → 구분). 키워드보다 먼저 본다.
EXACT = {
    "하면": "국·탕",          # 알배추 된장국
    "분만": "반찬·무침",       # 마늘쫑 무침
    "빠스": "간식",            # 옥수수 튀김
    "아쉬": "국·탕",           # 소고기·감자 스튜
    "사시미": "반찬·무침",
    "양장피": "반찬·무침",
    "에그베네딕트": "간식",
    "오뎅": "국·탕",
    "닭계장": "국·탕",
    "닭발": "볶음",
    "반미": "간식",
    "옥수수 삶기": "간식",
    "달걀 삶기": "간식",
    "녹두빈대떡": "반찬·무침",   # 전
    "기본 달걀말이": "반찬·무침",
}

# ── 2) 이름 키워드 규칙(위에서부터 먼저 맞는 것) — 기타·요리·메인·양식·두부 전용 ──
RULES = [
    ("반찬·무침", ["계란말이", "달걀말이", "빈대떡"]),
    ("국·탕", ["개장", "계장", "한마리", "똠얌", "아쉬", "탕", "국", "전골"]),
    ("찌개", ["찌개", "짜글이"]),
    ("간식", ["빵", "토스트", "샌드위치", "피자", "햄버거", "와플", "모찌", "크레페", "꿀떡", "개떡",
              "슈가떡", "떡", "소떡소떡", "라면땅", "콘치즈", "과카몰리", "코울슬로", "카프레제",
              "미숫가루", "가라아게", "돈가스", "꿔바로우", "오코노미야끼", "타코", "퀘사디아",
              "샤오롱바오", "캘리포니아롤", "멘보샤", "파닭", "핫도그", "피클", "사라다", "만두",
              "삶기", "에그베네딕트"]),
    ("볶음", ["볶음", "두루치기", "마파두부", "깐풍", "깐쇼", "칠리새우", "크림새우", "팔보채",
              "유산슬", "미트볼", "라따뚜이", "감바스", "오믈렛", "에그인헬"]),
    ("면", ["국수", "라면", "우동", "파스타", "스파게티", "짜장", "짜파게티", "게티", "알리오올리오",
            "카르보나라", "나시고랭", "카치면", "쫄면", "막국수", "라멘", "소바", "카오소이",
            "팟씨유", "면"]),
    ("구이·찜", ["구이", "찜", "조림", "스테이크", "수육", "족발", "오향장육", "차돌박이",
                 "동파육", "게장", "새우장"]),
    ("밥", ["밥", "죽", "카레", "커리", "오니기리", "초밥", "빠에야", "리조또"]),
    ("반찬·무침", ["무침", "쌈", "장아찌", "김치", "동치미", "육회", "물회", "강회", "계란말이",
                  "동그랑땡", "콩자반", "순대", "무쌈", "롤", "전"]),
]
# 그래도 안 걸리는 이름의 기본 구분
FALLBACK = "반찬·무침"


def classify(name, idtype):
    nm = str(name or "")
    # v89.65: 이름이 '탕'으로 끝나는 국물 요리(마라탕·얼큰 계란탕 등)는 찌개가 아니라 국·탕 탭으로 보낸다.
    #        (찌개 탭에 이름이 '탕'인 요리가 섞여 있던 것을 깔끔히 분리 — 노출 1,251종 중복 0·손실 0)
    if nm.endswith("탕") and idtype in ("찌개", "국·찌개"):
        return "국·탕", "exact:탕"
    if idtype in ID2CAT:
        return ID2CAT[idtype], "idtype"
    if nm in EXACT:
        return EXACT[nm], "exact"
    for cat, kws in RULES:
        for kw in kws:
            if kw in nm:
                return cat, "kw:" + kw
    return FALLBACK, "fallback"


def main():
    shorts_doc = json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8"))
    shorts = shorts_doc["items"]
    mi = json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))
    idx = {r["k"]: r for r in mi}
    cal = (json.load(open(os.path.join(DATA, "calories.json"), encoding="utf-8")).get("dishes") or {})
    cook = {}
    for f in sorted(glob.glob(os.path.join(DATA, "menu_[0-9]*.json"))):
        if "staging" in f or "excluded" in f:
            continue
        try:
            arr = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(arr, list):
            continue
        for it in arr:
            k = it.get("k")
            if k in shorts and it.get("cook_min"):
                cook.setdefault(k, int(it["cook_min"]))

    missing = [k for k in shorts if k not in idx]
    assert not missing, "menu_index 에 없는 노출 키: %s" % missing[:5]

    how = collections.Counter()
    rows = []
    for k in shorts:
        r = idx[k]
        cat, rule = classify(r.get("name"), r.get("idtype"))
        how[rule.split(":")[0]] += 1
        thumb = r.get("image_t") or r.get("image") or ""
        c = cal.get(k)
        kcal = int(c[0]) if c and c[0] else 0
        rows.append({
            "k": k,
            "name": r.get("name") or k,
            "cat": cat,
            "cuisine": str(r.get("cuisine") or "").strip(),
            "per": int(r.get("per") or 0),
            "kcal": kcal,
            "cook_min": int(cook.get(k) or 0),
            "views": int((shorts[k] or {}).get("views") or 0),
            "thumb": thumb if str(thumb).startswith("/static/") else "",
            "has_shorts": bool((shorts[k] or {}).get("sid")),
        })

    # 정렬: 조회수 내림차순 → 1인분 원가 오름차순 → 이름
    rows.sort(key=lambda x: (-x["views"], x["per"] or 999999, x["name"]))

    counts = collections.Counter(x["cat"] for x in rows)
    unknown = [x["k"] for x in rows if x["cat"] not in CATS]
    assert not unknown, "알 수 없는 구분: %s" % unknown[:5]
    empty = [c for c in CATS if counts.get(c, 0) == 0]
    assert not empty, "빈 구분: %s" % empty
    assert sum(counts.values()) == len(rows) == 1405, (sum(counts.values()), len(rows))

    out = {
        "updated": str(shorts_doc.get("updated") or ""),
        "count": len(rows),
        "cats": CATS,
        "counts": {c: int(counts.get(c, 0)) for c in CATS},
        "items": rows,
    }
    with open(os.path.join(DATA, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

    print("TOTAL", len(rows), "| counts", out["counts"], "| rules", dict(how))
    print("catalog.json bytes:", os.path.getsize(os.path.join(DATA, "catalog.json")))


if __name__ == "__main__":
    main()
