# -*- coding: utf-8 -*-
"""menu.json 의 items/steps 를 실제 레시피 출처(외부 레시피 사이트·유튜브)로 다시 만든다.

- 재료: 여러 출처에서 2회 이상 나온 재료 + 기존 ing[] + main[] 을 표준 조합으로 삼는다.
- 양: 가장 신뢰도 높은 출처(제목 일치·리뷰 많은 순)의 양을 요리 인분에 맞춰 환산. 없으면 data/qty.py 표준 계량.
- steps: 기준 출처의 실제 조리 순서를 쓰고, 재료명을 표준 이름으로 바꾼 뒤 수치를 items 의 use 로 통일.
- 금액: data/prices.json 참고 단가로만 계산(단가 없으면 cost 없음).
- 근거: 요리마다 출처 목록(ref)을 남긴다.

사용: python3 build_items.py [--dry] [--sample 미역국] [--only k1,k2]
"""
import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
import recipe_sources as rs                        # noqa: E402
from qty import Q                                  # noqa: E402

LPTAG = "AF0945470"
MENU = os.path.join(HERE, "data", "menu.json")
PRICES = os.path.join(HERE, "data", "prices.json")
SRC = os.path.join(HERE, "data", "recipe_src.json")
TOOLS = os.path.join(HERE, "data", "dish_tools.json")
ING = os.path.join(HERE, "data", "ingredients.json")

# ── 요리 종류 (qty 표 폴백 계수용) ────────────────────────────────
TYPES = ["디저트", "양념", "죽", "면", "밥", "전", "튀김", "구이", "찜", "조림", "볶음",
         "무침", "샐러드", "찌개", "국탕", "기타"]
RULES = [
    ("양념", ("소스", "드레싱", "페스토", "잼", "양념장")),
    ("죽", ("죽",)),
    ("면", ("국수", "칼국수", "라면", "라멘", "우동", "소바", "파스타", "스파게티", "펜네", "마카로니",
            "짜장면", "짬뽕", "쫄면", "냉면", "막국수", "쌀국수", "팟타이", "수제비", "짜파게티",
            "비빔면", "탕면", "라볶이", "누들", "라자냐", "곤약국수")),
    ("밥", ("밥", "김밥", "초밥", "스시", "리조또", "오므라이스", "필라프", "파에야", "규동", "가츠동",
            "텐동", "포케", "마키", "컵밥")),
    ("튀김", ("튀김", "카츠", "까스", "텐푸라", "프라이", "치킨", "크로켓", "탕수육", "너겟", "윙")),
    ("구이", ("구이", "스테이크", "바비큐", "로스트", "그릴", "야키", "꼬치", "사테", "케밥", "삼겹살",
              "갈매기살", "차돌박이", "너비아니", "떡갈비", "불닭")),
    ("찜", ("찜", "수육", "보쌈", "편육", "백숙")),
    ("조림", ("조림", "두루치기", "볶음탕", "장조림", "지리")),
    ("볶음", ("볶음", "볶이", "잡채", "탕평채", "불고기", "갈비", "쭈꾸미", "낙곱새")),
    ("무침", ("무침", "겉절이", "생채", "냉채", "나물", "장아찌", "김치", "깍두기", "소박이")),
    ("샐러드", ("샐러드", "셀러드")),
    ("찌개", ("찌개", "전골", "훠궈", "샤브샤브", "스튜", "마라탕", "라탕", "순두부")),
    ("국탕", ("국", "탕", "스프", "수프", "곰탕", "사골", "해장국", "국밥", "설렁탕")),
]
DESSERT_CUISINE = "디저트·간식"
DESSERT_WORDS = ("케이크", "쿠키", "브라우니", "푸딩", "젤라토", "아이스크림", "마카롱", "에클레어",
                 "슈크림", "판나코타", "무스", "카스텔라", "빵", "크로플", "츄러스", "탕후루", "약밥",
                 "경단", "매작과", "강정", "아포가토", "타르트", "스콘", "도넛", "도너츠", "꽈배기",
                 "팝콘", "마들렌", "휘낭시에", "다쿠아즈", "초코파이", "머핀", "핫초코", "유자차",
                 "대추차", "식혜", "수정과", "약과", "한과", "인절미", "송편", "화채", "빙수", "스무디",
                 "주스", "그래놀라바", "오트밀볼", "선데", "아사이볼", "프로틴바", "브레드", "두쫀쿠")


def dish_type(d):
    n = d.get("name", "")
    if d.get("cuisine") == DESSERT_CUISINE or any(w in n for w in DESSERT_WORDS):
        return "디저트"
    for t, words in RULES:
        if any(w in n for w in words):
            return t
    return "기타"


MEAT = {"소고기", "돼지고기", "목살", "갈매기살", "돼지갈비", "소갈비", "돼지 등뼈", "닭고기", "닭가슴살",
        "닭다리", "닭다리살", "닭날개", "닭발", "오리고기", "오리", "양고기", "염소고기", "칠면조", "소꼬리",
        "사골", "소머리", "곱창", "막창", "대창", "소내장", "족발", "순대", "선지", "햄", "스팸", "소시지",
        "베이컨", "프로슈토", "페퍼로니", "하몽", "초리조"}
SEAFOOD = {"새우", "생새우", "오징어", "낙지", "주꾸미", "문어", "해물", "해산물", "바지락", "홍합", "굴",
           "꽃게", "꽃게살", "전복", "랍스터", "미역", "다시마", "김", "멸치", "북어", "고등어", "갈치",
           "조기", "꽁치", "병어", "생선", "동태", "명태", "코다리", "대구", "대구알", "우럭", "복어",
           "미꾸라지", "아귀", "홍어", "민어", "붕어", "붕장어", "장어", "연어", "참치", "참치캔", "명란",
           "연어알", "날치알", "성게", "성게알", "회", "어묵", "오징어채", "파래", "해파리", "골뱅이"}
CARB = {"쌀", "쌀밥", "찹쌀", "보리", "귀리", "퀴노아", "밀가루", "찹쌀가루", "쌀가루", "메밀가루", "콩가루",
        "전분", "옥수수가루", "부침가루", "튀김가루", "빵가루", "라면", "소면", "국수", "칼국수면", "우동면",
        "스파게티면", "파스타면", "펜네", "마카로니", "메밀면", "쌀국수면", "쫄면", "당면", "분모자", "떡",
        "떡국떡", "밀떡", "찹쌀떡", "인절미", "누룽지", "만두", "만두피", "밀전병", "식빵", "바게트",
        "치아바타", "피자도", "번", "영어머핀", "호그롤", "와플", "크루아상", "크루아통", "페이스트리", "피타",
        "또띠아", "라이스페이퍼", "카타이피", "쿠쿠스", "쿠스쿠스", "불구르", "레이디핑거", "크래커", "비스킷",
        "쿠키", "브라우니", "그래놀라", "타피오카", "건두부", "유부", "밀가루면"}
FACTOR = {
    "meat":    [0.5, 0.3, 0.4, 0.8, 1.0, 1.15, 1.0, 1.0, 1.05, 0.8, 0.6, 0.6, 0.4, 0.8, 0.5, 0.8, 0.3, 0.8],
    "seafood": [0.5, 0.3, 0.4, 0.7, 0.9, 1.0, 1.1, 1.0, 1.0, 1.05, 0.9, 0.6, 0.7, 0.4, 0.9, 0.5, 0.3, 0.9],
    "carb":    [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 1.0, 1.0, 0.2, 1.0],
    "veg":     [1.0, 1.0, 1.0, 0.8, 0.9, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.8, 0.9, 0.6, 0.9, 1.0, 0.5, 0.9],
    "other":   [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 1.0],
}
# FACTOR 열 순서: 디저트, 양념, 죽, 면, 밥, 전, 튀김, 구이, 찜, 조림, 볶음, 무침, 샐러드, 찌개, 국탕, 기타
FACTOR_COLS = ["디저트", "양념", "죽", "면", "밥", "전", "튀김", "구이", "찜", "조림", "볶음", "무침",
               "샐러드", "찌개", "국탕", "기타"]


def ing_class(name, cat):
    if name in MEAT or cat == "육류":
        return "meat"
    if name in SEAFOOD or cat == "해산물":
        return "seafood"
    if name in CARB or cat == "곡물·면":
        return "carb"
    if cat in ("채소", "과일", "콩·견과"):
        return "veg"
    return "other"


def nice(v, unit):
    if unit in ("g", "ml"):
        if v >= 100:
            return float(round(v / 10.0) * 10)
        if v >= 20:
            return float(round(v / 5.0) * 5)
        return float(max(1, round(v)))
    if unit == "꼬집":
        return float(max(1, round(v)))
    if v < 1:
        return 0.5
    return round(v * 2) / 2.0


def fmt_num(v):
    if abs(v - 0.5) < 1e-6:
        return "1/2"
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return ("%.1f" % v).rstrip("0").rstrip(".")


def fmt_use(v, unit):
    if unit == "g" and v >= 1000:
        return fmt_num(round(v / 1000.0 * 10) / 10.0) + "kg"
    if unit == "ml" and v >= 1000:
        return fmt_num(round(v / 1000.0 * 10) / 10.0) + "L"
    return fmt_num(v) + unit


def csearch(name):
    import urllib.parse
    return ("https://www.coupang.com/np/search?q=" + urllib.parse.quote(name)
            + "&sorter=salePriceAsc&lptag=" + LPTAG)


def with_tag(url):
    if not url:
        return url
    if "lptag=" in url:
        return url
    return url + ("&" if "?" in url else "?") + "lptag=" + LPTAG


def price_of(name, grams, book):
    p = book.get(name) or {}
    price, pg = p.get("price"), p.get("pack_g")
    if not price or not pg or not grams:
        return {"pack": p.get("pack"), "pack_g": pg, "price": None, "cost": None,
                "prod": p.get("prod"), "url": with_tag(p.get("url")) or csearch(name)}
    # 1팩 가격으로 자르지 않는다 — 1팩보다 많이 쓰는 요리(감자 1kg 등)의 값을 제대로 매긴다.
    cost = int(round(price * grams / pg / 10.0) * 10)
    return {"pack": p.get("pack"), "pack_g": pg, "price": price,
            "cost": max(10, cost), "prod": p.get("prod") or name,
            "url": with_tag(p.get("url")) or csearch(name)}


QTY_STEP = (r"(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*"
            r"(kg|g|ml|L|개|대|공기|컵|큰술|작은술|장|쪽|모|마리|미|알|봉|팩|단|인분|줄|꼬집)"
            r"\s*(\([^)]*\))?")


def clean_steps(steps, limit=40):
    out, seen = [], set()
    for s in steps or []:
        t = re.sub(r"\s+", " ", str(s)).strip()
        t = re.sub(r"^[\d\.\)\-\s]+", "", t)
        if len(t) < 6:
            continue
        key = re.sub(r"[^가-힣]", "", t)[:24]
        if key in seen:
            continue
        seen.add(key)
        out.append(t[:240])
        if len(out) >= limit:
            break
    return out


NO_ITEM_NAMES = {"채소", "야채", "해물", "재료", "양념", "약간", "기", "스테비올배당체", "스테비아"}


def parse_use(use):
    """'1/2개'·'200g' 같은 표기 → (수량, 단위). validate.py 와 같은 식."""
    m = QTY_STEP_FULL.search(str(use or ""))
    if not m:
        return None
    v = m.group(1)
    if "/" in v:
        a, b = v.split("/")
        try:
            v = float(a) / float(b)
        except Exception:                          # noqa: BLE001
            return None
    else:
        v = float(v)
    return v, m.group(2)


QTY_STEP_FULL = re.compile(r"(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*"
                           r"(kg|g|ml|L|개|대|공기|컵|큰술|작은술|장|쪽|모|마리|미|알|봉|팩|단|줄|꼬집)")


def prices_only():
    """가격만 다시 계산한다 — 레시피 본문(items 의 n·use·gu, steps·tools·ing·ref)은 그대로 둔다.

    매일 갱신이 build_items.py 를 통째로 돌리면 외부 레시피 출처로 steps 를 다시 써서
    355개 요리의 조리 순서가 바뀌고 검사(tools 72건 등 105건)가 깨졌다(2026-12-17).
    단가표(prices.json)만 바뀐 날에는 이 안전 모드로 금액·상품·링킬만 맞춘다.
    """
    menu = json.load(open(MENU, encoding="utf-8"))
    book = json.load(open(PRICES, encoding="utf-8"))
    n_changed = n_priced = n_unpriced = 0
    for d in menu:
        for it in d.get("items") or []:
            nm = it.get("n")
            pu = parse_use(it.get("use"))
            if not nm or not pu:
                continue
            g = rs.grams_of(nm, pu[0], pu[1], Q)
            pr = price_of(nm, g, book)
            before = (it.get("price"), it.get("pack"), it.get("pack_g"), it.get("cost"))
            it["price"] = pr["price"]
            it["pack"] = pr["pack"]
            it["pack_g"] = pr["pack_g"]
            it["prod"] = pr["prod"]
            it["url"] = pr["url"]
            if pr["cost"] is None:
                it.pop("cost", None)
            else:
                it["cost"] = pr["cost"]
            if pr["price"]:
                n_priced += 1
            else:
                n_unpriced += 1
            if before != (it.get("price"), it.get("pack"), it.get("pack_g"), it.get("cost")):
                n_changed += 1
    with open(MENU, "w", encoding="utf-8") as f:
        json.dump(menu, f, ensure_ascii=False, separators=(",", ":"))
    print("가격만 갱신: 금액 바뀐 재료 %d줄 · 단가 있음 %d · 없음 %d" % (n_changed, n_priced, n_unpriced))
    print("저장:", MENU, os.path.getsize(MENU) // 1024, "KB")
    return menu


def build(dry=False, sample=None, only=None):
    menu = json.load(open(MENU, encoding="utf-8"))
    book = json.load(open(PRICES, encoding="utf-8"))
    ing_rows = json.load(open(ING, encoding="utf-8"))
    cat = {g["n"]: g.get("cat") for g in ing_rows}
    names = rs.Names(ing_rows)
    try:
        srcs = json.load(open(SRC, encoding="utf-8")).get("dishes", {})
    except Exception:                              # noqa: BLE001
        srcs = {}
    try:
        tools_map = json.load(open(TOOLS, encoding="utf-8"))
    except Exception:                              # noqa: BLE001
        tools_map = {}

    stats = Counter()
    out = []
    for d in menu:
        k = d.get("k")
        if only and k not in only:
            out.append(d)
            continue
        name = d.get("name", "")
        serv = d.get("servings") or 2
        mains = [str(x) for x in (d.get("main") or [])]
        ing = [str(x) for x in (d.get("ing") or [])]
        sources = [s for s in (srcs.get(k, {}).get("sources") or []) if s.get("ing")]

        # ── 출처별 재료 파싱 ──
        parsed = []                                # [(source, {canon: (v,u)}, {canon: raw})]
        for s in sources:
            # 인분 표기가 없는 레시피는 주재료 양으로 인분을 추정한다
            if not s.get("servings"):
                ratios = []
                for line in s["ing"]:
                    cn = names.match(line, ing + mains)
                    q0 = Q.get(cn)
                    if cn in mains and q0 and q0[0] in ("g", "ml"):
                        amt0 = rs.parse_amount(line)
                        if amt0:
                            g0 = rs.grams_of(cn, amt0[0], amt0[1], Q)
                            if g0 and q0[2]:
                                ratios.append(g0 / float(q0[2]))
                if ratios:
                    ratios.sort()
                    med = ratios[len(ratios) // 2]
                    s["servings"] = max(1, min(8, int(round(med * 2))))
                else:
                    s["servings"] = 2
            got, rawmap = {}, {}
            for line in s["ing"]:
                cn = names.match(line, ing + mains)
                if not cn:
                    continue
                amt = rs.parse_amount(line)
                if cn not in got or (amt and not got[cn]):
                    got[cn] = amt
                rawmap.setdefault(cn, rs.strip_name(line))
            if got:
                parsed.append((s, got, rawmap))
        freq = Counter()
        for _, got, _ in parsed:
            for cn in got:
                freq[cn] += 1

        # 기준 출처: 제목 일치도 → 리뷰 수
        def src_score(x):
            s0, got, _ = x
            cov = sum(1 for m in mains if m in got)
            amt = sum(1 for v in got.values() if v)
            return (cov, s0.get("match") or 0, amt, s0.get("reviews") or 0)
        parsed.sort(key=src_score, reverse=True)
        ref = parsed[0] if parsed else (None, {}, {})

        # ── 표준 재료 조합 ──
        final = []
        for cn in mains + ing:
            if cn and cn not in final and (cn in freq or cn in mains or cn in ing):
                final.append(cn)
        for cn, f in freq.most_common():
            if f >= 2 and cn not in final:
                final.append(cn)
        # 비슷한 이름 하나로 합치기 (다진마늘 → 마늘 등)
        MERGE = {"다진마늘": "마늘", "쪽파": "대파", "실파": "대파", "깐마늘": "마늘",
                 "목살": "돼지고기", "삼겹살": "돼지고기", "앞다리살": "돼지고기", "갈매기살": "돼지고기",
                 "오겹살": "돼지고기", "등심": "소고기", "안심": "소고기", "양지": "소고기",
                 "국거리": "소고기", "닭다리살": "닭고기", "닭가슴살": "닭고기"}
        if "스파게티면" in final and "파스타면" in final:
            final.remove("파스타면")
        if "소갈비" in final and "돼지갈비" in final:
            final.remove("돼지갈비" if "소갈비" in mains else "소갈비")
        if "소고기" in final and "돼지고기" in final and ("소고기" in mains or "돼지고기" in mains):
            final.remove("돼지고기" if "소고기" in mains else "소고기")
        for alias, target in MERGE.items():
            if alias in final and target in final:
                final.remove(alias)
        # 조리 순서에만 수치로 나오는 표준 재료도 넣는다
        steps_ref = clean_steps((ref[0] or {}).get("steps") or d.get("steps") or [])
        steps_txt = " ".join(steps_ref)
        for cn in list(cat):
            if cn in final or len(cn) < 2 or cn not in steps_txt:
                continue
            if re.search(re.escape(cn) + r"\s*\d", steps_txt) and cn in Q:
                final.append(cn)
                stats["from_steps"] += 1

        # ── 양 정하기 ──
        items, use_of = [], {}
        typ = dish_type(d)
        col = FACTOR_COLS.index(typ) if typ in FACTOR_COLS else FACTOR_COLS.index("기타")
        for cn in final:
            unit = side = main = gu = None
            q = Q.get(cn)
            if q:
                unit, side, main, gu = q
            amt = None
            chosen = None
            for s, got, rawmap in parsed:
                if cn in got and got[cn]:
                    v, u = got[cn]
                    sy = s.get("servings") or 2
                    scale = serv / float(sy)
                    if u in ("g", "ml") and v * scale > 3000:
                        continue
                    amt = (v * scale, u)
                    chosen = s
                    break
            if amt is None:
                if q:
                    role = main if cn in mains else side
                    role = role * FACTOR[ing_class(cn, cat.get(cn))][col] * (serv / 2.0)
                    amt = (nice(role, unit), unit)
                    stats["qty_fallback"] += 1
                else:
                    continue
            v, u = amt
            if u == "캔":
                v, u = v * 400, "g"
            if q:
                g_now = rs.grams_of(cn, v, u, Q)
                base = (main if cn in mains else side) or 1
                g_base = rs.grams_of(cn, base, q[0], Q)
                if not g_now or (g_base and (g_now < g_base * 0.25 or g_now > g_base * 2.5)):
                    stats["clamped"] += 1
                    role = base * FACTOR[ing_class(cn, cat.get(cn))][col] * (serv / 2.0)
                    v, u = nice(role, q[0]), q[0]
            v = nice(v, u)
            use = fmt_use(v, u)
            grams = rs.grams_of(cn, v, u, Q)
            pr = price_of(cn, grams, book)
            it = {"n": cn, "use": use, "gu": round(grams, 1), "cost": pr["cost"],
                  "price": pr["price"], "pack": pr["pack"], "pack_g": pr["pack_g"],
                  "prod": pr["prod"], "url": pr["url"], "src": "참고" if pr["price"] else None}
            if it["cost"] is None:
                it.pop("cost")
            if cn in NO_ITEM_NAMES:
                continue
            items.append(it)
            use_of[cn] = (use, grams)
            stats["items"] += 1
            stats["priced" if pr["price"] else "unpriced"] += 1

        # ── steps: 재료명 표준화 + 수치 통일 ──
        canon_map = {"다진마늘": "마늘", "쪽파": "대파", "실파": "대파"}
        for s, got, rawmap in parsed:
            for cn, raw in rawmap.items():
                if cn in use_of and len(raw) >= 2:
                    canon_map[raw] = cn
        for s, got, _ in parsed:
            for line in s["ing"]:
                cn = names.match(line, ing + mains)
                raw = rs.strip_name(line)
                if cn in use_of and len(raw) >= 1 and raw != cn:
                    canon_map[raw] = cn
        steps_final = []
        pat_names = sorted(use_of, key=len, reverse=True)
        pat = re.compile("(?<![가-힣])(" + "|".join(re.escape(n) for n in pat_names) + r")\s*" + QTY_STEP) if pat_names else None
        try:
            _scale = serv / float((ref[0] or {}).get("servings") or 2)
        except Exception:                          # noqa: BLE001
            _scale = 1.0

        def scale_step(t):
            if abs(_scale - 1.0) < 1e-6:
                return t

            def srep(m):
                v = float(m.group(1))
                u = m.group(2)
                nv = v * _scale
                if u in ("g", "ml") and nv >= 10:
                    nv = round(nv)
                else:
                    nv = round(nv * 10) / 10.0
                return fmt_num(nv) + u
            t = re.sub(r"(\d+(?:\.\d+)?)\s*(스푼|수저|숟가락|스푼반)", r"\1큰술", t)
            return re.sub(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|L|개|대|쪽|장|모|마리|큰술|작은술|컵|봉|팩|근|줌)",
                          srep, t)

        PART = r"\s*(?:은|는|을|를|이|가|과|와|의|에|로|으로|만|도|부터|까지|\s)?\s*"
        wide = (re.compile("(?<![가-힣])(" + "|".join(re.escape(n) for n in pat_names) + ")" + PART + QTY_STEP)
                if pat_names else None)
        for st in steps_ref:
            st = re.sub(r"(\d+(?:\.\d+)?)\s*(스푼|수저|숟가락)", r"\1큰술", st)
            st = re.sub(r"(\d+(?:\.\d+)?)\s*T(?![A-Za-z가-힣])", r"\1큰술", st)
            st = re.sub(r"(\d+(?:\.\d+)?)\s*t(?![A-Za-z가-힣])", r"\1작은술", st)
            st = scale_step(st)
            for raw, cn in sorted(canon_map.items(), key=lambda x: -len(x[0])):
                if raw != cn:
                    st = re.sub(r"(?<![가-힣])" + re.escape(raw) + r"(?![가-힣])", cn, st)

            def rep(m):
                nm = m.group(1)
                return nm + " " + use_of[nm][0]
            if wide:
                st = wide.sub(rep, st)
            st = re.sub(r"(g|ml|kg|L)로\b", r"\1으로", st)
            steps_final.append(st)
        if not steps_final:
            steps_final = d.get("steps") or []

        d["items"] = items
        d["steps"] = steps_final
        d["ing"] = [cn for cn in final if cn in {i["n"] for i in items}]
        d["tools"] = tools_map.get(k) or []
        d["ref"] = [{"s": s.get("site"), "t": (s.get("title") or "")[:60], "u": s.get("url"),
                     "r": s.get("reviews") or 0}
                    for s, _, _ in parsed[:3]]
        d["idtype"] = typ
        out.append(d)

        if sample and sample in name:
            print(f"\n[{name}] {d.get('cuisine')} {serv}인분 · {typ} · 출처 {len(parsed)}")
            for it in items:
                print(f"   {it['n']:<9} {it['use']:<9} {(str(it.get('cost')) + '원'):<8} "
                      f"{(it['pack'] or ''):<8} {(it['prod'] or '')[:34]}")
            for s in steps_final[:6]:
                print("   *", s)
            print("   ref:", d["ref"])

    print("\nitems", stats["items"], "· 단가", stats["priced"], "· 무단가", stats["unpriced"],
          "· qty 폴백", stats["qty_fallback"], "· steps에서 추가", stats["from_steps"])
    empty = [d["name"] for d in out if not d.get("items")]
    print("items 빈 요리", len(empty), empty[:12])
    if dry:
        return out
    if not os.path.exists(MENU + ".bak"):
        shutil.copy(MENU, MENU + ".bak")
    with open(MENU, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("저장:", MENU, os.path.getsize(MENU) // 1024, "KB")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--sample")
    ap.add_argument("--only")
    ap.add_argument("--prices-only", action="store_true",
                    help="단가만 다시 계산(조리 순서·재료 본문은 그대로) — 매일 가격 갱신용")
    a = ap.parse_args()
    if a.prices_only:
        prices_only()
        sys.exit(0)
    build(dry=a.dry, sample=a.sample,
          only=set(x.strip() for x in a.only.split(",")) if a.only else None)
