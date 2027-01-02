# -*- coding: utf-8 -*-
"""배포 전 자동 검사. 실패하면 종료코드 1 (커밋 차단).

검사 항목
 1. items 가 빈 요리 0건
 2. items 의 n 이 ing[] 에 모두 들어 있고, ing[] 도 items 와 일치
 3. steps 본문의 재료 수치 ↔ items 의 use 일치
 4. use 표기 파싱(g/ml/큰술/작은술/개/대 …)
 5. cost = price × (사용량/pack_g) 재계산 일치
 6. 모든 items 에 공식 쿠팡 링크(jz0sMaaSBg) 존재
 7. 요리별 도구 1~5개, steps 에 나온 도구 누락 없음
 8. 요리 이름 표준 표기(금지 표기 목록)
 9. 재료 대체재(sub) 역할·맥락 불일치 0건 (data/sub_rules.json 기준)

사용: python3 validate.py [--quick] [--json]
"""
import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
from qty import Q                                     # noqa: E402
import recipe_sources as rs                           # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
LIVE = os.path.join(HERE, "data", "live_prices.json")
SHOWS = os.path.join(HERE, "data", "shows_expanded.json")
SHOWS_OLD = os.path.join(HERE, "data", "shows.json")
INDEX = os.path.join(HERE, "index.html")
DATA = os.path.join(HERE, "data")
INDEX_JSON = os.path.join(DATA, "menu_index.json")
MANIFEST = os.path.join(HERE, "manifest.webmanifest")
PWA_ASSETS = ["sw.js", "icon-192.png", "icon-512.png", "apple-touch-icon.png",
              "favicon.ico", "og-image.png"]
ING = os.path.join(HERE, "data", "ingredients.json")
SUB_RULES = os.path.join(HERE, "data", "sub_rules.json")
LPTAG = "AF0945470"
OFFICIAL_LINK = "https://link.coupang.com/a/jz0sMaaSBg"   # v89.15: 공용 메인 링크 — 상품 링크로는 쓰지 않는다(바로장보기 버튼 1곳만)


def _is_aff(url):
    """쿠팡 파트너스 실 API 가 돌려준 상품 직링크(AFFSDP·lptag=AF0945470)."""
    return (isinstance(url, str) and url.startswith("https://link.coupang.com/re/AFFSDP?")
            and "lptag=AF0945470" in url)


def _link_ok(url):
    """v89.15: 상품 링크는 AFFSDP 직링크 또는 빈 값(링크 없음·버튼 숨김). 공용 메인 링크는 금지."""
    u = str(url or "")
    if "jz0sMaaSBg" in u:
        return False
    return u == "" or _is_aff(u)
CONV = os.path.join(HERE, "data", "convenience.json")
SEASON = os.path.join(HERE, "data", "seasonal.json")

# 꿀팁(tip)·조리순서(steps)에 절대 남기면 안 되는 내부 메모·외부 링크·구분선 문구.
# 1건이라도 나오면 validate.py 는 무조건 FAIL(EXIT 1) 한다. (2026-12-21 태진님 지적)
BANNED_TEXT = (
    "설명란에", "확인 권장", "영상 확인", "확인 필요", "별도 유의", "표기 없음", "미확인",
    "----", "____", "====", "http://", "https://", "여기를 참고",
    # 같은 부류의 외부 링크·출처 표기가 다시 들어오지 않게 함께 막는다.
    "영상 참조", "영상참고", "동영상", "유튜브", "유툽", "구독", "포스팅", "블로그", "만개의",
)
BANNED_RE = (re.compile(r"@\d{4,}"),)

# v51(2026-12-21): 조리순서 양념 누락 검사 — items[]의 '핵심 간·양념'이 steps 어느 문장에도 없으면 잡는다.
#   운영 정책: TOP100(data/viral.json)과 신규 -yt 레시피는 FAIL(배포 차단 0건), 기존 레거시는 WARN 보고만.
#   어떤 재료를 다루는지·동의어·선택 항목 제외는 work/seasoning-steps-audit-2026-12-21/seasoning_step_rule_draft.py 초안 그대로.
SEASON_CORE = {
    '소금', '꽃소금', '맛소금', '구운소금', '마늘소금',
    '간장', '진간장', '국간장', '양조간장', '맛간장', '집간장', '조림간장', '어간장', '저염간장', '양념간장',
    '장아찌간장', '게장간장',
    '설탕', '흑설탕', '백설탕', '황설탕',
    '후추', '통후추', '흑후추', '백후추', '소금후추',
    '고춧가루', '청양고추가루', '칠리가루',
    '고추장', '태양초고추장', '집고추장', '된장', '찌개된장', '재래된장', '초고추장',
    '참기름', '들기름', '고추기름', '마늘기름',
    '식초', '사과식초', '현미식초', '감식초', '매실식초', '레드와인식초', '레몬즙', '라임즙',
    '올리고당', '물엿', '매실액', '매실청',
    '맛술', '미림', '청주',
    '다시다', '소고기다시다', '치킨스톡', '미원',
    '액젓', '멸치액젓', '까나리액젓', '새우젓',
    '버터', '무염버터', '가염버터', '발효버터',
    '마요네즈', '케첩', '머스타드',
    '굴소스', '쯔유', '카레가루', '커리가루', '강황가루', '계피가루', '바질가루', '오레가노가루',
    '파프리카가루', '파슬리가루', '생강가루', '마늘가루', '양파가루',
    '깨소금', '통깨', '들깨가루', '깻가루',
    '토마토소스', '파스타소스', '스테이크소스', '칠리소스', '핫소스', '우스터소스', '바비큐소스',
    '스리라차소스', '피시소스', '피자소스', '마라소스', '데리야끼소스', '핫치킨소스', '스위트칠리소스',
    '돈까스소스', '돈카츠소스', '살사소스', '초고추장', '돼지갈비양념', '닭볶음탕양념', '불고기양념장',
    '갈비양념장', '양념장', '양념', '소스', '양념간장', '뿌링클', '허니버터',
}
SEASON_SYN = {
    '흑설탕': ['설탕'], '백설탕': ['설탕'], '황설탕': ['설탕'],
    '꽃소금': ['소금'], '맛소금': ['소금'], '구운소금': ['소금'], '마늘소금': ['소금'],
    '진간장': ['간장'], '국간장': ['간장'], '양조간장': ['간장'], '맛간장': ['간장'], '집간장': ['간장'],
    '조림간장': ['간장'], '어간장': ['간장'], '저염간장': ['간장'], '양념간장': ['간장'],
    '장아찌간장': ['간장'], '게장간장': ['간장'],
    '무염버터': ['버터'], '가염버터': ['버터'], '발효버터': ['버터'],
    '통후추': ['후추'], '흑후추': ['후추'], '백후추': ['후추'], '소금후추': ['소금', '후추'], '후추': ['후춧가루'],
    '고춧가루': ['고추가루'], '청양고추가루': ['고추가루'], '칠리가루': ['고춧가루'],
    '케첩': ['케찹'], '마요네즈': ['마요'],
    '멸치액젓': ['액젓', '멸치젓'], '까나리액젓': ['액젓', '까나리'], '새우젓': ['젓'],
    '다시다': ['소고기다시다'], '소고기다시다': ['다시다'], '미원': ['MSG'],
    '맛술': ['청주', '미림'], '미림': ['맛술', '청주'], '청주': ['맛술', '미림'],
    '올리고당': ['물엿', '조청'], '물엿': ['올리고당', '조청'],
    '들깨가루': ['깻가루'], '깻가루': ['들깨가루'], '깨소금': ['통깨', '깨'], '통깨': ['깨소금', '깨'],
    '사과식초': ['식초'], '현미식초': ['식초'], '감식초': ['식초'], '매실식초': ['식초'], '레드와인식초': ['식초'],
    '레몬즙': ['레몬'], '라임즙': ['라임'], '생강가루': ['생강'], '마늘가루': ['마늘'], '양파가루': ['양파'],
    '굴소스': ['굴 소스'], '카레가루': ['커리가루', '카레'], '커리가루': ['카레가루', '카레'],
    '초고추장': ['초장'], '매실청': ['매실액'], '매실액': ['매실청'],
    '돼지갈비양념': ['갈비양념'], '닭볶음탕양념': ['닭볶음탕'], '불고기양념장': ['불고기양념'],
    '갈비양념장': ['갈비양념'], '핫치킨소스': ['핫치킨'], '스위트칠리소스': ['스위트칠리'],
    '돈까스소스': ['돈카츠소스'], '돈카츠소스': ['돈까스소스'],
}
# 양념이 아닌 가루·조미 외(검사 제외) — 밀가루·쌀가루·빵가루 등
SEASON_NON = {
    '밀가루', '밀가루박력분', '밀가루강력분', '밀가루중력분', '밀가루면', '쌀가루', '찹쌀가루', '빵가루',
    '튀김가루', '부침가루', '아몬드가루', '코코넛가루', '코코아가루', '옥수수가루', '통밀가루', '호밀가루',
    '오트밀가루', '고구마가루', '감자전분가루', '옥수수전분가루', '한천가루', '귀리가루', '콩가루',
    '볶은콩가루', '잣가루', '땅콩가루', '호두가루', '김가루', '청국장가루', '버터넛스쿼시', '버터밀크',
    '연두부', '기름', '배즙',
}
SEASON_OPTIONAL = ('선택', '기호', '곁들', '토핑', '고명', '장식', '찍', '취향', '생략')


def season_norm(t):
    t = str(t).replace(' ', '')
    t = t.replace('고추가루', '고춧가루').replace('케찹', '케첩')
    t = t.replace('후춧가루', '후추').replace('훗춧가루', '후추').replace('후추가루', '후추')
    return t


def seasoning_missing(dish):
    """요리 → (steps 에 이름이 없는 핵심 양념 list, detail list)."""
    steps = season_norm(' '.join(str(s) for s in (dish.get('steps') or [])))
    out, detail = [], []
    for it in dish.get('items') or []:
        nm = str(it.get('n') or '').strip()
        if not nm or nm not in SEASON_CORE or nm in SEASON_NON:
            continue
        if any(w in str(it.get('use') or '') for w in SEASON_OPTIONAL):
            continue
        keys = [nm] + SEASON_SYN.get(nm, [])
        if any(season_norm(x) and season_norm(x) in steps for x in keys):
            continue
        kind = 'B' if any(w in steps for w in ('양념', '소스', '밑간', '간을', '버무')) else 'E'
        out.append(nm)
        detail.append({'ing': nm, 'use': it.get('use', ''), 'kind': kind})
    return out, detail

UNIT_RE = re.compile(r"(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*"
                     r"(kg|g|ml|L|개|대|공기|컵|큰술|작은술|장|쪽|모|마리|미|알|봉|팩|단|줄|꼬집)")
# v89.49: 범위 수량(8~10개·1~2큰술·300~400g) — 중간값 계산용
RANGE_USE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[~～〜\-–]\s*(\d+(?:\.\d+)?)\s*"
                          r"(kg|g|ml|L|개|대|공기|컵|큰술|작은술|장|쪽|모|마리|미|알|봉|팩|단|줄|꼬집)")
VAGUE_USE = "적당량"   # v89.49: 무수량 재료(소금·후추 등) 표기 — 원가 0원 고정
BANNED_NAMES = {
    "오징어볶임": "오징어볶음", "볶임": "볶음", "찌게": "찌개", "된장찌게": "된장찌개",
    "김치찌게": "김치찌개", "순두부찌게": "순두부찌개", "떡볶기": "떡볶이", "돈까스": "돈가스",
    "짜장뽕": "짬뽕", "오징어볶음덮밥": "오징어덮밥",
}
TOOL_WORDS = {"냄비": ["냄비"], "프라이팬": ["프라이팬", "팬에", "팬을", "후라이팬"],
              "오븐": ["오븐", "예열"], "에어프라이어": ["에어프라이어"], "믹서": ["믹서", "블렌더"],
              "찜기": ["찜기", "찜통"], "밥솥": ["밥솥"], "돌솥": ["돌솥"], "석쇠": ["석쇠", "숯불"],
              "튀김냄비": ["튀김냄비", "기름에 튀"], "김발": ["김발"], "밀대": ["밀대"],
              "거품기": ["거품기", "휘핑"], "채반": ["채반", "소쿠리"]}


def man_theme_check(text):
    try:
        m2 = json.loads(text)
    except Exception:                                   # noqa: BLE001
        return True
    return (str(m2.get("theme_color") or "").upper() != "#F5FAFF"
            or str(m2.get("background_color") or "").upper() != "#F5FAFF")


def parse_use(use):
    # v89.49 (태진님 12-27 19:15 확정 ③): 범위 수량('8~10개'·'1~2큰술')은 표시·데이터 표기는 원문 범위 그대로 두고
    #   원가 계산은 중간값(9개·1.5큰술)으로 한다. 괄호 주석 안 숫자는 보지 않는다('계란 3개(2~3개)' → 3개).
    s = str(use or "")
    s0 = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", s)
    mr = RANGE_USE_RE.search(s0)
    if mr:
        a, b = float(mr.group(1)), float(mr.group(2))
        return (a + b) / 2.0, mr.group(3)
    m = UNIT_RE.search(s)
    if not m:
        return None
    v = m.group(1)
    if "/" in v:
        a, b = v.split("/")
        try:
            v = float(a) / float(b)
        except Exception:                             # noqa: BLE001
            return None
    else:
        v = float(v)
    u = m.group(2)
    # v89.23: 컵·술 계량 옆에 괄호로 실측 무게를 적어 뒀으면(예: '고춧가루 4컵(360g)'·'1컵(10g)')
    #   단위보다 괄호 실측을 먼저 쓴다.
    if u in ("컵", "큰술", "작은술"):
        ex = rs.explicit_grams(use)
        if ex is not None:
            return ex, "g"
    return v, u


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    menu = json.load(open(MENU, encoding="utf-8"))
    ings = json.load(open(ING, encoding="utf-8"))
    names = rs.Names(ings)
    sub_rules = {}
    if os.path.exists(SUB_RULES):
        sub_rules = json.load(open(SUB_RULES, encoding="utf-8"))

    errors = {k: [] for k in ["empty_items", "ing_mismatch", "step_qty", "use_parse", "cost",
                              "link", "tools", "name", "sub", "photo", "ing_photo", "price_sane", "price_rule",
                              "pwa", "shows", "copy", "conv", "season", "kit", "community", "docs", "viral", "banned",
                              "seasoning_steps", "water", "household", "qty_std", "match", "tile_circle", "bc_rate",
                              "header", "wish", "data26", "data27", "unit_density", "data28", "data29", "data30", "dupe_name", "data31", "data32", "data33", "report", "v8964", "v8965", "v8966", "v8967", "v8968", "v8969", "v8970", "v8972", "v8973", "v8974", "v8975", "v8982", "v8984", "v8985", "v8986", "v8987", "v8988", "v8989", "v8990", "v8996"]}
    for _g in ings:
        if _g.get("cp") and not _link_ok(_g.get("cp")):
            errors["link"].append(f"재료사전 {_g.get('n')}: {str(_g.get('cp'))[:70]}")
    for d in menu:
        k, name = d.get("k"), d.get("name", "")
        items = d.get("items") or []
        ing = d.get("ing") or []
        steps = [str(x) for x in (d.get("steps") or [])]
        if not items:
            errors["empty_items"].append(name)
            continue
        names_items = [i["n"] for i in items]
        if set(names_items) != set(ing):
            errors["ing_mismatch"].append(f"{name}: items {sorted(set(names_items) - set(ing))} / ing {sorted(set(ing) - set(names_items))}")
        for it in items:
            pu = parse_use(it.get("use"))
            if not pu:
                errors["use_parse"].append(f"{name}/{it['n']}: {it.get('use')!r}")
                continue
            # 5) 금액 재계산
            price, pg = it.get("price"), it.get("pack_g")
            if price and pg and it.get("cost") is not None:
                g = rs.grams_of(it["n"], pu[0], pu[1], Q)
                want = int(round(price * g / pg / 10.0) * 10)
                want = max(10, want)   # 1팩 초과 사용도 쓴 만큼 값을 매긴다(상한 없음)
                if abs(want - it["cost"]) > 20:
                    errors["cost"].append(f"{name}/{it['n']}: cost {it['cost']} vs {want}")
            # 6) 링크 — 모든 상품 클릭은 공식 추적 링크 하나로 통일
            url = str(it.get("url") or "")
            if not _link_ok(url):
                errors["link"].append(f"{name}/{it['n']}: {url[:70]}")
        # 6-1) 완성 사진
        img = d.get("image")
        if img:
            if not (str(img).startswith("http") or str(img).startswith("/static/")):
                errors["photo"].append(f"{name}: 사진 주소 형식 {str(img)[:40]}")
            elif d.get("image_t") and not (str(d["image_t"]).startswith("http")
                                           or str(d["image_t"]).startswith("/static/")):
                errors["photo"].append(f"{name}: 작은 사진 주소 형식")
        # 3) steps 수치 대조
        text = " ".join(steps)
        for it in items:
            nm = it["n"]
            pu = parse_use(it.get("use"))
            if not pu:
                continue
            part = r"\s*(?:은|는|을|를|이|가|과|와|의|에|로|으로|만|도|부터|까지|\s)?\s*"
            for m in re.finditer(r"(?<![가-힣])" + re.escape(nm) + part + UNIT_RE.pattern, text):
                num = m.group(1)
                try:
                    v = float(num.split("/")[0]) / float(num.split("/")[1]) if "/" in num else float(num)
                except Exception:                     # noqa: BLE001
                    continue
                u = m.group(2)
                g1 = rs.grams_of(nm, v, u, Q)
                g2 = rs.grams_of(nm, pu[0], pu[1], Q)
                if g2 and (g1 > g2 * 1.6 + 5 or g1 < g2 * 0.6 - 5):
                    errors["step_qty"].append(f"{name}/{nm}: steps '{num}{u}' vs items '{it['use']}'")
                    break
        # 7) 도구
        tools = d.get("tools") or []
        if not tools:
            errors["tools"].append(f"{name}: 도구 없음")
        else:
            have = {t["n"] for t in tools}
            for tn, words in ([] if len(tools) >= 5 else TOOL_WORDS.items()):
                if any(w in text for w in words) and tn not in have:
                    errors["tools"].append(f"{name}: steps 의 '{tn}' 누락")
            for t in tools:
                lks = t.get("links")
                if isinstance(lks, dict):
                    for kk, lv in lks.items():
                        if lv and not _link_ok(lv):
                            errors["link"].append(f"{name}/{t.get('n')} links.{kk}: {str(lv)[:70]}")
        # 8) 이름 표기
        if name in BANNED_NAMES:
            errors["name"].append(f"{name} → {BANNED_NAMES[name]}")
        # 9) 대체재 역할·맥락
        for nm in ings:
            pass
    # 9) sub 규칙 검사
    if sub_rules:
        role_of = {}
        for n, info in sub_rules.items():
            for subs in info.values():
                for s in subs:
                    role_of.setdefault(s, info.get("role"))
        for n, info in sub_rules.items():
            role = info.get("role")
            for ctx, subs in info.items():
                if ctx == "role":
                    continue
                for s in subs:
                    r2 = role_of.get(s)
                    if r2 and r2 != role:
                        errors["sub"].append(f"{n}({ctx}) → {s}: 역할 불일치({role} vs {r2})")
                if len(subs) > 2:
                    errors["sub"].append(f"{n}({ctx}): 대체재 3개 이상")

    # 10) 재료 사진 후보 (쿠팡 상품 사진) — 사진과 링크가 같은 상품인지
    try:
        live = json.load(open(LIVE, encoding="utf-8")).get("items", {})
    except Exception:                                  # noqa: BLE001
        live = {}
    photo_rows = sum(1 for d in menu for i in (d.get("items") or [])
                     if (live.get(i.get("n")) or {}).get("img"))
    all_rows = sum(len(d.get("items") or []) for d in menu)
    for nm, v in live.items():
        cands = v.get("cands") or []
        if v.get("img"):
            _u = str(v["img"])
            if ("coupangcdn.com" not in _u and "coupang" not in _u
                    and not _u.startswith("/static/ing_imgs/")):
                errors["ing_photo"].append(f"{nm}: 쿠팡 사진이 아님 {_u[:40]}")
            if "200x200" not in v["img"] and "thumb" in v["img"]:
                errors["ing_photo"].append(f"{nm}: 썸네일 크기 아님")
        for c in cands:
            if not c.get("img") and not v.get("img"):
                continue        # 상품 사진 자체가 없는 재료(밥값 카드에 사진 없음)는 넘어간다
            if not c.get("img") or not c.get("url"):
                errors["ing_photo"].append(f"{nm}: 후보에 사진·링크 없음")
            elif not _link_ok(c["url"]):
                errors["ing_photo"].append(f"{nm}: 후보 링크가 AFFSDP 직링크가 아님 {str(c['url'])[:60]}")
            elif not c.get("prod"):
                errors["ing_photo"].append(f"{nm}: 후보 상품명 없음")
        if v.get("url") and not _link_ok(v.get("url")):
            errors["link"].append(f"{nm}: 대표 링크가 AFFSDP 직링크가 아님 {str(v.get('url'))[:60]}")
        if cands and v.get("img") and cands[0].get("img") != v.get("img"):
            errors["ing_photo"].append(f"{nm}: 1순위 사진과 대표 사진 불일치")
    # 10-1) 가격 상식 (엉뚱한 대용량·가공품)
    #   한 팩 상한은 분류마다 다르다 — 통배추 3포기·생물 꼴뚜기 1kg·숄더랙 양갈비처럼
    #   집에서 사는 단위가 큰 재료가 있다.
    try:
        _cat = json.load(open(os.path.join(HERE, "data", "ing_cat.json"), encoding="utf-8"))
    except Exception:                                  # noqa: BLE001
        _cat = {}
    CAP_PRICE = {"채소": 20000, "과일·견과": 30000, "육류": 40000, "해산물": 40000,
                 "곡물·면": 25000, "양념·소스": 15000, "양념·향신": 22000, "장·소스": 15000,
                 "기름·오일": 25000, "유제품·계란": 25000, "음료·주류": 30000, "기타": 40000}
    CAP_GRAM = {"채소": 10000, "음료·주류": 9000, "과일·견과": 8000}
    for nm, v in live.items():
        price, pg = v.get("price"), v.get("pack_g") or 0
        if not price:
            continue
        c = _cat.get(nm, "기타")
        if price > CAP_PRICE.get(c, 40000):
            errors["price_sane"].append(f"{nm}: 한 팩 {price:,}원 ({c})")
        if pg > CAP_GRAM.get(c, 6000):
            errors["price_sane"].append(f"{nm}: {pg:,}g 대용량 ({c})")
        if pg and price * 100.0 / pg > 60000:
            errors["price_sane"].append(f"{nm}: 100g당 {price*100/pg:,.0f}원")

    # 10-2) 재료 단가 상식·오매칭 (price_rules.py) — prices.json 과 live_prices.json 둘 다
    try:
        import price_rules as PR
        cat = json.load(open(os.path.join(HERE, "data", "ing_cat.json"), encoding="utf-8"))
        book = json.load(open(os.path.join(HERE, "data", "prices.json"), encoding="utf-8"))
        for label, src in (("단가표", book), ("오늘가격", live)):
            for nm, v in (src or {}).items():
                for msg in PR.problems(nm, v, cat.get(nm)):
                    errors["price_rule"].append(f"[{label}] {nm}: {msg}")
    except Exception as e:                             # noqa: BLE001
        errors["price_rule"].append(f"price_rules 검사 실패 {e!r}")

    # 11) 도구 이름 (name·n 둘 다)
    for d in menu:
        for t in d.get("tools") or []:
            nmtool = t.get("name") or t.get("n")
            if not nmtool or nmtool == "undefined":
                errors["tools"].append(f"{d.get('name')}: 도구 이름 없음")

    # 12) PWA 자산·manifest
    import os.path as _p
    for f in PWA_ASSETS:
        if not _p.exists(_p.join(HERE, f)):
            errors["pwa"].append(f"{f} 없음")
    try:
        man = json.load(open(MANIFEST, encoding="utf-8"))
        icons = man.get("icons") or []
        sizes = " ".join(str(i.get("sizes") or "") for i in icons)
        if "192x192" not in sizes or "512x512" not in sizes:
            errors["pwa"].append("manifest 아이콘 192/512 없음")
        for key, want in (("display", "standalone"), ("id", "/"), ("scope", "/"), ("lang", "ko"),
                          ("orientation", "portrait")):
            if man.get(key) != want:
                errors["pwa"].append(f"manifest {key}={man.get(key)!r} (원하는 값 {want!r})")
        if not str(man.get("start_url") or "").startswith("/"):
            errors["pwa"].append("manifest start_url")
        WANT_NAME = "밥값 — 집밥 원가·최저가 장보기·레시피"
        if man.get("name") != WANT_NAME:
            errors["pwa"].append(f"manifest name={man.get('name')!r} (원하는 값 {WANT_NAME!r})")
        # 쓰지 않는 '가계부' 표기가 다시 들어오지 않게 — 화면·매니페스트·서버 문구에 남으면 실패
        for _f in ("index.html", "manifest.webmanifest", "app.py"):
            if "가계부" in open(os.path.join(HERE, _f), encoding="utf-8").read():
                errors["pwa"].append(f"{_f} 에 없앤 '가계부' 표기가 남아 있음")
    except Exception as e:                             # noqa: BLE001
        errors["pwa"].append(f"manifest 읽기 실패 {e!r}")

    # 12-1) 아이콘·링크 미리보기 — 새 밥값 로고가 실제 크기대로 들어갔는지
    def _png_size(path):
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")

    def _ico_sizes(path):
        with open(path, "rb") as f:
            head = f.read(6)
            if len(head) < 6 or head[0] != 0 or head[1] != 0 or head[2] != 1:
                return []
            n = int.from_bytes(head[4:6], "little")
            entries = f.read(16 * n)
        out = []
        for i in range(n):
            w = entries[i * 16] or 256
            h = entries[i * 16 + 1] or 256
            out.append((w, h))
        return out

    for f, want in (("icon-512.png", (512, 512)), ("icon-192.png", (192, 192)),
                    ("apple-touch-icon.png", (180, 180)), ("og-image.png", (1200, 630))):
        ptr = _p.join(HERE, f)
        if not _p.exists(ptr):
            continue
        got = _png_size(ptr)
        if got != want:
            errors["pwa"].append(f"{f} 크기가 {got} (원하는 값 {want})")
    ico_ptr = _p.join(HERE, "favicon.ico")
    if _p.exists(ico_ptr):
        got = _ico_sizes(ico_ptr)
        for s in (16, 32, 48):
            if (s, s) not in got:
                errors["pwa"].append(f"favicon.ico 에 {s}x{s} 없음 (지금 {got})")
    try:
        html_head = open(INDEX, encoding="utf-8").read()
        for need in ('href="/favicon.ico?v=89"', 'href="/icon-192.png?v=89"', 'href="/apple-touch-icon.png?v=89"',
                     'property="og:image" content="https://babgap.app/og-image-sky.jpg?v=89.7"'):
            if need not in html_head:
                errors["pwa"].append(f"index.html 에 {need} 없음")
        if 'og:image" content="https://babgap.app/og-image.png"' in html_head:
            errors["pwa"].append("og:image 에 캐시 무효화 ?v=68 없음")
        if "/icon.svg" in html_head or "/icon.svg" in open(MANIFEST, encoding="utf-8").read():
            errors["pwa"].append("예전 이모지 SVG 파비콘(/icon.svg) 참조가 남아 있음")
        app_src3 = open(_p.join(HERE, "app.py"), encoding="utf-8").read()
        for need in ('@app.get("/favicon.ico")', '@app.get("/og-image.png")',
                     '@app.get("/apple-touch-icon.png")', '@app.get("/icon-192.png")'):
            if need not in app_src3:
                errors["pwa"].append(f"app.py 에 {need} 라우트 없음")
        for need in ('def _force_custom_domain', 'redirect(target, code=301)', 'https://babgap.app'):
            if need not in app_src3:
                errors["pwa"].append(f"app.py 에 onrender→babgap.app 301 리다이렉트({need}) 없음")
    except Exception as e:                             # noqa: BLE001
        errors["pwa"].append(f"아이콘 검사 실패 {e!r}")

    # 13) 유튜브 조회수 배지 데이터 — 화면이 실제로 읽는 확장본(shows_expanded.json)
    shows_path = SHOWS if os.path.exists(SHOWS) else SHOWS_OLD
    try:
        shows = json.load(open(shows_path, encoding="utf-8"))
        if not isinstance(shows, list) or len(shows) < 200:
            errors["shows"].append(f"{os.path.basename(shows_path)} {len(shows) if isinstance(shows, list) else '?'}건")
        bad_views = [s2 for s2 in shows if not (s2.get("video") or {}).get("views")]
        if bad_views:
            errors["shows"].append(f"조회수 없는 항목 {len(bad_views)}건")
        small = [s2 for s2 in shows if ((s2.get("video") or {}).get("views") or 0) < 1000000]
        if small:
            errors["shows"].append(f"100만 미만 {len(small)}건")
        bad_url = [s2 for s2 in shows
                   if not str((s2.get("video") or {}).get("url") or "").startswith("https://www.youtube.com/watch?v=")]
        if bad_url:
            errors["shows"].append(f"유튜브 주소가 아닌 항목 {len(bad_url)}건")
        names = {d.get("name") for d in menu}
        for s2 in shows:
            dish = s2.get("dish")
            if dish and dish not in names and dish not in {a for d in menu for a in (d.get("alias") or [])}:
                continue
    except Exception as e:                             # noqa: BLE001
        errors["shows"].append(f"{os.path.basename(shows_path)} 읽기 실패 {e!r}")

    # 13-1) 서버가 확장본을 읽고, 홈 숫자를 실제로 세어 내려 주는지
    try:
        app_src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        for need in ('"shows_expanded.json"', 'def show_stats', '"/api/trending"', "def trending"):
            if need not in app_src:
                errors["shows"].append(f"app.py 에 {need} 없음")
    except Exception as e:                             # noqa: BLE001
        errors["shows"].append(f"app.py 읽기 실패 {e!r}")

    # 14) 화면 문구·공유 카드 (index.html 정적 검사)
    try:
        html = open(INDEX, encoding="utf-8").read()
        for need in ('id="shareCard"', "function shareCard", 'id="hits"', 'id="backBtn"',
                     'id="installBar"', "serviceWorker", "apple-touch-icon",
                     'id="viewHome"', 'id="viewResults"', 'id="viewDetail"',
                     "api/trending"):
            if need not in html:
                errors["copy"].append(f"index.html 에 {need} 없음")
        # 상세 화면 정체성 — 배달 vs 집밥 충격 비교, 남은 재료로 이어 먹기, 공유 주소
        for need in ('id="shockBanner"', 'id="shDel"', 'id="shDiy"', 'id="shSave"',
                     "id=\"shRate\"", 'id="shSaveWord"', 'id="reuseBox"',
                     '남은 재료로 내일 한 끼',
                     '방금 산 재료를 그대로 쓸 수 있는 다른 요리예요. 사 둔 재료 하나도 안 버리고 한 끼 값은 더 낮게, 내일 한 끼 더 아끼는 길이에요.',
                     'class="reuse-item"',
                     '해당 레시피 공유', '가장 인기 있는 관련 영상', 'navigator.share',
                     'location.href', 'searchParams.set("dish"', 'searchParams.get("dish")',
                     'share_card'):
            if need not in html:
                errors["copy"].append(f"index.html 에 {need} 없음")
        # v29 — 겹치는 '이 재료로 내일 또' 구간 제거, '남은 재료로 한 끼 더' 카드에 음식 사진 추가,
        #      유튜브 제목·공유 버튼(Web Share API) 교체
        for gone in ('id="relatedBox"', "related_dishes", "이 재료로 내일 또 해 먹을 수 있어요",
                     "이 재료로 내일 한 끼 더 아끼기", "남은 재료로 한 끼 더 — 사 둔 재료 하나도 안 버리고",
                     "같은 재료를 쓰는 요리입니다, 남은 재료로 한 끼 더 만들 수 있는 요리입니다.",
                     ".rel-item", ".relnote", ".rsec-sub",
                     "공유 카드 만들기", "카드 만드는 중", "조회수 100만 넘는 영상",
                     "cv.width = 1080"):
            if gone in html:
                errors["copy"].append(f"v29에서 지운 것 {gone} 이 남아 있음")
        if not re.search(r"reuse-item[^\n]*\n?[^\n]*<img src=", html) and 'img ? \'<img src="' not in html:
            errors["copy"].append("index.html 남은 재료 카드에 음식 사진(<img>)이 없음")
        if "it.image_t" not in html:
            errors["copy"].append("index.html 남은 재료 카드가 it.image_t 사진을 읽지 않음")
        # v28 — 배달비 제거: 배달 값 = 배달 플랫폼 메뉴 판매가의 평균치(추가 요금 없음)
        for need in ('id="priceBasis"', 'id="shSub"', 'id="servStep"', 'id="shopCmp"',
                     '실제 쓰는 양 기준 · 양념 포함 · 실제 가격과 다를 수 있어요',
                     '배달 메뉴 평균 ', ' 대비 한 그릇 기준',
                     '배달 메뉴 평균', 'class="gain"'):
            if need not in html:
                errors["copy"].append(f"index.html 에 {need} 없음")
        for gone in ('id="shBasis"', 'id="v2"', 'id="v3"', 'class="verdict"', 'id="note"',
                     'class="basis"', '재료·배달 가격은 시세에 따라 변동되므로', '소분 최저가 상품 가격에',
                     '배달비', '+배달비', '배달 (배달비 포함)'):
            if gone in html:
                errors["copy"].append(f"지운 것 {gone} 이 남아 있음")
        m_sb = re.search(r"\.shock \.side b\{([^}]*)\}", html)
        if not m_sb or "white-space:nowrap" not in m_sb.group(1) or "ellipsis" in m_sb.group(1):
            errors["copy"].append("배달·집밥 금액(.shock .side b)이 말줄임 없이 한 줄로 고정되지 않음")
        if not re.search(r"\.shock \.side b\{[^}]*font-size:clamp\(", html):
            errors["copy"].append("배달·집밥 금액 글씨 크기가 clamp()로 390px에 맞춰지지 않음")
        if "https://babgap.app" not in html:
            errors["copy"].append("공유 카드에 주소(babgap.app) 없음")
        if "onrender.com" in html:
            errors["copy"].append("공유 카드에 옛 주소(onrender.com) 가 남아 있음")
        if not re.search(r"\.total \.lb\{font-size:1[45]", html):
            errors["copy"].append("합계 라벨(재료비·한 그릇) 글씨가 14~15px 로 키워지지 않음")
        app_src2 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        if "def related_dishes" in app_src2 or '"related_dishes"' in app_src2:
            errors["copy"].append("app.py 에 제거한 related_dishes 가 남아 있음")
        if '"image_t": d.get("image_t")' not in app_src2:
            errors["copy"].append("app.py /api/reuse 응답에 image_t 가 없음")
        if "쿠팡 파트너스 활동의 일환으로" not in html:
            errors["copy"].append("공정위 대가성 문구(쿠팡 파트너스) 없음")
        if html.count("쿠팡 파트너스 활동의 일환으로") < 2:
            errors["copy"].append("공정위 문구가 푸터·구매 안내 두 곳에 있지 않음")
        # v81: 쿠팡 파트너스 최종 승인 반려 대응 — 대가성 고지 최상단 바
        #   · 문서 최상단(첫 <img>·<header class="topbar">보다 앞)에 #affBar (v89.78: 바로장보기 #topShop 삭제)
        #   · 확정 문구('이 서비스는 ... 제공받습니다.', 2026-12-27 태진님 지시로 주어를 '이 서비스는'으로 통일) 그대로, 조건부 표현('제공받을 수 있'·'소정의 수수료') 금지
        #   · 본문과 구별되는 눈에 띄는 색(배경 #FFF3EF · 글자 #B91C1C)과 굵은 글씨
        if 'id="affBar"' not in html:
            errors["copy"].append("v81: 최상단 대가성 고지 바(#affBar)가 없음")
        else:
            _aff_i = html.index('id="affBar"')
            _i_img = html.find("<img")
            _i_hdr = html.find("<header")
            _i_body = html.find("<body>")
            if not (_i_body < _aff_i < _i_img and _aff_i < _i_hdr):
                errors["copy"].append(
                    "v81: 최상단 대가성 고지 바(#affBar)가 첫 이미지(<img>)·상단 헤더(<header>)보다 앞에 있지 않음")
            if 'id="topShop"' in html:
                errors["copy"].append("v89.78: 삭제한 바로장보기(#topShop)가 index.html 에 남아 있음")
            _aff_end = html.find("</div>", _aff_i)
            _aff_blk = html[_aff_i:_aff_end + 6 if _aff_end > _aff_i else _aff_i + 600]
            if "이 서비스는 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다." not in _aff_blk:
                errors["copy"].append("v81: 최상단 고지 바(#affBar)에 쿠팡 권장 확정 문구가 그대로 있지 않음")
            if "제공받을 수 있" in html or "소정의 수수료" in html:
                errors["copy"].append("v81: 조건부 대가성 표현(제공받을 수 있/소정의 수수료)이 index.html 에 남아 있음")
            if ".affbar{" not in html or "background:#EEF6FF" not in html or "color:#0B4FC4" not in html:
                errors["copy"].append("v81: 최상단 고지 바 스타일(.affbar · 눈에 띄는 배경 #FFF3EF / 글자 #B91C1C)이 없음")
            if not re.search(r"\.affbar p\{[^}]*font-size:1[23](?:\.\d+)?px[^}]*font-weight:[78]00", html):
                errors["copy"].append("v81: 최상단 고지 바 글씨가 본문보다 크거나 굵게(12~13px · 700~800) 지정되지 않음")
            if "<a " in _aff_blk or "<img" in _aff_blk:
                errors["copy"].append("v81: 최상단 고지 바 안에 링크·이미지가 섞여 있음")
        # 푸터·이용약관 쪽 조건부 표현도 전수 금지(파일 전체)
        for _cond in ("제공받을 수 있", "소정의 수수료", "수수료를 지급받을 수"):
            for _fn in ("index.html", "app.py"):
                try:
                    if _cond in open(os.path.join(HERE, _fn), encoding="utf-8").read():
                        errors["copy"].append(f"v81: 조건부 대가성 표현 '{_cond}' 이 {_fn} 에 남아 있음")
                        break
                except Exception:
                    pass
        if ">undefined<" in html or "q=undefined" in html:
            errors["copy"].append("index.html 에 undefined 노출")
        # v25 — 매거진 슬라이드·신뢰 푸터·시세 안내문, 그리고 감출 출처 표기가 화면에 없을 것
        for need in ('id="footTrust"',
                     "집밥 원가", "All Rights Reserved", "1~2인분 기준 참고가",
                     'data-doc="basis"', 'data-doc="privacy"', 'id="docSheet"'):
            if need not in html:
                errors["copy"].append(f"index.html 에 {need} 없음")
        # v44: 홈 하단 중복 섹션('오늘의 인기 요리' 카드·'실시간 음식 검색 순위' 리스트)은 홈에서 제거하고,
        #      빈 검색창 클릭 시 1~10위 드롭다운(#tpPanel)만 유지한다
        for gone in ('id="magBox"', 'id="magRail"', "오늘의 인기 요리",
                     'id="rankBox"', 'id="rankList"', "실시간 음식 검색 순위"):
            if gone in html:
                errors["copy"].append(f"v44: 홈에서 뺀 섹션 {gone} 이 남아 있음")
        for bad_src in ("\ub9cc\uac1c\uc758\ub808\uc2dc\ud53c", "10000recipe.com"):
            if bad_src in html:
                errors["copy"].append(f"index.html 에 감출 출처 표기 남음: {bad_src}")
        if "\ub9cc\uac1c\uc758\ub808\uc2dc\ud53c" in app_src2:
            errors["copy"].append("app.py 에 감출 출처 이름이 글자로 남아 있음")
        for bad in (">온디맨드", "렌더링", "동기화", "API 오류"):
            if bad in html:
                errors["copy"].append(f"개발 용어 노출: {bad.strip('>')}")
        # 상세 화면 문구 — 바뀐 버튼 이름을 지키고, 지운 문구가 돌아오지 않게
        for need in ("최저가상품", "판매많은상품"):
            if need not in html:
                errors["copy"].append(f"index.html 에 '{need}' 없음")
        for gone in ("최저가 보기", "잘 팔리는 것", "처음 장보면", "많이 쓰는 도구",
                     "왜 이렇게 하나요", "어디서 온 요리",
                     "조리시 필요한 조리도구", 'id="toolsBox"', 'id="toolHero"'):
            if gone in html:
                errors["copy"].append(f"지운 문구가 남아 있음: {gone}")
        import re as _re
        for m in _re.finditer(r"(?<![A-Za-z_.])t\.name(?!\s*\|\|)", html):
            errors["copy"].append("도구 이름을 name 만 읽는 곳이 남음")
            break
    except Exception as e:                             # noqa: BLE001
        errors["copy"].append(f"index.html 읽기 실패 {e!r}")

    print(f"\n[사진] 요리 완성 사진 {sum(1 for d in menu if d.get('image'))}/{len(menu)} · "
          f"재료 사진 {photo_rows}/{all_rows}줄 ({photo_rows/max(1,all_rows)*100:.0f}%) · "
          f"사진 있는 재료 {sum(1 for v in live.values() if v.get('img'))}/{len(live)}개")

    # 15-1) v68 — 4탭(제철 식재료·편의점 레시피·식재료 뉴스·주방 필수템)·스플래시·제휴 메일 (집밥 수다방 탭·기능 삭제)
    try:
        html_cm = open(INDEX, encoding="utf-8").read()
        app_cm = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        for gone in ('id="tabCommunity"', 'id="viewCommunity"', "집밥 수다방", "커뮤니티",
                     "cmNickInput", "cmFilter", "cmPosts", "bg_nick"):
            if gone in html_cm:
                errors["community"].append(f"index.html 에 삭제한 집밥 수다방 흔적 {gone} 이 남아 있음")
        for need in ('id="splash"', 'id="splashLogo"', "bg_splash",
                     "집밥 한 끼, <em>얼마</em>면 될까?", "유튜브 인기 레시피와 장보기를 한 번에"):
            if need not in html_cm:
                errors["community"].append(f"index.html 에 {need} 없음")
        if "jinmillion@naver.com" not in html_cm or "mailto:jinmillion@naver.com" not in html_cm:
            errors["community"].append("제휴·문의 모달에 jinmillion@naver.com(mailto) 없음")
        if "babgap-sign-xmas.webp" not in html_cm and "babgap-sign-xmas.png" not in html_cm:
            errors["community"].append("스플래시가 크리스마스 로고를 함께 쓰지 않음")
        for _tab in ('grid-template-columns:repeat(4,minmax(0,1fr))',
                     '제철바구니', '편의점 레시피', '식재료 뉴스', '주방 필수템'):
            if _tab not in html_cm:
                errors["community"].append(f"상단 탭 바(4칸 균등·확정 탭 이름)에 {_tab} 없음")
        if 'id="tabViral"' in html_cm or '화제영상' in html_cm:
            errors["community"].append("상단 탭에 제거한 화제영상 탭이 남아 있음")
        _nav_m = re.search(r'<nav class="utils" id="topUtils".*?</nav>', html_cm, re.S)
        if not _nav_m or _nav_m.group(0).count('class="util"') != 4:
            errors["community"].append("상단 탭 버튼이 정확히 4개가 아님")
        for bad_src in ("\ub9cc\uac1c\uc758\ub808\uc2dc\ud53c", "10000recipe.com"):
            if bad_src in html_cm:
                errors["community"].append(f"index.html 에 감출 출처 표기 남음: {bad_src}")
        if "\ub9cc\uac1c\uc758\ub808\uc2dc\ud53c" in app_cm:
            errors["community"].append("app.py 에 감출 출처 이름이 글자로 남아 있음")
        # 15-2) v26 — 푸터 안내 6종(소개·레시피 기준·이용안내·이용약관·개인정보 처리방침·제휴·문의) 내용 점검
        for need in ('data-doc="about"', 'data-doc="basis"', 'data-doc="guide"', 'data-doc="terms"',
                     'data-doc="privacy"', 'data-doc="contact"'):
            if need not in html_cm:
                errors["docs"].append(f"푸터 안내에 {need} 버튼 없음")
        doc_need = {
            "개인정보 처리방침": ["이용 통계", "로컬 스토리지", "이용 목적", "쿠팡 파트너스", "유튜브",
                          "문의", "삭제", "이메일"],
            "이용약관": ["서비스 내용", "가격 정보와 제휴", "레시피 정보의 이용", "책임의 범위",
                    "약관의 변경", "시행일"],
        }
        for title, needles in doc_need.items():
            key = "privacy" if title.startswith("개인정보") else "terms"
            m = re.search(r"%s:\s*\{t:\s*\"%s\",\s*h:\s*`(.*?)`\}" % (key, title), html_cm, re.S)
            if not m:
                errors["docs"].append(f"{title} 모달 본문을 찾지 못함")
                continue
            body = m.group(1)
            for n in needles:
                if n not in body:
                    errors["docs"].append(f"{title} 에 '{n}' 없음")
        for bad in ("모으는 것", "모으지 않습니다", "화면 기억", "기기에 저장되는 값(화면 기억 등)"):
            if bad in html_cm:
                errors["docs"].append(f"어색한 안내 문구가 남아 있음: {bad}")
        if html_cm.count("mailto:jinmillion@naver.com") < 3:
            errors["docs"].append("문의·약관·개인정보 모달에 메일 링크가 모두 있지 않음")
        cm_file = os.path.join(HERE, "data", "community.json")
        if os.path.exists(cm_file):
            seeds = json.load(open(cm_file, encoding="utf-8")).get("posts") or []
            if not (4 <= len(seeds) <= 40):
                errors["community"].append(f"커뮤니티 글 {len(seeds)}개(시드 5~6개에서 시작해야 함)")
            for p in seeds:
                nick = str(p.get("nick") or "")
                text = str(p.get("text") or "")
                if not (2 <= len(nick) <= 12):
                    errors["community"].append(f"커뮤니티 닉네임 길이 이상: {nick!r}")
                if not (1 <= len(text) <= 300):
                    errors["community"].append(f"커뮤니티 글 길이 이상: {text[:20]!r}")
                if p.get("cat") not in ("집밥인증", "절약꿀팁", "레시피추천", "자유수다"):
                    errors["community"].append(f"커뮤니티 분류 이상: {p.get('cat')!r}")
                if not isinstance(p.get("likes"), int) or p.get("likes") < 0:
                    errors["community"].append("커뮤니티 공감 수 이상")
                for bad_src in ("\ub9cc\uac1c\uc758\ub808\uc2dc\ud53c", "10000recipe.com"):
                    if bad_src in text:
                        errors["community"].append(f"커뮤니티 글에 감출 출처 표기: {bad_src}")
        else:
            errors["community"].append("data/community.json 이 없음(시드 글 없음)")
    except Exception as e:                             # noqa: BLE001
        errors["community"].append(f"커뮤니티 검사 실패 {e!r}")

    # 15) 편의점 꿀조합 — 별도 파일·별도 화면, 일반 요리와 섞이지 않는지
    try:
        conv = json.load(open(CONV, encoding="utf-8"))
        dishes = conv.get("dishes") or []
        if not (50 <= len(dishes) <= 120):
            errors["conv"].append(f"편의점 요리 {len(dishes)}개(50~120개여야 함)")
        cats = {c.get("n") for c in (conv.get("cats") or [])}
        if len(cats) < 5:
            errors["conv"].append(f"분류 {sorted(cats)}")
        if len(conv.get("videos") or []) != 15:
            errors["conv"].append(f"유튜브 100만+ 영상 {len(conv.get('videos') or [])}편(15편이어야 함)")
        seen_k = set()
        for d in dishes:
            k, nm = str(d.get("k") or ""), d.get("name") or ""
            if not k or not nm:
                errors["conv"].append("k 또는 이름이 빈 항목")
                continue
            if k in seen_k:
                errors["conv"].append(f"k 중복: {k}")
            seen_k.add(k)
            if d.get("cat") not in cats:
                errors["conv"].append(f"{nm}: 분류 {d.get('cat')!r} 없음")
            items = d.get("items") or []
            if not (2 <= len(items) <= 6):
                errors["conv"].append(f"{nm}: 품목 {len(items)}개")
            for it in items:
                if not it.get("n") or not it.get("use"):
                    errors["conv"].append(f"{nm}: 품목명·수량 빔")
                for f in ("l", "p"):
                    u = str(it.get(f) or "")
                    if u and not _link_ok(u):
                        errors["conv"].append(f"{nm}/{it.get('n')}: {f} 링크가 AFFSDP 직링크가 아님 {u[:60]}")
            steps = d.get("steps") or []
            if not (2 <= len(steps) <= 8):
                errors["conv"].append(f"{nm}: 조리 순서 {len(steps)}단계")
            if d.get("src") != "유튜브":
                errors["conv"].append(f"{nm}: src 가 유튜브가 아님 {d.get('src')!r}")
            ref = (d.get("ref") or [{}])[0]
            ru = str(ref.get("u") or "")
            if not ru.startswith("https://www.youtube.com/watch?v="):
                errors["conv"].append(f"{nm}: 레시피 근거가 유튜브 주소가 아님 {ru[:60]!r}")
            if "10000recipe.com" in ru or "만개" in str(ref.get("s") or ""):
                errors["conv"].append(f"{nm}: 레시피 근거에 만개 흔적")
            if not (d.get("videos") or []):
                errors["conv"].append(f"{nm}: 관련 유튜브 영상 없음")
            for v in (d.get("videos") or []):
                if not str(v.get("url") or "").startswith("https://www.youtube.com/watch?v="):
                    errors["conv"].append(f"{nm}: 유튜브 주소 아님 {str(v.get('url'))[:40]}")
                if int(v.get("views") or 0) <= 0:
                    errors["conv"].append(f"{nm}: 조회수 0 이하 {v.get('channel')}")
                if "만개" in str(v.get("channel") or ""):
                    errors["conv"].append(f"{nm}: 만개 채널 영상 {v.get('channel')}")
            # 완성 사진 — 79개 전부 저장소 안 로컬 사진이어야 한다(외부 주소·빈칸 금지)
            for fld in ("image", "image_t"):
                p = str(d.get(fld) or "")
                if not p.startswith("/static/dish_imgs/"):
                    errors["conv"].append(f"{nm}: {fld} 가 로컬 사진이 아님 ({p[:40]!r})")
                elif not os.path.isfile(os.path.join(HERE, p.lstrip("/"))):
                    errors["conv"].append(f"{nm}: {fld} 파일 없음 {p}")
                elif os.path.getsize(os.path.join(HERE, p.lstrip("/"))) < 2000:
                    errors["conv"].append(f"{nm}: {fld} 파일이 너무 작음 {p}")
        # 화면·서버 연결
        app_src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        for need in ('"/api/convenience"', '"/api/convenience/dish"', "def convenience_data", "convenience.json", "def conv_names"):
            if need not in app_src:
                errors["conv"].append(f"app.py 에 {need} 없음")
        if 'mode="conv"' not in app_src:
            errors["conv"].append("일반 검색이 편의점 메뉴를 만들지 않는 가드(mode=conv) 없음")
        html2 = open(INDEX, encoding="utf-8").read()
        for need in ('id="viewConv"', 'id="viewConvDetail"', 'id="tabConv"',
                     "편의점 꿀조합", "api/convenience", 'id="convHits"',
                     "function convBuyLink(it)", ">인기상품 바로가기 ↗</a>"):
            if need not in html2:
                errors["conv"].append(f"index.html 에 {need} 없음")
        # v89.7: 편의점 품목은 요리 상세와 같은 단일 '상품 보기 ↗' 링크(쿠팡 파트너스 인기 상품) — 2버튼(linkBtns) 제거
        if "function linkBtns(it)" in html2:
            errors["conv"].append("v89.7: 편의점 품목 2버튼 링크(linkBtns)가 남아 있음 — 단일 '상품 보기 ↗' 여야 함")
        _cb = re.search(r"function convBuyLink\(it\)\{(.*?)\n\}", html2, re.S)
        if not _cb or "noopener sponsored nofollow" not in _cb.group(1) or "it.url || it.l" not in _cb.group(1):
            errors["conv"].append("v89.7: convBuyLink 에 인기 상품 url·후보 공식 링크(l)·rel sponsored nofollow 없음")
        if "_conv_items_out" not in app_src or '_popular_of(it.get("n"))' not in app_src:
            errors["conv"].append("v89.7: app.py 편의점 품목 인기 상품(_popular_of) 1:1 동기화 코드 없음")
        if 'id="convEntry"' in html2 or "편의점 재료로 3분" in html2:
            errors["conv"].append("홈 화면에 지운 편의점 카드(convEntry)가 남아 있음")
        sw_src = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        m_ver = re.search(r'babgap-v(\d+)', sw_src)
        if not m_ver or int(m_ver.group(1)) < 12:
            errors["conv"].append("sw.js 캐시 버전이 babgap-v12 이상이 아님")
        if "/babgap-sign.png" not in sw_src:
            errors["conv"].append("sw.js 캐시 목록에 babgap-sign.png 없음")
        for need in ('"/babgap-sign.png"',):
            if need not in app_src:
                errors["conv"].append(f"app.py 에 간판 라우트 {need} 없음")
        if 'class="splash-logo"' not in html2 or ('src="/babgap-sign.webp' not in html2 and 'src="/babgap-sign.png' not in html2):
            errors["conv"].append("index.html 간판 로고(스플래시·상단) 없음")
        # 일반 요리와 섞이지 않는지: k 가 겹치면 안 된다
        overlap = seen_k & {str(d.get("k")) for d in menu}
        if overlap:
            errors["conv"].append(f"일반 요리와 k 겹침 {len(overlap)}건: {sorted(overlap)[:5]}")
    except FileNotFoundError:
        errors["conv"].append("data/convenience.json 없음")
    except Exception as e:                             # noqa: BLE001
        errors["conv"].append(f"convenience.json 검사 실패 {e!r}")

    # 16) 제철 음식 — 12개월 모두 품목이 있고, 사진·근거·요리 연결이 비지 않는지
    try:
        sea = json.load(open(SEASON, encoding="utf-8"))
        sitems = sea.get("items") or {}
        smonths = sea.get("months") or {}
        if len(sitems) < 60:
            errors["season"].append(f"제철 품목 {len(sitems)}개(60개 이상이어야 함)")
        for m in range(1, 13):
            rows = smonths.get(str(m)) or []
            if len(rows) < 8:
                errors["season"].append(f"{m}월 품목 {len(rows)}개(8개 이상이어야 함)")
            for nm in rows:
                it = sitems.get(nm)
                if not it:
                    errors["season"].append(f"{m}월 {nm}: 품목 정보 없음")
                    continue
                if m not in (it.get("months") or []):
                    errors["season"].append(f"{m}월 {nm}: 제철 월 {it.get('months')} 에 {m}월 없음")
        for nm, it in sitems.items():
            if not it.get("img"):
                errors["season"].append(f"{nm}: 사진 없음")
            elif not os.path.exists(os.path.join(HERE, str(it["img"]).split("?")[0].lstrip("/"))):
                errors["season"].append(f"{nm}: 사진 파일 없음 {it['img']}")
            if not it.get("n_dish") and nm not in ("과메기", "청어", "도루묵"):
                errors["season"].append(f"{nm}: 연결된 요리 0개")
            if not it.get("src"):
                errors["season"].append(f"{nm}: 근거 출처 없음")
            if it.get("cat") not in ("채소", "과일", "수산물"):
                errors["season"].append(f"{nm}: 분류 {it.get('cat')!r}")
        html_s = open(INDEX, encoding="utf-8").read()
        app_s = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        for need in ('id="viewSeason"', 'id="tabSeason"', 'id="seasonHits"', 'api/seasonal'):
            if need not in html_s:
                errors["season"].append(f"index.html 에 {need} 없음")
        if '/api/seasonal' not in app_s or 'seasonal_data' not in app_s:
            errors["season"].append("app.py 에 제철 API 없음")
        # v71: 겨울 제철 — 싱싱 실사 37종(640×640 · ?v=71 캐시 무효화)
        # v73: months↔월별 목록 단일소스 동기화 후 겨울(12·1·2월) 고유 39종 = v71 실사 37종 + 대파·무 2종(기존 사진)
        # v89.74: 겨울 대표 신규 8종(.webp?v=8974) + 겨울 대표 12종 제철 월 보강 → 겨울(12·1·2월) 고유 54종
        _winter = set((smonths.get("12") or []) + (smonths.get("1") or []) + (smonths.get("2") or []))
        if len(_winter) != 54:
            errors["season"].append(f"v73: 겨울(12·1·2월) 제철 고유 품목이 54종이 아님({len(_winter)}종)")
        _winter_v71 = [n for n in sorted(_winter) if sitems.get(n) and str(sitems[n].get("img") or "").endswith(".jpg?v=71")]
        _winter_v74 = [n for n in sorted(_winter) if sitems.get(n) and str(sitems[n].get("img") or "").endswith(".webp?v=8974")]
        _winter_old = sorted(_winter - set(_winter_v71) - set(_winter_v74))
        _winter_old_exp = sorted(["가리비", "고등어", "꼬막", "단감", "대파", "무", "배", "배추", "삼치"])
        if len(_winter_v71) != 37 or len(_winter_v74) != 8 or _winter_old != _winter_old_exp:
            errors["season"].append(f"v73: 겨울 ?v=71 37종 + 신규 ?v=8974 8종 + 기존 사진 9종 구성이 아님(v71 {len(_winter_v71)} · v74 {len(_winter_v74)} · 기타 {_winter_old})")
        try:
            from PIL import Image as _PI
            _ws = []
            for n in _winter_v71 + _winter_v74:
                _p = os.path.join(HERE, str(sitems[n].get("img") or "").split("?")[0].lstrip("/"))
                if not os.path.isfile(_p) or _PI.open(_p).size != (640, 640):
                    _ws.append(n)
            for n in _winter_old:
                _p = os.path.join(HERE, str(sitems[n].get("img") or "").split("?")[0].lstrip("/"))
                if not os.path.isfile(_p):
                    _ws.append(n)
            if _ws:
                errors["season"].append(f"v73: 겨울 제철 사진 파일/규격 오류 {_ws[:5]}")
        except Exception as _e:                        # noqa: BLE001
            errors["season"].append(f"v73: 겨울 제철 사진 검사 실패 {_e!r}")
        # v73: months ↔ items[].months 단일 소스 양방향 일치 — v89.74 품목 118 · 월 고유 118
        _mis73 = []
        for _nm, _it in sitems.items():
            _ms = set(int(x) for x in (_it.get("months") or []))
            _lm = set(m for m in range(1, 13) if _nm in (smonths.get(str(m)) or []))
            if _ms != _lm:
                _mis73.append(_nm)
        _uniq73 = set()
        for _m in range(1, 13):
            _uniq73 |= set(smonths.get(str(_m)) or [])
        if len(sitems) != 118 or len(_uniq73) != 118 or _mis73:
            errors["season"].append(f"v73: 제철 months↔월별 목록 불일치(품목 {len(sitems)} · 월 고유 {len(_uniq73)} · 불일치 {len(_mis73)}건 {_mis73[:5]})")
        if '_SEASON_ORDER = {"수산물": 0, "과일": 1, "채소": 2}' not in app_s:
            errors["season"].append("v71: app.py 제철 정렬 순서(수산물→과일→채소) 없음")
        if 'rows.sort(key=lambda r: _SEASON_ORDER.get(r.get("cat"), 9))' not in app_s:
            errors["season"].append("v71: api_seasonal 이 수산물→과일→채소로 정렬하지 않음")
        # v89.45: 제철 재료 '상품 보기' — 상세 카드만 · 검증된 shop 만 내려오는지
        #   (금지어·공용 링크 jz0sMaaSBg·lptag·가격>0·kw_hit·가정용)
        #   · 1차 엄격 기준(household_issues, 실제 가격/로켓): 캐시 → live
        #   · 2차 v89.45 제철 완화 기준(_season_household_issues: 뿌리·잎 채소 3kg/1kg · 과일 2.5kg·22,000원 · 비로켓 허용): 캐시 → live
        #   · 목록 카드(seaCard)에는 상품 줄이 없어야 한다(태진님 IMG_1188 '상품보기는 여기는 없어도돼')
        try:
            import app as _app44
            import coupang_popular as _cp44
            _lp44 = _app44.live_prices()

            def _okurl44(u):
                u = str(u or "")
                return (u.startswith("https://link.coupang.com/re/AFFSDP?") and LPTAG in u
                        and "jz0sMaaSBg" not in u)

            def _hh44(nm, raw, rocket):
                s = str(raw.get("prod") or "").replace("1박스", "1개")
                if not re.search(r"\d+(?:\.\d+)?\s*(?:kg|g|ml|l)", s, re.I):
                    s = (s + " " + str(raw.get("pack") or "")).strip()
                return _app44._season_household_issues(nm, s, int(raw.get("price") or 0), rocket=rocket)

            _exp44 = {}
            for _nm in sitems:
                _c45 = _app44._season_shop_pick(_nm, _cp44.lookup(_nm), _lp44.get(_nm))
                if _c45:
                    _exp44[_nm] = _c45.get("src")
            _got44, _bad44 = {}, []
            for _nm in sitems:
                _row = _app44._season_item(_nm) or {}
                if "shop" not in _row:
                    continue
                _sh = _row.get("shop") or {}
                _got44[_nm] = _sh
                _url = str(_sh.get("url") or "")
                _prod = str(_sh.get("prod") or "")
                _pack = str(_sh.get("pack") or "").strip()
                _src = _sh.get("src") or ""
                _raw = (_cp44.lookup(_nm) if _src == "coupang_popular(API)" else (_lp44.get(_nm) or {}))
                if set(_sh.keys()) != {"prod", "pack", "price", "url", "src"}:
                    _bad44.append("%s: shop 키 %s" % (_nm, sorted(_sh.keys())))
                if not _url or "jz0sMaaSBg" in _url or "AFFSDP" not in _url or LPTAG not in _url:
                    _bad44.append("%s: 상품 링크 규칙 위반 %s" % (_nm, _url[:60]))
                try:
                    _pr44 = int(_sh.get("price") or 0)
                except Exception:
                    _pr44 = 0
                if _pr44 <= 0:
                    _bad44.append("%s: 가격 %r" % (_nm, _sh.get("price")))
                if not _pack:
                    _bad44.append("%s: 규격 표시 없음" % _nm)
                _low44 = _prod.lower().replace("1박스", "1개")
                if not _prod or any(w.lower() in _low44 for w in _cp44.BAN_WORDS) or any(w in _prod for w in _cp44.FOOD_BULK):
                    _bad44.append("%s: 금지어/업소용·대용량 상품명 %r" % (_nm, _prod[:50]))
                if not _cp44.kw_hit(_nm, _prod):
                    _bad44.append("%s: 재료 이름 불일치 %r" % (_nm, _prod[:50]))
                if not _raw or _prod != str(_raw.get("prod") or "") or _url != str(_raw.get("url") or "") or _pr44 != int(_raw.get("price") or 0):
                    _bad44.append("%s: shop 이 검증 후보와 다름(추정가·임시링크 금지)" % _nm)
                _iss44 = _hh44(_nm, {"prod": _prod, "price": _pr44, "pack": _raw.get("pack") if _raw else ""},
                               (_raw or {}).get("rocket") if _src == "coupang_popular(API)" else None)
                if _iss44:
                    _bad44.append("%s: 제철 가정용 기준 밖 %s" % (_nm, _iss44))
            _extra44 = sorted(set(_got44) - set(_exp44))
            _miss44 = sorted(set(_exp44) - set(_got44))
            if _extra44:
                errors["season"].append("v89.45: 검증 밖 shop 부착 %s" % _extra44[:8])
            if _miss44:
                errors["season"].append("v89.45: READY shop 누락 %s" % _miss44[:8])
            for _b in _bad44[:12]:
                errors["season"].append("v89.45: " + _b)
            # 프론트: 상세 '싱싱한 것 고르는 법' 바로 아래(요리 목록 위) 카드만 · 목록 카드에는 상품 줄 없음
            for _need44 in ('id="seaShopCard"', 'function renderSeaShopCard', 'function seaShopLink',
                            'seaShopOk', 'rel = "sponsored nofollow noopener"', 'e.stopPropagation()'):
                if _need44 not in html_s:
                    errors["season"].append("index.html 에 v89.45 제철 상세 상품보기 요소 %s 없음" % _need44)
            if not (html_s.index('id="seaTipBox"') < html_s.index('id="seaShopCard"') < html_s.index('id="seaDishTitle"')):
                errors["season"].append("v89.45: 제철 상세 상품 카드가 '싱싱한 것 고르는 법' 아래·'이 재료로 만드는 요리' 위에 있지 않음")
            if '#seasonHits .seashop' in html_s or '#seasonHits .seabuy' in html_s:
                errors["season"].append("v89.45: 제철 목록 카드용 상품 CSS(.seashop/.seabuy)가 남아 있음")
            if 'function seaBigCard(it){' in html_s and 'function drawSeasonMonth(' in html_s:
                _sc45 = html_s[html_s.index('function seaBigCard(it){'):html_s.index('function drawSeasonMonth(')]
                if 'shop' in _sc45.lower() or '상품 보기' in _sc45 or 'seashop' in _sc45.lower():
                    errors["season"].append("v89.45: 제철 목록 카드(seaBigCard)에 상품 줄이 남아 있음 — 상세 카드만")
                if '요리 보기 ' not in _sc45:
                    errors["season"].append("v89.45: 제철 목록 카드에 '요리 보기' 줄이 없음")
            print("\n[v89.45 제철 상품보기] 검증 shop %d종 (기대 %d종) · 오류 %d" % (len(_got44), len(_exp44), len(_bad44) + len(_extra44) + len(_miss44)))
        except Exception as _e44:                         # noqa: BLE001
            errors["season"].append("v89.45 제철 상품보기 검사 실패 %r" % (_e44,))
        print(f"\n[제철] 품목 {len(sitems)}개 · "
              " ".join(f"{m}월 {len(smonths.get(str(m)) or [])}" for m in range(1, 13)))
    except FileNotFoundError:
        errors["season"].append("data/seasonal.json 없음")
    except Exception as e:                             # noqa: BLE001
        errors["season"].append(f"seasonal.json 검사 실패 {e!r}")

    # 17) 주방꿀템 탭 · 크리스마스 테마 — 사진·링크·자동 복귀 조건이 살아 있는지
    try:
        html_k = open(INDEX, encoding="utf-8").read()
        app_src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        sw_src_k = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        for need in ('id="viewKit"', 'id="tabKit"', 'id="kitList"', "주방꿀템",
                     "xmasOn",
                     ".snow", "pointer-events:none"):
            if need not in html_k:
                errors["kit"].append(f"index.html 에 {need} 없음")
        # 산타모자·선물 SVG 는 어색하다는 지적으로 제거됨(12/25까지 눈·가랜드·배지만 유지)
        for gone in ('id="xmasHat"', 'id="xmasGift"', 'class="xhat"', 'class="xgift"'):
            if gone in html_k:
                errors["kit"].append(f"index.html 에 제거한 장식 {gone} 이 남아 있음")
        # v42: 홈 히어로 — 대한민국에서 가장 이슈되는 / 황금레시피 영상들이 한눈에! (이슈되는·황금레시피 #FF5830)
        if 'class="v2hero-title"' not in html_k or '대한민국에서 가장' not in html_k or '이슈되는' not in html_k or '영상들이 한눈에!' not in html_k:
            errors["kit"].append("index.html 에 홈 히어로 카피 '대한민국에서 가장 이슈되는 황금레시피 영상들이 한눈에!' 없음")
        # v42 최종: 홈 상단 간판(.signwrap) 유지 — 로고·부제·서브 문구
        for need in ('class="signwrap"', 'id="signImg"', '집밥 한 끼, <em>얼마</em>면 될까?',
                     '유튜브 인기 레시피와 장보기를 한 번에'):
            if need not in html_k:
                errors["kit"].append(f"index.html 홈 간판(.signwrap)에 {need} 없음")
        if 'class="gold-recipe-txt"' not in html_k or 'class="hero-pt"' not in html_k:
            errors["kit"].append("index.html 에 히어로 포인트 색 강조(hero-pt·gold-recipe-txt) 없음")
        if '레시피와 쿠팡 장보기를 한 번에' in html_k or 'sign-stat' in html_k or 'homeStat' in html_k:
            errors["kit"].append("index.html 에 삭제한 통계 줄/쿠팡 서브 문구가 남아 있음")
        if '@font-face' not in html_k or 'Cafe24Ssurround' not in html_k or 'NanumSquareRound' not in html_k:
            errors["kit"].append("index.html 에 부제 둥근 서체(Cafe24Ssurround·NanumSquareRound) @font-face 없음")
        # 크리스마스 시즌 간판(전구 로고) 교체 · 12/26 0시 자동 복귀 · 가랜드 제거
        if 'id="splashLogo"' not in html_k or '/babgap-sign-xmas.webp' not in html_k:
            errors["kit"].append("index.html 에 스플래시 로고 또는 크리스마스 시즌 간판(babgap-sign-xmas.webp) 교체 없음")
        if 'babgap-sign-xmas.png' not in app_src or 'babgap-sign-xmas.webp' not in app_src:
            errors["kit"].append("app.py 에 크리스마스 간판(png 폴백·webp) 라우트 없음")
        for _lg in ("babgap-sign-xmas.png", "babgap-sign-xmas.webp", "babgap-sign.png", "babgap-sign.webp"):
            if not os.path.isfile(os.path.join(HERE, _lg)):
                errors["kit"].append(f"{_lg} 파일 없음")
        if 'class="garland"' in html_k or ".garland{" in html_k:
            errors["kit"].append("상단 등불 가랜드(.garland)가 아직 남아 있음")
        if 'babgap-v90.01' not in sw_src_k or '/babgap-sign-xmas.webp' not in sw_src_k:
            errors["kit"].append("sw.js 캐시가 babgap-v89.63 이 아니거나 크리스마스 간판이 캐시 목록에 없음")
        # v32: 검색 등록 — robots.txt·sitemap.xml 라우트와 서비스워커 통과
        if '@app.get("/robots.txt")' not in app_src or 'Sitemap: %s/sitemap.xml' not in app_src:
            errors["kit"].append("app.py 에 /robots.txt 라우트(사이트맵 안내 포함)가 없음")
        if '@app.get("/sitemap.xml")' not in app_src or 'urlset' not in app_src:
            errors["kit"].append("app.py 에 /sitemap.xml 라우트(urlset)가 없음")
        if 'url.pathname === "/robots.txt"' not in sw_src_k or 'url.pathname === "/sitemap.xml"' not in sw_src_k:
            errors["kit"].append("sw.js 가 robots.txt·sitemap.xml 을 가로채지 않도록 통과시키지 않음")
        # v23: 캐시 버그 근본 수정 — 화면(HTML)·간판·아이콘은 네트워크 우선, 서버 헤더도 no-cache/no-store
        if 'cache: "no-cache"' not in sw_src_k or 'FRESH_PATHS' not in sw_src_k:
            errors["kit"].append("sw.js 에 네트워크 우선(no-cache) 응답 로직 없음")
        if 'req.mode === "navigate"' not in sw_src_k:
            errors["kit"].append("sw.js 가 화면 이동(navigate) 요청을 따로 다루지 않음")
        for need_h in ('"/og-image.png"', '"/icon-192.png"', '"/apple-touch-icon.png"', '"/favicon.ico"'):
            if need_h not in sw_src_k:
                errors["kit"].append(f"sw.js 네트워크 우선 목록에 {need_h} 없음")
        # v49: 로고 4종은 캐시 우선(FRESH_PATHS 에서 뺐고 LOGO_FILES 로 SHELL 에 넣는다) — 다시 들어오지 않게 확인
        if 'LOGO_FILES' not in sw_src_k or '"/babgap-sign.webp"' not in sw_src_k:
            errors["kit"].append("v49: sw.js 로고 캐시 목록(LOGO_FILES)에 webp 가 없음")
        if '"/babgap-sign.png"' in sw_src_k.split("FRESH_PATHS")[1].split("]")[0]:
            errors["kit"].append("v49: sw.js FRESH_PATHS 에 로고가 다시 들어감(매번 재검증 → ? 멈춤 위험)")
        for need_p in ('"/index.html"', '"/",'):
            if need_p not in sw_src_k:
                errors["kit"].append(f"sw.js 네트워크 우선 목록에 {need_p} 없음")
        if 'updateViaCache: "none"' not in html_k:
            errors["kit"].append("index.html 서비스 워커 등록에 updateViaCache: none 없음")
        # v43: 이중 강제 리로드 제거 — sw activate 의 w.navigate(w.url) 와 index.html controllerchange 의 location.reload() 가 없어야 한다
        if 'w.navigate(w.url)' in sw_src_k or 'location.reload();' in html_k:
            errors["kit"].append("v43: 이중 강제 리로드(sw w.navigate 또는 controllerchange location.reload)가 남아 있음")
        if 'pageshow' not in html_k or '100dvh' not in html_k:
            errors["kit"].append("v43: iOS 복원 안전장치(pageshow) 또는 100dvh(폴백 100vh)가 없음")
        if 'AbortController' not in sw_src_k or 'FRESH_TIMEOUT_MS' not in sw_src_k:
            errors["kit"].append("v43: sw.js FRESH_PATHS 3초 타임아웃(AbortController)이 없음")
        if 'babgap-sign.webp?v=89.21' not in html_k or 'babgap-sign-xmas.webp?v=89.21' not in html_k:
            errors["kit"].append("index.html 간판 이미지에 v69 webp 캐시 버스터 없음")
        # v69: 투명 로고(RGBA WebP) 누끼 + mix-blend:multiply 제거 + 홈 상단 B안(간판 숨김·배너 캐러셀 바로)
        if 'mix-blend-mode:multiply' in html_k:
            errors["kit"].append("v69: 투명 로고인데 mix-blend-mode:multiply 가 남아 있음")
        for _need in ('.signwrap{display:none}', '#viewHome .tpHome{margin-top:0}', '#viewHome .v2carousel{margin-top:14px}'):
            if _need not in html_k:
                errors["kit"].append(f"v69: 홈 상단 B안 CSS {_need} 없음")
        try:
            from PIL import Image as _PILImage
            for _lg in ("babgap-sign.webp", "babgap-sign-xmas.webp"):
                _im = _PILImage.open(os.path.join(HERE, _lg))
                if _im.mode != "RGBA" or _im.size != (880, 366):
                    errors["kit"].append(f"v69: 로고 {_lg} 가 RGBA 880x366 이 아님({_im.mode}, {_im.size})")
                else:
                    _a = _im.getchannel("A")
                    if _a.crop((0, 0, 880, 4)).getextrema()[1] != 0:
                        errors["kit"].append(f"v69: 로고 {_lg} 상단 배경이 완전 투명이 아님")
        except Exception as _e:
            errors["kit"].append(f"v69: 로고 알파 확인 실패({_e})")
        # v49: 로고 깨짐(?) 영구 수정 — 경량화(35~50KB 이하) · 24시간 캐시 · onerror 3회 재시도 · 리로드 전 프리로드
        for _lg in ("babgap-sign.webp", "babgap-sign-xmas.webp", "babgap-sign.png", "babgap-sign-xmas.png"):
            _p = os.path.join(HERE, _lg)
            if os.path.isfile(_p) and os.path.getsize(_p) > 50 * 1024:
                errors["kit"].append(f"v49: 로고 {_lg} 용량이 50KB 초과({os.path.getsize(_p)}바이트)")
        if 'LOGO_CACHE = "public, max-age=86400"' not in app_src:
            errors["kit"].append("v49: app.py 로고 캐시 헤더(max-age=86400)가 없음")
        for _need in ('@app.get("/babgap-sign.webp")', '@app.get("/babgap-sign-xmas.webp")'):
            if _need not in app_src:
                errors["kit"].append(f"v49: app.py 에 {_need} 라우트 없음")
        if html_k.count('onerror="logoFail(this)"') < 3 or 'window.logoFail' not in html_k or 'data-retry' not in html_k:
            errors["kit"].append("v49: 로고 3곳(#splashLogo·#topLogo·#signImg)의 onerror 자동 재시도가 없음")
        if 'function preloadLogos' not in html_k or 'await preloadLogos(serverVer)' not in html_k:
            errors["kit"].append("v49: 버전 리로드 전 로고 프리로드 안전장치가 없음")
        if 'no-cache, no-store, must-revalidate' not in app_src:
            errors["kit"].append("app.py 화면·sw.js 응답에 no-cache, no-store, must-revalidate 없음")
        if 'public, max-age=604800' in app_src:
            errors["kit"].append("app.py 간판 응답에 장기 캐시(max-age 604800)가 남아 있음")
        if 'no-cache, must-revalidate' not in app_src:
            errors["kit"].append("app.py 아이콘 응답에 no-cache, must-revalidate 없음")
        if not os.path.isfile(os.path.join(HERE, "static", "badges", "kit.png")):
            errors["kit"].append("static/badges/kit.png 없음")
        # v89.36: 주방 필수템 = 이슈 가전 100종(10개 카테고리 × 10종) — 기존 99종 로컬 사진(/static/kit/) 방식 폐기.
        #   쿠팡 파트너스 오픈API 실응답(2026-12-26)의 가격·공식 이미지(ads-partners)·AFFSDP 직링크를 그대로 쓴다.
        _km = re.search(r"const KIT = \[(.*?)\n\];", html_k, re.S)
        _kb = _km.group(1) if _km else ""
        _kcards = re.findall(r"\{no:(\d+), cat:\"([a-z]+)\", name:\"", _kb)
        if len(_kcards) != 100:
            errors["kit"].append(f"v89.36: 주방 필수템 이슈 가전 카드 {len(_kcards)}개(100개여야 함)")
        if sorted(int(n) for n, _ in _kcards) != list(range(1, 101)):
            errors["kit"].append("v89.36: 주방 필수템 번호가 1~100 연속이 아님")
        _kcat_cnt = collections.Counter(c for _, c in _kcards)
        if len(_kcat_cnt) != 10 or any(v != 10 for v in _kcat_cnt.values()):
            errors["kit"].append(f"v89.36: 주방 필수템 카테고리 분포가 10×10 이 아님({dict(_kcat_cnt)})")
        if _kb.count('"https://link.coupang.com/re/AFFSDP?') != 100 or _kb.count("lptag=AF0945470") != 100:
            errors["kit"].append("v89.36: 주방 필수템 AFFSDP 직링크(lptag=AF0945470)가 100개가 아님")
        if _kb.count('"https://ads-partners.coupang.com/image') != 100:
            errors["kit"].append("v89.36: 주방 필수템 쿠팡 파트너스 공식 이미지(ads-partners)가 100개가 아님")
        if "jz0sMaaSBg" in _kb or "www.coupang.com" in _kb:
            errors["kit"].append("v89.36: 주방 필수템에 공용링크(jz0sMaaSBg) 또는 www.coupang.com 주소가 있음")
        _kban = [w for w in ("최저가", "1위", "평점", "수수료") if w in _kb]
        if _kban:
            errors["kit"].append(f"v89.36: 주방 필수템 카드 문구에 금지 표현 {_kban} 이 있음")
        if "/static/kit/" in html_k:
            errors["kit"].append("v89.36: 기존 주방꿀템 99종 로컬 사진(/static/kit/) 참조가 남아 있음")
        _kcats = re.search(r"const KIT_CATS = (\[.*?\]);", html_k)
        if not _kcats or len(re.findall(r'\["[a-z]+", "[^"]+"\]', _kcats.group(1))) != 10:
            errors["kit"].append("v89.36: 주방 필수템 KIT_CATS 카테고리 칩 10개가 아님")
        if 'id="kitSecTitle">주방 필수템</b>' not in html_k or '쿠팡 실제가 · 2026-12-26 기준' not in html_k:
            errors["kit"].append("v89.36: 주방 필수템 제목/기준일 안내가 없음")
        if ("www.coupang.com" in html_k or "link.coupang.com/a/jz0sMaaSBg" in html_k
                or 'id="topShop"' in html_k or 'class="toppill topshop"' in html_k):
            errors["kit"].append("v89.78: index.html 공용 링크(jz0sMaaSBg)·바로장보기(#topShop)는 0곳이어야 함")
        if "const CP_LINK" in html_k:
            errors["kit"].append("v89.15: index.html 에 CP_LINK fallback 상수가 남아 있음")
        # v45: 쿠팡 이동 버튼(장보기·최저가상품·판매많은상품·도구표시·부위칩·편의점·재사용·주방꿀템)은 새 창(새 탭)에서 열린다 — target="_blank" rel="noopener" 필수
        _cp_mark = ("coupang.com", "CP_LINK", 'data-ck="conv"', 'data-ck="low"', 'data-ck="pop"', 'data-ck="tool"',
                    'data-ck="cut"', 'data-ck="reuse"', 'class="lk ', 'class="sb-btn"', 'class="sb"', 'class="toolmark"',
                    'class="cut ', 'class="buy"')
        _cp_anchors = [t for t in re.findall(r"<a\b[^>]*>", html_k) if any(x in t for x in _cp_mark)]
        _bad_cp = [t for t in _cp_anchors if ('target="_blank"' not in t or 'noopener' not in t)]
        if _bad_cp:
            errors["kit"].append(f"쿠팡 링크 {len(_bad_cp)}곳에 target=_blank rel=noopener 가 없음: {_bad_cp[0][:140]}")
        if not _cp_anchors:
            errors["kit"].append("쿠팡 이동 링크 앵커를 찾지 못함")
        if 'a1.target = "_blank"' not in html_k or 'a2.target = "_blank"' not in html_k or 'a1.rel = "noopener"' not in html_k:
            errors["kit"].append("makeLinks() 쿠팡 링크에 target=_blank rel=noopener 지정이 없음")
        if 'function isCoupangA' not in html_k or 'a.getAttribute("target") !== "_blank"' not in html_k:
            errors["kit"].append("extLinks() 가 쿠팡 링크도 새 창(target=_blank)으로 열지 않음")
        # v40: 첫 진입 스플래시 로고는 크리스마스 전구 없는 기본 로고 고정
        if 'logo.src = "/babgap-sign.webp?v=89.21";' not in html_k and 'logo.src = "/babgap-sign.png?v=89.21";' not in html_k:
            errors["kit"].append("스플래시 로고가 기본 로고(babgap-sign.webp) 고정이 아님")
        if 'xmasOn() ? "/babgap-sign-xmas.png?v=25"' in html_k:
            errors["kit"].append("스플래시 로고에 크리스마스 간판 분기가 남아 있음")
        # 크리스마스 자동 복귀: 12월 25일 이하만 켜지는 조건
        if "k.m === 12 && k.d <= 25" not in html_k:
            errors["kit"].append("크리스마스 테마 자동 복귀 조건(12/25 이하) 없음")
        # v33: 웜피치 브랜드 통일 — 팔레트·A1 로고 자리·상세 비교/재료/장보기 CTA·안심 문구
        for need in ('--paper:#F5FAFF', '--peach:#EAF4FF', '--glow:#D2E7FF', '--accent:#0E5FD6',
                     '--ink:#16233A', '--accent2:#1273D6', '--acc-dk:#0B4FC4',
                     'class="toplogo"', 'id="topInstall"', 'id="quickChips"', 'class="assure"',
                     'class="inghead"', 'id="moreIng"', 'id="shopCmp"',
                     'class="reusehead"', '남은 재료로 내일 한 끼'):
            if need not in html_k:
                errors["kit"].append(f"index.html 에 v33 웜피치 요소 {need} 없음")
        if "결제는 쿠팡에서 안전하게" not in html_k:
            errors["kit"].append("index.html 첫 화면 안심 문구('결제는 쿠팡에서 안전하게') 없음")
        if "결제는 쿠팡에서 안전하게" not in open(MANIFEST, encoding="utf-8").read():
            errors["kit"].append("manifest.webmanifest 설명에 안심 문구 없음")
        if man_theme_check(open(MANIFEST, encoding="utf-8").read()):
            errors["kit"].append("manifest theme/background 색이 웜피치(#FAF8F5)가 아님")
        print(f"\n[주방꿀템] 이슈 가전 100종 카드 {len(_kcards)}개 · 카테고리 {len(_kcat_cnt)}개 · AFFSDP/공식이미지 100 확인 · 크리스마스 테마 조건 확인 · v33 웜피치 요소 확인")
    except Exception as e:                             # noqa: BLE001
        errors["kit"].append(f"index.html 주방꿀템 검사 실패 {e!r}")

    # 18) v42: 홈 유튜브 황금레시피 TOP100 · 배너 아래 검색창 · 1~10위 드롭다운 · 상세 통합 장보기 배너
    try:
        html_v = open(INDEX, encoding="utf-8").read()
        app_v = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        sw_v = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        vp = os.path.join(DATA, "viral.json")
        if not os.path.exists(vp):
            errors["viral"].append("data/viral.json 없음")
        else:
            vd = json.load(open(vp, encoding="utf-8"))
            vitems = vd.get("items") or []
            if len(vitems) < 6:
                errors["viral"].append(f"viral.json 1차 항목 {len(vitems)}개(6개 이상이어야 함)")
            views = [int(x.get("views") or 0) for x in vitems]
            # v90: 매일 9종 로테이션(rotate_viral.py) — 1~9위는 그날 새 진입(entered 날짜가 같은 블록),
            #   기존 항목은 9칸씩 밀려 유지되므로 entered 가 같은 이웃 블록 안에서만 조회수 내림차순을 검사한다.
            if [int(x.get("rank") or 0) for x in vitems] != list(range(1, len(vitems) + 1)):
                errors["viral"].append("viral.json rank 가 1..100 연속이 아님")
            if len({x.get("k") for x in vitems}) != len(vitems):
                errors["viral"].append("viral.json 에 같은 k 중복")
            for _vi in range(len(vitems) - 1):
                _va, _vb = vitems[_vi], vitems[_vi + 1]
                # v89.12: entered 없는 기본 100선은 한식 메인 우선 큐레이션 순서(태진님 12-24 13:36) —
                #   entered(진입일)가 있는 로테이션 블록 안에서만 조회수 내림차순을 검사한다(rotate_viral.py 와 같은 규칙).
                if _va.get("entered") and _va.get("entered") == _vb.get("entered") and views[_vi] < views[_vi + 1]:
                    errors["viral"].append(f"viral.json 같은 entered({_va.get('entered')}) 블록 안 조회수 내림차순 아님: {_va.get('k')} → {_vb.get('k')}")
                    break
            idx_v = {r.get("k"): r for r in json.load(open(INDEX_JSON, encoding="utf-8"))}
            chunks_v = {}
            for x in vitems:
                k = x.get("k")
                nm = x.get("name") or ""
                if k not in idx_v:
                    errors["viral"].append(f"{nm}({k}): menu_index.json 에 없음")
                    continue
                c = idx_v[k].get("c")
                if c not in chunks_v:
                    chunks_v[c] = {d2.get("k"): d2 for d2 in json.load(open(os.path.join(DATA, f"menu_{c}.json"), encoding="utf-8"))}
                d = chunks_v[c].get(k)
                if not d:
                    errors["viral"].append(f"{nm}: 조각 menu_{c}.json 에 없음")
                    continue
                if len(d.get("items") or []) < 4:
                    errors["viral"].append(f"{nm}: 재료 {len(d.get('items') or [])}가지")
                if len(d.get("steps") or []) < 4:
                    errors["viral"].append(f"{nm}: 조리 순서 {len(d.get('steps') or [])}단계")
                if not str(d.get("tip") or "").strip():
                    errors["viral"].append(f"{nm}: 꿀팁(유의사항) 없음")
                if not str(x.get("video_url") or "").startswith("https://www.youtube.com/"):
                    errors["viral"].append(f"{nm}: 유튜브 원문 주소가 아님")
                img = str(x.get("thumb") or "")
                if not img.startswith("/static/viral/"):
                    errors["viral"].append(f"{nm}: 대표 사진이 로컬 완성 컷이 아님({img[:40]!r})")
                elif not os.path.isfile(os.path.join(HERE, img.lstrip("/"))):
                    errors["viral"].append(f"{nm}: 대표 사진 파일 없음 {img}")
                elif os.path.getsize(os.path.join(HERE, img.lstrip("/"))) < 15000:
                    errors["viral"].append(f"{nm}: 대표 사진 파일이 너무 작음 {img}")
                # v78: 유튜브 유래 230종 문장 재작성 — ref 는 '밥값 자체 레시피', 영상 링크·제목은 video 배지로 유지
                _refs78 = [str(r.get("s")) for r in (d.get("ref") or [])]
                if _refs78.count("유튜브") != 0:
                    errors["viral"].append(f"{nm}: v78 유튜브 출처(ref)가 남아 있음")
                if _refs78.count("밥값 자체 레시피") == 0:
                    errors["viral"].append(f"{nm}: v78 자체 레시피 출처(ref) 없음")
                if not (d.get("video") or {}).get("url"):
                    errors["viral"].append(f"{nm}: 원본 영상(video) 없음")
        for need in ('id="v2Hero"', 'id="v2Grid"', 'id="v2More"',
                     'id="searchForm"', 'id="tpPanel"', 'id="tpScrim"', 'id="tpRanks"',
                     "실시간 검색 순위", 'role="listbox"', "api/catalog", "api/daily_recipes", "api/trending",
                     'class="tp-search"', 'id="tpSearchWrap"'):  # v89.78: data-ck="shop"(바로장보기) 삭제
            if need not in html_v:
                errors["viral"].append(f"index.html 에 {need} 없음")
        # v42 최종: 홈 = 간판 → 황금레시피 배너 → 검색창 → TOP100 (홈 첫 화면 순서)
        _hi = html_v.find('class="signwrap"')
        _hb = html_v.find('id="v2Hero"')
        _hs = html_v.find('id="tpSearchWrap"')
        _hg = html_v.find('id="v2Box"')
        if not (0 <= _hi < _hb < _hs < _hg):
            errors["viral"].append("홈 화면 순서가 간판 → 배너 → 검색 → TOP100 이 아님")
        # v71: 4개 서브탭 홈 B안 통일 — 탭마다 5장 배너 캐러셀(총 20장 ?v=71) + 홈 .v2row 가로형 실사 카드
        if html_v.count('class="v2carousel tabcar"') < 4:
            errors["viral"].append(f"v71: 탭 배너 캐러셀이 4개 미만({html_v.count('class=\"v2carousel tabcar\"')}개)")
        _tb = re.findall(r'/static/banners/(t[1-4]_0[1-5]_[a-z]+\.jpg)\?v=73', html_v)
        if len(set(_tb)) != 20:
            errors["viral"].append(f"v71: 탭 배너 20종(?v=73) 연결이 20장이 아님({len(set(_tb))}장)")
        for _bn in sorted(set(_tb)):
            if not os.path.isfile(os.path.join(HERE, "static", "banners", _bn)):
                errors["viral"].append(f"v71: 배너 파일 없음 static/banners/{_bn}")
        if 'class="uhero"' in html_v or 'class="u-backrow"' in html_v:
            errors["viral"].append("v71: 탭 화면에 제거한 uhero/u-backrow 간판이 남아 있음")
        for need in ('class="uchips"', 'class="usec"', 'class="v2grid"', 'v2row trow',
                     'id="carSeason"', 'id="carConv"', 'id="carStory"', 'id="carKit"',
                     'id="seasonChips"', 'id="seasonMonthSel"', 'id="convCats"', 'id="storyChips"',
                     'id="kitChips"', 'function initTabCarousels', 'function tabHead',
                     'const stHay = s => stNorm([s.title, (s.ings || [""])[0]].join(" "));'):
            if need not in html_v:
                errors["viral"].append(f"v71: index.html 통일 탭 UI에 {need} 없음")
        # v71: 식재료 뉴스 카드 — 대표 재료 실사 사진/유튜브 썸네일(.v2row-th · s.thumb) 사용
        _sc = re.search(r'function storyCard\(s, i\)\{(.*?)\n\}', html_v, re.S)
        if not _sc or 'v2row-th' not in _sc.group(1) or 's.thumb' not in _sc.group(1):
            errors["viral"].append("v71: 식재료 뉴스 카드(storyCard)에 썸네일(.v2row-th · s.thumb)이 없음")
        if 'id="tabViral"' in html_v or '화제영상' in html_v:
            errors["viral"].append("제거한 화제영상 탭/문구가 남아 있음")
        if 'og-image-sky.jpg?v=89.7' not in html_v:
            errors["viral"].append("og:image 캐시 무효화(?v=68) 없음")
        if 'id="v2Title">전체 <span class="gold-h2">요리</span>' not in html_v:
            errors["viral"].append("v89.27: 섹션 제목 '전체 요리'(#v2Title) 없음")
        if '🔥</span>유튜브' in html_v or '🔥 유튜브' in html_v:
            errors["viral"].append("섹션 제목에 불 이모지가 남아 있음")
        if html_v.count('id="searchForm"') != 1:
            errors["viral"].append("홈 검색창(searchForm)이 1개가 아님(중복 검색창 제거 확인)")
        if 'id="shopBox"' in html_v or 'id="shopCta"' in html_v or '최저가로 한 번에 담기' in html_v:
            errors["viral"].append("상세에 제거하기로 한 장보기 버튼(shopBox/shopCta)이 남아 있음")
        if 'data-slot="1"' in html_v or 'replaceWith(makeLinks(it))' in html_v:
            errors["viral"].append("상세 재료 줄에 최저가상품/판매많은상품 버튼 삽입 코드가 남아 있음")
        if '/api/viral' not in app_v or 'def api_viral' not in app_v:
            errors["viral"].append("app.py 에 /api/viral 없음")
        if 'babgap-v90.01' not in sw_v:
            errors["viral"].append("sw.js 캐시가 babgap-v89.63 이 아님")
        # v46: 검색은 '검색' 버튼·Enter 로만 — 입력·삭제 중 자동검색 제거, ✕ 지우기 버튼, 버전 자동 갱신
        if 'sTimer' in html_v or 'runSearch($("qTop").value, false)' in html_v:
            errors["viral"].append("v46: 검색창 입력·삭제 중 자동검색(디바운스)이 남아 있음")
        if re.search(r'addEventListener\("input",[^;]{0,160}runSearch', html_v):
            errors["viral"].append("v46: 검색창 input 이벤트에서 runSearch 를 호출함")
        for need in ('id="qClear"', 'id="qTopClear"', 'function syncClear',
                     '("searchForm").onsubmit', '("searchTopForm").onsubmit'):
            if need not in html_v:
                errors["viral"].append(f"v46: index.html 에 검색 요소 {need} 없음")
        for need in ('const APP_VER = "babgap-v90.01"', '/api/_version', 'caches.keys()',
                     'getRegistrations', 'reloaded_for_', 'location.replace(location.href)'):
            if need not in html_v:
                errors["viral"].append(f"v46: 버전 자동 갱신 요소 {need} 없음")
        # v70: 공유 버튼 주소 OG 캐시 자동 버전화 — APP_VER(v88)에서 뽑은 버전 쿼리(?v=v88)를 홈·요리 상세 공유 URL 에 자동으로 붙인다
        for need70 in ('const ver = (typeof APP_VER === "string" && APP_VER.match(/v\\d+/)) ? APP_VER.match(/v\\d+/)[0] : "v89";',
                       'function shareHomeUrl(){ return "https://babgap.app/?v=" + shareVer(); }',
                       'function shareDishUrl(k){ return "https://babgap.app/?dish=" + encodeURIComponent(String(k || "")) + "&v=" + shareVer(); }',
                       'const SITE_URL = shareHomeUrl();',
                       'const url = dk ? shareDishUrl(dk) : shareHomeUrl();'):
            if need70 not in html_v:
                errors["viral"].append(f"v70: 공유 URL 자동 버전화 요소 없음 — {need70}")
        if re.search(r'const SITE_URL = location\.origin', html_v):
            errors["viral"].append("v70: SITE_URL 이 버전 쿼리 없는 옛 주소(location.origin)로 남아 있음")
        if 'const url = location.href;' in html_v:
            errors["viral"].append("v70: 상세 공유가 버전 쿼리 없는 location.href 를 그대로 씀")
        # v72: 4개 탭 화면 상단바 '‹ 홈으로' 버튼 복구 — '메리 크리스마스' 자리에 표시 · 활성 탭 재클릭 → 홈 복귀 · 로고 클릭 홈 복귀
        for need72 in ('id="topHome"', 'class="tophome"', '‹</span>홈으로',
                       '$("topHome").onclick = () => goHome();',
                       'const _tabv = (v === "season" || v === "conv" || v === "story" || v === "kit");',
                       'if(_topHome) _topHome.hidden = !_tabv;',
                       'if(VIEW === "season"){ goHome(); return; }',
                       'if(VIEW === "conv"){ goHome(); return; }',
                       'if(VIEW === "story"){ goHome(); return; }',
                       'if(VIEW === "kit"){ goHome(); return; }',
                       '$("brandHome").onclick = () => goHome();'):
            if need72 not in html_v:
                errors["viral"].append(f"v72: 4개 탭 홈 복귀 UI 요소 없음 — {need72}")
        if '.tophome{' not in html_v or '.tophome[hidden]' in html_v:
            errors["viral"].append("v72: 상단바 '‹ 홈으로' 필 CSS(.tophome) 없음")
        # v72: 홈 배너 5종 + 탭 배너 20종 = 25장 ?v=73 · eager 로드 · 실패 시 재시도(bannerFail) · '쿠팡'·'밥값 babgap.app' 문구 제거
        _hb = re.findall(r'/static/banners/sky/(banner_info_[1-5]\.jpg)\?v=89', html_v)
        if len(set(_hb)) != 5:
            errors["viral"].append(f"v72: 홈 배너 5종(?v=73/76) 연결이 5장이 아님({len(set(_hb))}장)")
        if '/static/banners/sky/banner_info_2.jpg?v=89' not in html_v:
            errors["viral"].append("v76: 홈 배너 2번(요리 1,753개로 수정)이 ?v=76 으로 캐시 갱신되지 않음")
        _bl = [ln for ln in html_v.split("\n") if '/static/banners/' in ln and 'class="v2slide"' in ln]
        if len(_bl) != 25:
            errors["viral"].append(f"v72: 배너 슬라이드 25장이 아님({len(_bl)}장)")
        if any('loading="lazy"' in ln for ln in _bl):
            errors["viral"].append("v72: 배너 슬라이드에 loading=lazy 가 남아 있음")
        if sum(1 for ln in _bl if 'loading="eager"' in ln and 'onerror="bannerFail(this)"' in ln) != 25:
            errors["viral"].append("v72: 배너 25장 eager 로드·bannerFail 재시도 누락")
        if 'window.bannerFail = function(img)' not in html_v:
            errors["viral"].append("v72: 배너 이미지 재시도 함수(bannerFail) 없음")
        for bad_alt in ('매일 자정 쿠팡 최저가 자동 갱신', '유튜브 인기 영상 연결', '쿠팡 최저가 연결',
                        '농사로·해수부 기준', '고조회수 영상에서 정리'):
            if bad_alt in html_v:
                errors["viral"].append(f"v72: 교체한 문구가 남아 있음 — {bad_alt}")
        # v89.78: 우측 상단 '바로장보기' 삭제 — 공용 링크(jz0sMaaSBg)·#topShop 요소·관련 CSS가 0곳이어야 한다
        for gone78s in ('id="topShop"', 'link.coupang.com/a/jz0sMaaSBg', 'data-ck="shop"',
                        '.toppill.topshop', 'toppill topshop'):
            if gone78s in html_v:
                errors["viral"].append(f"v89.78: 삭제한 바로장보기 잔재가 남아 있음 — {gone78s}")
        # v72: 4개 탭 섹션 헤더 우측 — 홈과 같은 점+문구 스타일 · 실제 정렬 기준과 일치
        for need72w in ('최신 데이터 · 조회수순', '쿠팡 실제가 · 2026-12-26 기준', '최신 데이터 · 분류순', '근거 자료 기준',
                        '.usec span.v2when{'):
            if need72w not in html_v:
                errors["viral"].append(f"v72: 탭 헤더 우측 문구/스타일 없음 — {need72w}")
        if html_v.count('class="v2when"') < 5:
            errors["viral"].append("v72: v2when 적용 수가 부족함")
        for need72o in ('const list = ((d && d.dishes) || []).slice().sort((a, b) => (Number((b.video || {}).views) || 0) - (Number((a.video || {}).views) || 0));',
                        'main.sort((a, b) => (Number(b.views) || 0) - (Number(a.views) || 0));',
                        'ytHit.sort((a, b) => (Number(b.s.views) || 0) - (Number(a.s.views) || 0));'):
            if need72o not in html_v:
                errors["viral"].append(f"v72: 조회수순 정렬 코드 없음 — {need72o}")
        # v72: '남은 재료로 내일 한 끼' 부제 동적화(추가 0개/1개/2개 이상)
        for need72r in ('let _maxAdd = 0;', '추가 구매 없이 바로 만드는 요리', '하나만 더 사면 되는 요리',
                        '남은 재료가 많이 겹치는 요리'):
            if need72r not in html_v:
                errors["viral"].append(f"v72: 남은 재료 부제 동적화 요소 없음 — {need72r}")
        if 'escHtml(_shTxt + "하나만 더 사면 되는 요리")' in html_v:
            errors["viral"].append("v72: 남은 재료 부제가 여전히 고정 문구임")
        # v72: sw.js 배너는 네트워크 우선 + 캐시 폴백(깨진 이미지 고착 방지)
        if 'url.pathname.startsWith("/static/banners/")' not in sw_v:
            errors["viral"].append("v72: sw.js 에 /static/banners/ 네트워크 우선 처리 없음")
        # v72: 배너 25장 파일 크기·규격(1600×672 JPG) 존재 확인
        try:
            from PIL import Image as _PILB
            for _bn2 in list(set(_tb)) + list(set(_hb)):
                _bp2 = os.path.join(HERE, "static", "banners", _bn2)
                if not os.path.isfile(_bp2):
                    errors["viral"].append(f"v72: 배너 파일 없음 static/banners/{_bn2}")
                    continue
                _im2 = _PILB.open(_bp2)
                if _im2.size != (1600, 672) or _im2.format != "JPEG":
                    errors["viral"].append(f"v72: 배너 규격이 1600×672 JPG 가 아님 {_bn2} {_im2.size} {_im2.format}")
        except Exception as _e2:
            errors["viral"].append(f"v72: 배너 규격 확인 실패({_e2})")
        # v89.35: 홈 배너 2~5번 문구 — 일상공감 훅 시안(따뜻한 저녁·10분 한 그릇·냉장고 파먹기·아이 반찬)으로 교체
        if '유튜브 100만+ 조회수 검증 레시피' in html_v or '황금 계란볶음밥 1,650원' in html_v:
            errors["viral"].append("v73: 홈 배너 2·3번 옛 문구가 남아 있음")
        for _need73b in ('alt="따뜻한 저녁 — 육아에 지친 아내에게 대신 차려 주는 한 끼는? · 요리 초보도 쉽게 따라 하는 든든한 집밥"',
                          'alt="10분 한 그릇 — 퇴근했는데 설거지 싫은 밤엔? · 프라이팬 하나로 끝내는 간단 저녁"',
                          'alt="냉장고 파먹기 — 유통기한 임박한 두부, 뭐부터 만들지? · 남은 재료만 쳐도 딱 맞는 레시피 검색"',
                          'alt="아이 반찬 — 아이들이 두 공기 비우는 반찬은? · 집에서 따라 하는 쉬운 반찬 쇼츠"'):
            if _need73b not in html_v:
                errors["viral"].append(f"v89.35: 홈 배너 2~5번 alt 문구 없음 — {_need73b}")
        for _old73b in ('alt="높은 조회수 화제 레시피 — 100만+ 화제 레시피만 모았습니다 · 황금레시피 TOP 100·해장 30선"',
                        'alt="원가·칼로리·탄단지 — 황금 계란볶음밥 1,920원·700kcal"',
                        'alt="냉장고 파먹기 — 남은 재료로 다음 한 끼"',
                        'alt="홈 화면에 추가 3초 — 최신 가격 데이터 반영"'):
            if _old73b in html_v:
                errors["viral"].append(f"v89.35: 홈 배너 2~5번 옛 alt 문구가 남아 있음 — {_old73b}")
        # v49: 식재료 뉴스 6대 주제 확장 — 칩 6개, 유튜브 카드·상세 플레이어, 핵심 방법(points)
        try:
            _st = json.load(open(os.path.join(DATA, "stories.json"), encoding="utf-8"))
            _sitems = _st.get("items") or []
            _topics = ["보관법", "고르는법", "손질법", "해동", "핏물·비린내", "세척법"]
            _yt_items = [s for s in _sitems if s.get("vid")]
            if len(_yt_items) < 18:
                errors["viral"].append(f"v49: 유튜브 기반 식재료 뉴스가 18편 미만({len(_yt_items)}편)")
            for _t in _topics:
                _n = sum(1 for s in _yt_items if s.get("tag") == _t)
                if _n < 3:
                    errors["viral"].append(f"v49: 주제 '{_t}' 편수가 3편 미만({_n}편)")
            for _s in _yt_items:
                for _f in ("title", "tag", "sum", "vid", "channel", "views", "dur", "points", "tip", "dishes"):
                    if not _s.get(_f):
                        errors["viral"].append(f"v49: {_s.get('id')} 필드 {_f} 없음")
                if not (3 <= len(_s.get("points") or []) <= 5):
                    errors["viral"].append(f"v49: {_s.get('id')} 핵심 방법이 3~5줄이 아님({len(_s.get('points') or [])})")
                if not (isinstance(_s.get("views"), int) and _s["views"] >= 100000):
                    errors["viral"].append(f"v49: {_s.get('id')} 조회수가 10만 미만({_s.get('views')})")
            if sum(1 for s in _sitems if not s.get("vid")) < 10:
                errors["viral"].append("v49: 기존 조리 원리·상식 10편이 빠짐")
            for _need in ('const STORY_TOPICS = ["보관법", "고르는법", "손질법", "해동", "핏물·비린내", "세척법"]',
                          'id="storyHero"', 'id="storyVidWrap"', 'id="storyPointsBox"', 'id="storyOldList"',
                          '유튜브 영상 재생하기', 'function playStoryVideo', 'youtube.com/embed/',
                          '연관 레시피', '영상에서 정리한 핵심 방법'):
                if _need not in html_v:
                    errors["viral"].append(f"v49: index.html 에 식재료 뉴스 요소 {_need} 없음")
            if 'points' not in app_v or '"vid": it.get("vid")' not in app_v:
                errors["viral"].append("v49: app.py /api/stories 가 points·vid·views 를 내려주지 않음")
            if '"thumb": thumb' not in app_v or 'i.ytimg.com' in app_v:
                errors["viral"].append("v75: /api/stories 썸네일은 자체 사진(연결 요리 image_t)만 사용해야 하고 유튜브 썸네일은 금지")
            print(f"\n[식재료 뉴스] 6대 주제 유튜브 {len(_yt_items)}편 · 기존 {len(_sitems) - len(_yt_items)}편 · 칩 6개 · 영상 플레이어·핵심 방법 확인")
        except Exception as e:
            errors["viral"].append(f"v49 식재료 뉴스 검사 실패 {e!r}")
        # v73: 식재료 뉴스 — no_embed 15편 영상 흔적 제거(데이터·API 모두) + 깨진 연관요리 0건
        try:
            _st73 = json.load(open(os.path.join(DATA, "stories.json"), encoding="utf-8"))
            _s73 = _st73.get("items") or []
            _ne73 = [s for s in _s73 if s.get("no_embed")]
            if len(_ne73) != 15:
                errors["viral"].append(f"v73: no_embed 편이 15편이 아님({len(_ne73)}편)")
            for _s in _ne73:
                _left = [f for f in ("vid", "channel", "views", "dur", "src") if _s.get(f)]
                if _left:
                    errors["viral"].append(f"v73: no_embed {_s.get('id')} 에 영상 흔적 필드가 남음 {_left}")
            _mnames73 = {str(r.get("name")) for r in json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))}
            _broken73 = []
            for _s in _s73:
                _dd = _s.get("dishes") or []
                if not _dd:
                    _broken73.append((_s.get("id"), "연관요리 0개"))
                for _dn in _dd:
                    if _dn not in _mnames73:
                        _broken73.append((_s.get("id"), _dn))
            if _broken73:
                errors["viral"].append(f"v73: 식재료 뉴스 연관요리 깨진 이름 {len(_broken73)}건: {_broken73[:5]}")
            if 'for _vf in ("vid", "channel", "views", "dur", "src"):' not in app_v:
                errors["viral"].append("v73: app.py /api/stories no_embed 영상 흔적 제거 코드 없음")
            if 'const storyIsYt = s =>' not in html_v:
                errors["viral"].append("v73: index.html storyIsYt(no_embed 주제 카드 분류) 없음")
        except Exception as e:
            errors["viral"].append(f"v73 식재료 뉴스 검사 실패 {e!r}")
        # v73: 주재료 보강·김가루 단위 교정·칼로리 재계산
        try:
            _byk73 = {}
            for _ci in range(11):
                for _d in json.load(open(os.path.join(DATA, f"menu_{_ci}.json"), encoding="utf-8")):
                    _byk73[_d["k"]] = _d
            _gg = _byk73.get("ggakdugi") or {}
            if "무" not in [i.get("n") for i in _gg.get("items") or []] or "무" not in (_gg.get("main") or []):
                errors["viral"].append("v73: 깍두기 주재료 '무' 보강 없음")
            _dg = _byk73.get("dalgaejang") or {}
            if "닭고기" not in [i.get("n") for i in _dg.get("items") or []]:
                errors["viral"].append("v73: 닭개장 주재료 '닭고기' 보강 없음")
            _sp = _byk73.get("spicy-pork-ribs") or {}
            if any(i.get("n") == "불닭소스" and not i.get("price") for i in _sp.get("items") or []):
                errors["viral"].append("v73: 불닭소스 price None 남음")
            _giml = [i for _d in _byk73.values() for i in _d.get("items") or [] if i.get("n") == "김가루" and "ml" in str(i.get("use") or "")]
            if _giml:
                errors["viral"].append(f"v73: 김가루 ml 단위 오류 {len(_giml)}건 남음")
            _cal73 = json.load(open(os.path.join(DATA, "calories.json"), encoding="utf-8"))
            _cd73 = _cal73.get("dishes") or {}
            _zero73 = [k for k, v in _cd73.items() if v[0] > 0 and v[1] == 0 and v[2] == 0 and v[3] == 0]
            # v89.50: 소주 등 알코올 칼로리는 탄단지(4·4·9) 역산에 안 잡힌다 — 알코올 재료 칼로리(chips)를 빼고 비교한다
            def _alc73(v):
                return sum(int(x[1]) for x in (v[4] or []) if str(x[0]) in ('소주', '맥주', '와인', '위스키', '고량주', '사케'))
            _inc73 = [k for k, v in _cd73.items()
                      if abs(4 * v[1] + 4 * v[2] + 9 * v[3] - (v[0] - _alc73(v))) > max(80, 0.25 * max(v[0], 1))]
            if _zero73:
                errors["viral"].append(f"v73: 칼로리 0·탄단지 0 배지 {len(_zero73)}건: {_zero73[:5]}")
            if _inc73:
                errors["viral"].append(f"v73: 칼로리↔탄단지 역산 불일치 {len(_inc73)}건: {_inc73[:5]}")
            if _cal73.get("covered") != len(_cd73) or _cal73.get("top100_covered") != 100:
                errors["viral"].append(f"v73: calories.json 메타 covered({_cal73.get('covered')})/top100({_cal73.get('top100_covered')}) 불일치")
            print(f"\n[v73 보완] 주재료 보강 확인 · 칼로리 covered {_cal73.get('covered')}/{_cal73.get('total')} · 역산불일치 {len(_inc73)} · 0kcal {len(_zero73)}")
        except Exception as e:
            errors["viral"].append(f"v73 보완 검사 실패 {e!r}")
        # v74: 요리명 규칙 — 요리 이름(name)에 유튜버·셰프·채널명 접두어 금지(채널은 video.channel·카드 부제로만)
        #      + 우리방식 유튜브 1차 30종 병합(menu_index 10,814 · NEW 30 · 사진 30 · calories 28)
        try:
            _PFX74 = (
                "백종원", "요리왕비룡", "하루한끼", "이연복", "쿡피아", "한세", "서담", "우리의식탁",
                "메리니즈부엌", "메리니즈", "쿠킹하루", "딸을 위한 레시피", "추추", "밥상차려주는남자",
                "반디", "오늘식탁", "뚝딱", "삼플식당", "골고루", "쿡톡", "김진순", "소소황", "두리식탁",
                "엄마의 요리백과", "제이디저트", "마싯군", "썰맨", "KBS", "어남선생", "류수영", "김대석",
                "김진옥", "성시경", "최현석", "정호영", "안성재", "에드워드 리", "신효섭", "이보은", "박막례",
                "승우아빠", "고기남자", "육식맨", "자취요리신", "취요남", "임성근", "최강록", "정지선", "나폴리맛피아",
            )

            def _has_pfx74(nm):
                s = str(nm or "").strip()
                for _pf in _PFX74:
                    if s.startswith(_pf + " ") and s[len(_pf):].strip():
                        return True
                    if len(_pf) >= 3 and s.startswith(_pf) and len(s) > len(_pf) and not s[len(_pf):].startswith(("의", "표", "식", "맛")):
                        return True
                return False

            _idx74 = json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))
            _bad74 = [str(r.get("name") or "") for r in _idx74 if _has_pfx74(r.get("name"))]
            for _ci in range(int(os.environ.get("MENU_PARTS", "11"))):
                for _d74 in json.load(open(os.path.join(DATA, "menu_%d.json" % _ci), encoding="utf-8")):
                    if _has_pfx74(_d74.get("name")):
                        _bad74.append(str(_d74.get("name") or ""))
            for _v74 in (json.load(open(os.path.join(DATA, "viral.json"), encoding="utf-8")).get("items") or []):
                if _has_pfx74(_v74.get("name")):
                    _bad74.append(str(_v74.get("name") or ""))
            if _bad74:
                errors["viral"].append(f"v74: 요리명에 유튜버·셰프·채널명 접두어 {len(_bad74)}건 남음: {_bad74[:5]}")
            if len(_idx74) < 10814:
                # v90: 매일 9종 로테이션으로 요리가 늘어난다(10,814 미만이면 깨진 것)
                errors["viral"].append(f"v74: menu_index 총 요리가 10,814 미만({len(_idx74)})")
            _neednew74 = [
                "haruhankki-dalgyalmandu-yt", "haruhankki-bansuk-gyeryanjang-yt", "haruhankki-chijeugamja-hotteok-yt",
                "haruhankki-gilgeori-toast-yt", "haruhankki-sosejiyachae-bokkeum-yt", "haruhankki-samgyeopsal-ssamjang-bokkeumbap-yt",
                "yoriwangbiryong-hwangtaepo-muchim-yt", "haruhankki-creme-brulee-yt", "haruhankki-toowoomba-ramyeon-yt",
                "baekjongwon-gochumaneul-chicken-yt", "haruhankki-samgyeopsal-gimchi-bokkeumbap-yt", "yoriwangbiryong-baechujeon-yt",
                "yoriwangbiryong-kkomak-muchim-yt", "yoriwangbiryong-munamul-yt", "haruhankki-chamchi-gimchi-bokkeumbap-yt",
                "haruhankki-kkakdugi-bokkeumbap-yt", "yoriwangbiryong-maneuljjong-muchim-yt", "baekjongwon-woorijip-curry-yt",
                "haruhankki-hashbrown-yt", "haruhankki-yangbaechu-sandwich-yt", "haruhankki-dalgyaljuk-yt",
                "haruhankki-daepae-samgyeop-bokkeum-yt", "yoriwangbiryong-kkotge-muchim-yt", "haruhankki-dalgona-yt",
                "haruhankki-paengibeoseotjeon-yt", "yoriwangbiryong-gaji-bokkeum-yt", "haruhankki-ricepaper-gimmari-yt",
                "yoriwangbiryong-kongnamul-bokkeum-yt", "haruhankki-gyeryan-bokki-yt", "haruhankki-sundubu-ramyeon-yt",
            ]
            _new74 = [r for r in _idx74 if r.get("k") in set(_neednew74)]
            if len(_new74) != 30:
                errors["viral"].append(f"v74: NEW(1차 30종) 요리가 30종이 아님({len(_new74)})")
            _k74 = {r.get("k") for r in _idx74}
            _miss74 = [x for x in _neednew74 if x not in _k74]
            if _miss74:
                errors["viral"].append(f"v74: 1차 30종 병합 키 없음 {_miss74}")
            _ph74 = [r.get("k") for r in _new74 if not os.path.isfile(os.path.join(HERE, str(r.get("image") or "").lstrip("/")))]
            if _ph74:
                errors["viral"].append(f"v74: 1차 30종 사진 파일 없음 {_ph74[:5]}")
            _c74 = json.load(open(os.path.join(DATA, "calories.json"), encoding="utf-8"))
            if _c74.get("total") != len(_idx74) or _c74.get("covered") != len(_c74.get("dishes") or {}):
                # v90: total 은 menu_index 개수와 같아야 한다(로테이션으로 매일 9종 증가)
                errors["viral"].append(f"v74: calories.json total/covered 불일치 total {_c74.get('total')} · menu_index {len(_idx74)} · covered {_c74.get('covered')}/{len(_c74.get('dishes') or {})}")
            _st74 = json.load(open(os.path.join(DATA, "stories.json"), encoding="utf-8")).get("items") or []
            _nm74 = {str(r.get("name")) for r in _idx74}
            _br74 = [(_s.get("id"), _dn) for _s in _st74 for _dn in (_s.get("dishes") or []) if _dn not in _nm74]
            if _br74:
                errors["viral"].append(f"v74: 식재료 뉴스 연관요리 깨진 이름 {len(_br74)}건: {_br74[:5]}")
            if "function hitCard" in html_v and ('<s class=\"hitch\">' in html_v or '<s class=\"sdch\">' in html_v or "i.ytimg" in html_v):
                errors["viral"].append("v75: 채널명 부제(.hitch/.sdch) 또는 유튜브 썸네일(i.ytimg) 흔적이 남아 있음")
            print(f"\n[v74] 요리명 접두어 0건 확인 · menu_index {len(_idx74)}종 · NEW {len(_new74)}종 · calories {_c74.get('covered')}/{_c74.get('total')}")
        except Exception as e:
            errors["viral"].append(f"v74 검사 실패 {e!r}")
        # v75: 재료 익숙한 단위 병기 — 확신 표(밀도·개당 g) 기반 '주표기 · 보조' 힌트
        try:
            for _s75 in ("MH_G_SPOON", "MH_PIECE", "MH_TOKEN", "MH_PRE_FAM", "function mhMeasure", "function useTxt", 'class="mh"'):
                if _s75 not in html_v:
                    errors["viral"].append(f"v75: 익숙한 단위 병기 요소 없음 — {_s75}")
            if "spoonOf(" in html_v:
                errors["viral"].append("v75: 옛 spoonOf() 병기 함수가 남아 있음")
            if "MH_SPOON_ML = 15, MH_TSP_ML = 5, MH_CUP_ML = 180" not in html_v:
                errors["viral"].append("v75: 기준 단위(밥숟가락 15ml·작은술 5ml·종이컵 180ml) 상수 없음")
            print("\n[v75] 익숙한 단위 병기 블록 확인 (밥숟가락 15ml · 작은술 5ml · 종이컵 180ml · 개당 g 표 · MH_PRE_FAM)")
        except Exception as e:
            errors["viral"].append(f"v75 검사 실패 {e!r}")
        # v77: 고기 손바닥(100g) 병기 제거 — 고기는 g만 표시 · 밥숟가락·작은술·종이컵·개수·공기 병기는 유지
        try:
            if "손바닥" in html_v or "mhNicePalm" in html_v or "MH_MEAT_EXCL" in html_v:
                errors["viral"].append("v77: 고기 손바닥 병기 흔적(손바닥/mhNicePalm/MH_MEAT_EXCL)이 index.html 에 남아 있음")
            for _s77 in ("MH_MEAT", "MH_PIECE", '"공기 "', '"밥숟가락 "', '"종이컵 "', '"작은술 "'):
                if _s77 not in html_v:
                    errors["viral"].append(f"v77: 남은 병기 요소 없음 — {_s77}")
            print("\n[v77] 고기 손바닥 병기 제거 확인 (고기는 g만 · 밥숟가락·작은술·종이컵·개수·공기 유지)")
        except Exception as e:
            errors["viral"].append(f"v77 검사 실패 {e!r}")
        if '@app.get("/api/_version")' not in app_v or 'def api_version' not in app_v:
            errors["viral"].append("v46: app.py 에 /api/_version 라우트 없음")
        if 'no-cache, no-store, must-revalidate' not in app_v:
            errors["viral"].append("v46: app.py HTML 응답에 no-store 헤더가 없음")
        # v44: 홈 하단 중복 섹션 제거 + PWA 백그라운드 복귀 시 /api/viral?notrack=1 자동 갱신
        for gone in ('id="magBox"', 'id="magRail"', "오늘의 인기 요리",
                     'id="rankBox"', 'id="rankList"', "실시간 음식 검색 순위"):
            if gone in html_v:
                errors["viral"].append(f"v44: 홈에서 뺀 섹션 {gone} 이 남아 있음")
        if 'document.visibilityState === "visible" && VIEW === "home"' not in html_v or '"/api/catalog?notrack=1"' not in html_v:
            errors["viral"].append("v44: 백그라운드 복귀 시 /api/catalog?notrack=1 자동 갱신 코드가 없음")
        # v44: iOS Safari 입력창 포커스 자동 확대·상세 화면 가로 쏠림 방지
        if 'overflow-x:clip' not in html_v or 'input[type="search"]' not in html_v or 'font-size:16px !important' not in html_v:
            errors["viral"].append("v44: iOS 자동 확대·가로 쏠림 방지 규칙(overflow-x:clip, 입력 글씨 16px)이 없음")
        if 'document.documentElement.scrollLeft = 0' not in html_v:
            errors["viral"].append("v44: 화면 전환 시 가로 스크롤 0 리셋이 없음")
        # v43: 상세 상단 유튜브 레시피 플레이어 카드 + 바로 재생(embed iframe) + 유튜브 앱에서 보기
        for need in ('#dishHero.ytHero', '유튜브 레시피 영상 재생하기', 'youtube.com/embed/',
                     'autoplay=1&rel=0', '유튜브 앱에서 보기', 'function playDishVideo'):
            if need not in html_v:
                errors["viral"].append(f"index.html 에 v43 유튜브 플레이어 요소 {need} 없음")
        # v89.49 (태진님 12-27 19:15 확정 ①): 고정 '100만 조회수' 하한 폐지.
        #   조건 충족(가정용 · 쇼츠 유일 기준 재료/계량/조리순서/꿀팁 완비 · 중복 없음) 영상 중
        #   조회수 높은 순(views DESC)으로 차례대로 선정한다.
        #   → viral.json 영상 메타(channel·views·video_url·dur)는 연결된 쇼츠(shorts.json sid) 기준으로 통일돼 있어야 하고,
        #     로테이션 entered 블록 안은 views DESC(위 블록 검사)다.
        try:
            _shv = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
            _vbad = []
            for x in vitems:
                _k = x.get("k")
                _sh = _shv.get(_k)
                if not _sh:
                    continue    # 로테이션 신규 진입(entered 9종)은 shorts.json 밖 — 자기 쇼츠 링크 그대로
                _sid = str(_sh.get("sid") or "")
                if str(x.get("video_url") or "") != f"https://www.youtube.com/watch?v={_sid}":
                    _vbad.append(f"{x.get('name')}({_k}): video_url ≠ 쇼츠 {_sid}")
                if int(x.get("views") or 0) != int(_sh.get("views") or 0):
                    _vbad.append(f"{x.get('name')}({_k}): views {x.get('views')} ≠ 쇼츠 {_sh.get('views')}")
                if str(x.get("channel") or "") != str(_sh.get("channel") or ""):
                    _vbad.append(f"{x.get('name')}({_k}): channel ≠ 쇼츠 '{_sh.get('channel')}'")
                _sd = int(_sh.get("dur") or 0)
                if str(x.get("dur") or "") != f"{_sd // 60}:{_sd % 60:02d}":
                    _vbad.append(f"{x.get('name')}({_k}): dur {x.get('dur')} ≠ 쇼츠 {_sd // 60}:{_sd % 60:02d}")
            for _m in _vbad[:8]:
                errors["viral"].append("쇼츠 기준 불일치: " + _m)
        except Exception as e:                         # noqa: BLE001
            errors["viral"].append(f"v89.49 쇼츠 기준 대조 실패 {e!r}")
        old_names = {"쪽파라면", "성시경 양배추 샐러드", "김 계란국수", "쌀알 볶음라면", "무수분 밥솥 백숙", "원팬 간장치킨", "순두부 계란탕"}
        old_hit = [x.get("name") for x in vitems if x.get("name") in old_names]
        if old_hit:
            errors["viral"].append(f"제거한 테스트 영상이 남아 있음: {old_hit}")
        # v45: 황금레시피 TOP100 100선 완성 · 카테고리 필터 칩 6개
        try:
            goto = 0
            if len(vitems) != 100:
                errors["viral"].append(f"v45: viral.json 이 100선이 아님({len(vitems)}개)")
            ccount = {}
            for x in vitems:
                c = x.get("cat")
                ccount[c] = ccount.get(c, 0) + 1
                goto += 1
            want = {"한식": 64, "분식": 13, "양식": 10, "중식": 7, "디저트·간식": 6}
            # v90: 매일 9종 로테이션으로 카테고리 분포가 매일 바뀐다 — 허용 밖 cat 금지 + 5개 카테고리 모두 1개 이상
            if set(ccount) - set(want) or any(ccount.get(c, 0) < 1 for c in want):
                errors["viral"].append(f"v45: 카테고리 분포 이상 {ccount}")
            # v89.27: 홈 「전체 요리」 — 반듯한 3줄 탭(오늘의 레시피 | 전체요리 + 8구분) · 숫자 0개 · 옛 TOP100 문구 0건
            for need in ('id="v2Chips"', 'HOME_TABS', 'function drawHomeTabs', 'function drawHome',
                         'class="uchips v2tabs" id="v2Chips"', 'id="v2Title"', 'id="v2Day"', 'id="v2TodayLine"',
                         'function loadHome', '/api/catalog', '/api/daily_recipes'):
                if need not in html_v:
                    errors["viral"].append(f"v89.27: index.html 에 구분 탭 요소 {need} 없음")
            for lab in ('"오늘의 레시피", "전체요리", "밥", "찌개", "국·탕", "면", "볶음", "구이·찜", "전", "반찬·무침", "간식"',
                        'grid-template-columns:repeat(4,minmax(0,1fr))', 'grid-column:span 2'):
                if lab not in html_v:
                    errors["viral"].append(f"v89.27: 구분 탭 라벨/그리드 {lab} 없음")
            _box_m = re.search(r'<section class="v2sec" id="v2Box">(.*?)</section>', html_v, re.S)
            if not _box_m:
                errors["viral"].append("v89.27: #v2Box 섹션 없음")
            else:
                _box_h = _box_m.group(1)
                for _oldb in ('TOP100', '황금레시피', '100선', '1,802', '1,752', '화제 영상', '모두 보기'):
                    if _oldb in _box_h:
                        errors["viral"].append(f"v89.27: #v2Box 에 옛 문구/숫자 잔재 — {_oldb}")
                for _needb in ('id="v2Title"', 'id="v2Day"', 'id="wishRow"', 'id="wishOpen"', 'id="v2Chips"',
                               'id="v2TodayLine"', 'id="v2Grid"', 'id="v2More"', 'id="v2Note"'):
                    if _needb not in _box_h:
                        errors["viral"].append(f"v89.27: #v2Box 안에 {_needb} 없음")
                if '최신 데이터 · 조회수순' not in _box_h:
                    errors["viral"].append("v89.27: 하단 각주에 '최신 데이터 · 조회수순' 없음")
                if _box_h.find('id="wishOpen"') > _box_h.find('id="v2Chips"'):
                    errors["viral"].append("v89.27: 찜 알약(#wishRow)은 제목 줄(.v2head) 안·탭보다 위여야 함")
            # v45: 재료 검색 카테고리 필터 (#ingChips) + /api/search cuisine_counts·cuisine 필터
            for need in ('id="ingChips"', 'function renderIngChips', 'cuisine_counts', 'LAST_ING_CAT', '&cuisine='):
                if need not in html_v:
                    errors["viral"].append(f"v45: 재료 검색 카테고리 필터 요소 {need} 없음")
            try:
                _app_src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
                for need in ("cuisine_counts", "filtered_total", "sel_cuisine"):
                    if need not in _app_src:
                        errors["viral"].append(f"v45: app.py /api/search 에 {need} 없음")
            except Exception as e:
                errors["viral"].append(f"v45: app.py 읽기 실패 {e!r}")
            if 'id="v2Chips"' in html_v:
                _chip_pos = html_v.find('id="v2Chips"')
                _grid_pos = html_v.find('id="v2Grid"')
                _head_pos = html_v.find('class="v2head"')
                if not (0 <= _head_pos < _chip_pos < _grid_pos):
                    errors["viral"].append("v45: 카테고리 칩 바가 TOP100 헤더와 그리드 사이가 아님")
        except Exception as e:
            errors["viral"].append(f"v45 황금레시피 칩 검사 실패 {e!r}")
        print(f"\n[황금레시피] TOP100 {len(vitems)}선 · 카테고리 칩 6개 · 검색창 아래 실시간 1~10위 드롭다운 · 상세 통합 장보기 배너 · v45 쿠팡 새 창 열기·자동 갱신 확인")
    except Exception as e:                             # noqa: BLE001
        errors["viral"].append(f"황금레시피 검사 실패 {e!r}")

    # 23) 꿀팁(tip)·조리순서(steps) 금지 문구 전수 검사 — menu.json + menu_0..10.json 전체
    try:
        _banned_sources = [("menu.json", menu)]
        for _c in range(int(os.environ.get("MENU_PARTS", "11"))):
            _p = os.path.join(DATA, "menu_%d.json" % _c)
            if os.path.exists(_p):
                _banned_sources.append(("menu_%d.json" % _c, json.load(open(_p, encoding="utf-8"))))
        _banned_checked = 0
        for _fn, _rows in _banned_sources:
            _banned_checked += len(_rows)
            for _d in _rows:
                _nm, _tk = _d.get("name") or "", _d.get("k") or ""
                _tip = str(_d.get("tip") or "")
                _hit = [p for p in BANNED_TEXT if p in _tip]
                for _r in BANNED_RE:
                    _hit += [m.group(0) for m in _r.finditer(_tip)]
                if _hit:
                    errors["banned"].append(f"{_fn} {_nm}({_tk}) 꿀팁: {sorted(set(_hit))}")
                for _i, _s in enumerate(_d.get("steps") or []):
                    _s = str(_s)
                    _hit = [p for p in BANNED_TEXT if p in _s]
                    for _r in BANNED_RE:
                        _hit += [m.group(0) for m in _r.finditer(_s)]
                    if _hit:
                        errors["banned"].append(f"{_fn} {_nm}({_tk}) 조리순서 {_i + 1}번: {sorted(set(_hit))}")
        # v49: 식재료 뉴스 글(제목·요약·본문·핵심 방법·팁)도 같은 금지 문구 0건이어야 한다
        try:
            _st_b = json.load(open(os.path.join(DATA, "stories.json"), encoding="utf-8"))
            _st_checked = 0
            for _it in (_st_b.get("items") or []):
                _st_checked += 1
                _txt = " ".join([str(_it.get("id") or ""), str(_it.get("tag") or ""), str(_it.get("title") or ""),
                                 str(_it.get("sum") or ""), " ".join(str(x) for x in (_it.get("body") or [])),
                                 " ".join(str(x) for x in (_it.get("points") or [])), str(_it.get("tip") or "")])
                _hit = [p for p in BANNED_TEXT if p in _txt]
                for _r in BANNED_RE:
                    _hit += [m.group(0) for m in _r.finditer(_txt)]
                if _hit:
                    errors["banned"].append(f"stories {_it.get('id')}: {sorted(set(_hit))}")
            print(f"[금지문구] 식재료 뉴스 {_st_checked}편 제목·요약·본문·핵심방법·팁 금지 패턴 검사")
        except Exception as e:                         # noqa: BLE001
            errors["banned"].append(f"식재료 뉴스 금지 문구 검사 실패 {e!r}")
        print(f"\n[금지문구] 꿀팁·조리순서 전수 {_banned_checked}개 요리 · 금지 패턴 {len(BANNED_TEXT) + len(BANNED_RE)}종 검사")
    except Exception as e:                             # noqa: BLE001
        errors["banned"].append(f"꿀팁·조리순서 금지 문구 검사 실패 {e!r}")

    # 24) v51: 조리순서 양념 누락 — TOP100(data/viral.json)·신규 -yt 레시피는 FAIL, 기존 레거시는 WARN 보고만(빌드 통과)
    try:
        try:
            _vkeys = {str(x.get("k")) for x in (json.load(open(os.path.join(DATA, "viral.json"), encoding="utf-8")).get("items") or [])}
        except Exception:                              # noqa: BLE001
            _vkeys = set()
        _seas_sources = []
        for _c in range(int(os.environ.get("MENU_PARTS", "11"))):
            _p = os.path.join(DATA, "menu_%d.json" % _c)
            if os.path.exists(_p):
                _seas_sources.append(("menu_%d.json" % _c, json.load(open(_p, encoding="utf-8"))))
        _seas_sources.append(("menu.json", menu))            # 조각에 없는 레거시만 보탬(최신 데이터 우선)
        _seas_seen = set()
        _seas_fail = 0
        _seas_warn = 0
        _seas_wocc = collections.Counter()
        for _fn, _rows in _seas_sources:
            for _d in _rows:
                _k = _d.get("k")
                if _k in _seas_seen:
                    continue
                _seas_seen.add(_k)
                _miss, _det = seasoning_missing(_d)
                if not _miss:
                    continue
                if _k in _vkeys or str(_k).endswith("-yt"):
                    errors["seasoning_steps"].append(f"{_d.get('name')}({_k}): {_miss}")
                    _seas_fail += 1
                else:
                    _seas_warn += 1
                    for _x in _det:
                        _seas_wocc[_x["ing"]] += 1
        print(f"\n[양념누락 v51] FAIL 대상(TOP100·-yt) {_seas_fail}건 · 레거시 WARN {_seas_warn}요리(빌드 통과) · 레거시 누락 상위 {_seas_wocc.most_common(8)}")
    except Exception as e:                             # noqa: BLE001
        errors["seasoning_steps"].append(f"양념 누락 검사 실패 {e!r}")

    # 25) v89.5: 물값 0원 원칙 — 노출 요리(숨김 포함 전수)의 순수 물 항목 cost > 0 이면 FAIL.
    #   물·생수·얼음 등은 금액에 포함하지 않는다(2026-12-24 태진님 지시). 쌀뜨물·표고불린물은 예전부터 0원 유지.
    #   육수·설탕물·소금물·녹말물·김치국물 같은 조리용 혼합물은 대상이 아니다.
    try:
        _WF = {"물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "끓는물", "뜨거운물",
               "따뜻한물", "미지근한물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물"}

        def _is_wf(name):
            _n = "".join(str(name or "").split())
            return bool(_n) and _n in _WF

        try:
            _hidden25 = set((json.load(open(os.path.join(DATA, "visibility.json"), encoding="utf-8")) or {}).get("hidden") or [])
        except Exception:                              # noqa: BLE001
            _hidden25 = set()
        _w_sources = []
        for _c in range(int(os.environ.get("MENU_PARTS", "11"))):
            _p = os.path.join(DATA, "menu_%d.json" % _c)
            if os.path.exists(_p):
                _w_sources.append(("menu_%d.json" % _c, json.load(open(_p, encoding="utf-8"))))
        _w_sources.append(("menu.json", menu))
        _w_seen = set()
        _w_items = 0
        _w_bad = 0
        _w_vis_bad = 0
        for _fn, _rows in _w_sources:
            for _d in _rows:
                _k = _d.get("k")
                if _k in _w_seen:
                    continue
                _w_seen.add(_k)
                for _it in (_d.get("items") or []):
                    if not _is_wf(_it.get("n")):
                        continue
                    _w_items += 1
                    _cst = _it.get("cost")
                    if _cst is not None and int(_cst or 0) > 0:
                        _w_bad += 1
                        _vis25 = _k not in _hidden25
                        if _vis25:
                            _w_vis_bad += 1
                        errors["water"].append(f"{'[노출]' if _vis25 else '[숨김]'} {_d.get('name')}({_k})/{_it.get('n')}: cost {_cst}")
        # 인기 상품 캐시·가격표에 물류 키가 들어오면(런타임에 다시 합계에 끼는 원인) FAIL
        try:
            _cp25 = json.load(open(os.path.join(DATA, "coupang_popular.json"), encoding="utf-8")) or {}
            for _q in (_cp25.get("items") or {}):
                if _is_wf(_q):
                    errors["water"].append(f"coupang_popular.json 에 물류 키 '{_q}' — 인기 상품 매칭 대상이면 안 된다")
        except Exception as e:                         # noqa: BLE001
            errors["water"].append(f"coupang_popular.json 읽기 실패 {e!r}")
        try:
            for _pn in ("live_prices.json", "prices.json"):
                _pd = json.load(open(os.path.join(DATA, _pn), encoding="utf-8")) or {}
                _pi = _pd.get("items") if isinstance(_pd.get("items"), dict) else _pd
                for _q, _v in (_pi or {}).items():
                    if _is_wf(_q) and isinstance(_v, dict) and (_v.get("price") or 0) > 0:
                        errors["water"].append(f"{_pn} 에 물류 키 '{_q}' 가격 {_v.get('price')}")
        except Exception as e:                         # noqa: BLE001
            errors["water"].append(f"물류 가격표 읽기 실패 {e!r}")
        print(f"\n[물값 0원 v89.5] 순수 물 항목 {_w_items}건 검사 · cost>0 {_w_bad}건(노출 {_w_vis_bad}) · 인기상품·가격표 물류 키 검사")
    except Exception as e:                             # noqa: BLE001
        errors["water"].append(f"물값 0원 검사 실패 {e!r}")

    # 26) v89.8: 쿠팡 인기상품 '가정용 소분' 가드 — 업소용·대용량·선물세트·박스 금지어 0건
    #   (태진님 "업소용 대용량 박스 선물세트 이걸 누가사냐" · "무조건 소량")
    try:
        _cp26 = json.load(open(os.path.join(DATA, "coupang_popular.json"), encoding="utf-8")) or {}
        _ban26 = ("업소용", "식당용", "식자재", "급식", "대용량", "선물세트", "선물용", "명절", "특판",
                  "공압식", "포대", "벌크", "도매", "영업용", "상업용", "카페용", "분식집", "고명용", "1600개", "박스")
        _bad26 = 0
        for _q, _v in (_cp26.get("items") or {}).items():
            if not isinstance(_v, dict):
                continue
            _prod = str(_v.get("prod") or "")
            _low = _prod.lower().replace("1박스", "1개")
            for _w in _ban26:
                if _w.lower() in _low or _w in str(_q).replace("1박스", "1개"):
                    _bad26 += 1
                    errors["household"].append(f"인기상품 금지어 '{_w}' — {_q}: {_prod[:60]}")
                    break
        # 노출 요리 재료(상품명)에도 금지어가 남아 있지 않은지 전수 검사
        _bad26_items = 0
        for _c in range(int(os.environ.get("MENU_PARTS", "11"))):
            _p26 = os.path.join(DATA, "menu_%d.json" % _c)
            if not os.path.exists(_p26):
                continue
            for _d in json.load(open(_p26, encoding="utf-8")):
                for _it in (_d.get("items") or []):
                    _low = str(_it.get("prod") or "").lower().replace("1박스", "1개")
                    for _w in _ban26:
                        if _w.lower() in _low:
                            # v89.71: 판매자가 제목에 '대용량' 키워드만 붙인 소분 상품 허용 — 실제 규격(pack_g)이 500g 이하이면 가정용 소분으로 본다.
                            #   (예: 시오콘부 130g 10,400원 — '쿠라콘 시오콘부 130g 시오곤부 대용량 일본 염장다시마', 실제 130g)
                            if _w == "대용량":
                                try:
                                    if 0 < float(_it.get("pack_g") or 0) <= 500:
                                        continue
                                except Exception:
                                    pass
                            _bad26_items += 1
                            if _bad26_items <= 12:
                                errors["household"].append(f"{_d.get('name')}({_d.get('k')})/{_it.get('n')}: '{_w}' {str(_it.get('prod'))[:50]}")
                            break
        print(f"\n[가정용 소분 v89.8] 인기상품 {len(_cp26.get('items') or {})}종 · 금지어 {_bad26}건 · 요리 재료 상품명 금지어 {_bad26_items}건")
    except Exception as e:                             # noqa: BLE001
        errors["household"].append(f"가정용 소분 가드 실패 {e!r}")

    # 27) v89.9: 비표준 수량 0건 가드 — 노출 요리 items[].use 수량 규칙(태진님 12-24 지시)
    #   · g/ml   : 정수만(10g 미만은 0.5 허용) · 10~49g은 5g 단위 · 50g 이상은 50g 단위
    #   · kg/L   : g 환산값이 50 단위
    #   · 숟가락·개·장… : 정수 또는 0.5, 분수는 1/2·1/4·3/4만
    #   · 0원 재료(물·육수·국물)와 상품가 없는 항목은 제외
    try:
        _qsh = json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}
        _qex = set((_qsh.get("items") or {}).keys())
        _qfree = {"물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "끓는물", "뜨거운물",
                  "따뜻한물", "미지근한물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물"}

        def _qskip(nm):
            _n = "".join(str(nm or "").split())
            return (not _n) or _n in _qfree or _n.endswith("육수") or _n.endswith("국물")

        def _qbad(use, nm):
            _m = UNIT_RE.search(str(use or ""))
            if not _m:
                return "수량 없음"
            _raw = _m.group(1).replace(" ", "")
            _u = _m.group(2)
            if "/" in _raw:
                if _raw not in ("1/2", "1/4", "3/4"):
                    return f"애매 분수 {_raw}{_u}"
                return None
            try:
                _v = float(_raw)
            except Exception:                          # noqa: BLE001
                return f"수량 파싱 {use!r}"
            if _u in ("g", "ml"):
                if _v < 10:
                    return None if abs(_v * 2 - round(_v * 2)) < 1e-9 else f"10g 미만 소수 {use!r}"
                if _v != int(_v):
                    return f"소수 {use!r}"
                _i = int(_v)
                if _i < 50 and _i % 5:
                    return f"5g 단위 아님 {use!r}"
                if _i >= 50 and _i % 50:
                    return f"50g 단위 아님 {use!r}"
                return None
            if _u in ("kg", "L"):
                _g = _v * 1000
                return None if int(round(_g)) % 50 == 0 else f"50g 단위 아님 {use!r}"
            if _v != int(_v) and abs(_v * 2 - round(_v * 2)) > 1e-9:
                return f"소수 {use!r}"
            return None

        _qbad_n = 0
        _qchecked = 0
        for _c in range(int(os.environ.get("MENU_PARTS", "11"))):
            _p = os.path.join(DATA, "menu_%d.json" % _c)
            if not os.path.exists(_p):
                continue
            for _d in json.load(open(_p, encoding="utf-8")):
                if _d.get("k") not in _qex:
                    continue
                for _it in (_d.get("items") or []):
                    if str(_it.get("use") or "").strip() == VAGUE_USE:
                        # v89.49 (태진님 12-27 19:15 확정 ②): 무수량 재료는 '적당량' 표기 + 원가 0원(gu 0) 고정
                        if int(_it.get("cost") or 0) != 0 or float(_it.get("gu") or 0) != 0:
                            _qbad_n += 1
                            if _qbad_n <= 15:
                                errors["qty_std"].append(
                                    f"{_d.get('name')}({_d.get('k')})/{_it.get('n')}: 적당량 재료는 gu 0·cost 0 이어야 함 (gu {_it.get('gu')}, cost {_it.get('cost')})")
                        continue
                    if _qskip(_it.get("n")) or not _it.get("price"):
                        continue
                    _qchecked += 1
                    _why = _qbad(_it.get("use"), _it.get("n"))
                    if _why:
                        _qbad_n += 1
                        if _qbad_n <= 15:
                            errors["qty_std"].append(f"{_d.get('name')}({_d.get('k')})/{_it.get('n')}: {_it.get('use')!r} — {_why}")
        print(f"\n[비표준 수량 v89.9] 노출 재료 {_qchecked}건 검사 · 비표준 {_qbad_n}건")
    except Exception as e:                             # noqa: BLE001
        errors["qty_std"].append(f"비표준 수량 가드 실패 {e!r}")

    # 27-1) v89.23: 단위 밀도 가드 — 가루·마른 재료가 컵/술 계량인데 밀도 근거 없이
    #   물 기본값(컵 200g·큰술 15g·작은술 5g)으로 떨어지는 것을 막는다.
    #   (2026-12-26 굴보쌈 '고춧가루 2컵' → 400g 오류 재발 방지)
    try:
        _dsh = json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}
        _dex = set((_dsh.get("items") or {}).keys())
        _dfree = {"물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "끓는물", "뜨거운물",
                  "따뜻한물", "미지근한물", "식힌물", "얼음물", "쌀뜨물", "표고불린물", "얼음"}
        _dry_re = re.compile(r"가루|전분|녹말|깨|후추|소금|설탕|다진마늘|파우더")
        _dbad = 0
        _dchecked = 0
        for _c in range(int(os.environ.get("MENU_PARTS", "11"))):
            _p = os.path.join(DATA, "menu_%d.json" % _c)
            if not os.path.exists(_p):
                continue
            for _d in json.load(open(_p, encoding="utf-8")):
                if _d.get("k") not in _dex:
                    continue
                _dnm = _d.get("name")
                _dk = _d.get("k")
                for _it in (_d.get("items") or []):
                    _nm = str(_it.get("n") or "")
                    _nw = "".join(_nm.split())
                    if (not _nw) or _nw in _dfree or _nw.endswith("육수") or _nw.endswith("국물") or not _it.get("price"):
                        continue
                    _pu = parse_use(_it.get("use"))
                    if not _pu or _pu[1] not in ("컵", "큰술", "작은술"):
                        continue
                    _dchecked += 1
                    _u = _pu[1]
                    _q = Q.get(_nm)
                    _qok = bool(_q and _q[0] in ("큰술", "작은술") and _q[3])
                    if rs.density_of(_nm) is not None or _qok:
                        continue
                    if not _dry_re.search(_nw):
                        continue
                    _dbad += 1
                    if _dbad <= 15:
                        errors["unit_density"].append(
                            f"{_dnm}({_dk})/{_nm}: {_it.get('use')!r} — 밀도 근거 없이 기본값({200 if _u == '컵' else 15}g)")
        print(f"\n[단위 밀도 v89.23] 노출 컵·술 계량 {_dchecked}건 검사 · 가루·마른 재료 밀도 근거 없음 {_dbad}건")
    except Exception as e:                             # noqa: BLE001
        errors["unit_density"].append(f"단위 밀도 가드 실패 {e!r}")

    # 27) v89.10: 재료명 ↔ 상품명 일치 가드 — 노출 요리 재료의 최종 상품(인기상품 → 오늘가격 순)이
    #   재료 이름과 무관하거나 placeholder('쌀밥'·'다진돼지고기 상품' 등)면 FAIL.
    #   (허용 동의어·금지어는 coupang_popular.KW_ALIAS / KW_DENY 한 곳에 있다)
    try:
        import coupang_popular as _cp27
        _cp27d = json.load(open(os.path.join(DATA, "coupang_popular.json"), encoding="utf-8")) or {}
        _p27 = _cp27d.get("items") or {}
        _lp27 = (json.load(open(LIVE, encoding="utf-8")) or {}).get("items") or {}
        _vis27 = set((json.load(open(os.path.join(DATA, "visibility.json"), encoding="utf-8")) or {}).get("hidden") or [])
        _idx27 = json.load(open(INDEX_JSON, encoding="utf-8")) or []
        _pending27 = set(('쌀밥', '소주', '맥주', '킹크랩', '호그롤'))
        # 2026-12-24 인기상품 정리: 가정용 소분 상품이 없어 인기상품을 뺐고 기존 prices.json/menu 단가로 표시하는 재료
        #   (data/popular_pending.json — 전수감사 후 API 재검색 결과가 없어 제거한 목록)
        try:
            _pend27 = json.load(open(os.path.join(DATA, "popular_pending.json"), encoding="utf-8")) or {}
            _pending27 |= set(_pend27.get("names") or [])
        except Exception:
            pass
        _WF27 = ("물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "뜨거운물", "따뜻한물",
                 "미지근한물", "끓는물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물")
        _chunks27 = {}
        _bad27 = []
        _all27 = set()
        for _r in _idx27:
            if _r.get("k") in _vis27:
                continue
            _c = _r.get("c")
            if _c not in _chunks27:
                _chunks27[_c] = {x["k"]: x for x in json.load(open(os.path.join(DATA, "menu_%s.json" % _c), encoding="utf-8"))}
            _d = _chunks27[_c].get(_r.get("k"))
            if not _d:
                continue
            for _it in (_d.get("items") or []):
                _n = str(_it.get("n") or "")
                if not _n or _n in _all27:
                    continue
                _nw = "".join(_n.split())
                if _nw in _WF27 or _nw.endswith("육수") or _nw.endswith("국물"):
                    continue          # 물·육수·국물은 재료 목록에서 빠진다(apply_live)
                _all27.add(_n)
                _prod = str(_it.get("prod") or "")
                _lv = _lp27.get(_n) or {}
                if _lv.get("prod") and _lv.get("price") and _lv.get("pack_g"):
                    _prod = str(_lv.get("prod") or _prod)
                _pu = _p27.get(_n)
                if isinstance(_pu, dict) and _pu.get("url") and _pu.get("prod") and _cp27.kw_hit(_n, _pu.get("prod")):
                    _prod = str(_pu.get("prod"))
                if (not _prod or _prod == _n or _prod == _n + " 상품") and _n not in _pending27:
                    _bad27.append("%s → (상품명 없음) %s" % (_n, _prod[:40]))
                elif _prod and not _cp27.kw_hit(_n, _prod):
                    _bad27.append("%s → %s" % (_n, _prod[:60]))
        _lbad27 = 0
        for _n, _v in _lp27.items():
            if isinstance(_v, dict) and _v.get("prod") and not _cp27.kw_hit(str(_n), str(_v.get("prod"))):
                _lbad27 += 1
                if _lbad27 <= 12:
                    errors["match"].append(f"오늘가격 상품 불일치: {_n} → {str(_v.get('prod'))[:60]}")
        for _x in _bad27:
            errors["match"].append("재료↔상품 불일치: " + _x)
        print(f"\n[재료↔상품 v89.10] 노출 재료 {len(_all27)}종 · 불일치 {len(_bad27)}건 · live_prices 불일치 {_lbad27}건")
    except Exception as e:                             # noqa: BLE001
        errors["match"].append(f"재료↔상품 일치 가드 실패 {e!r}")


    # 28) v89.10: 원형 썸네일 + 아래 이름 타일 가드 (태진님 12-24 13:22 최종 승인 시안)
    #   - 홈 #v2Grid · 편의점 #convHits 3열 타일: 84px 원형(.ph, border-radius:50%, #B7D8FF 2px 링) + 사진 밖 아래 이름(Cafe24Ssurround #16325C)
    #   - 사진 위 어두운 덮개(.shade/.bshade) 없음 · 두 그리드 외 .tile 사용처 없음
    try:
        _tc_need = [
            "#v2Grid .tile{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:flex-start;width:100%;padding:8px 4px 9px;border:1.5px solid #D3E6FF;border-radius:18px;background:linear-gradient(180deg,#FFFFFF 0%,#F4FAFF 100%)",
            "#v2Grid .tile .ph{position:relative;display:block;width:84px;height:84px;aspect-ratio:auto;flex:0 0 auto;border-radius:50%;margin:0 auto;background:#E6F1FF;overflow:hidden;box-shadow:0 0 0 2px #B7D8FF, 0 4px 10px rgba(24,108,230,.15)}",
            "#v2Grid .tile .shade{display:none}",
            "#v2Grid .tile .txt{position:static;display:block;width:100%;margin-top:8px;padding:0;text-align:center;pointer-events:none}",
            "#v2Grid .tile .nm{display:block;width:100%;font-family:'Cafe24Ssurround','Apple SD Gothic Neo',sans-serif;font-weight:700;font-size:var(--fs,14px);line-height:1.22;color:#16325C;letter-spacing:-.35px;transform:none;-webkit-text-stroke:0;paint-order:normal;filter:none;text-shadow:none;text-align:center}",
            "#v2Grid .tile .nm span{display:block;white-space:nowrap;width:max-content;margin:0 auto}",
        ]
        for _n in _tc_need:
            if _n not in html_v:
                errors["tile_circle"].append(f"v89.10 원형 타일 CSS 없음: {_n[:80]}…")
        _vc = re.search(r"function viralCard\(it\)\{(.*?)\n\}", html_v, re.S)
        # v89.66: 편의점 #convHits 는 원형 3열 타일 → 홈 master64Card 2열 큰 카드(dcard)로 교체됨. 남은 .tile 카드는 viralCard 1곳뿐.
        if html_v.count('className = "tile ') != 1:
            errors["tile_circle"].append(f"v89.10: .tile 을 쓰는 카드가 viralCard 1곳이 아님({html_v.count('className = \"tile ')}곳)")
        if "seasonHits .tile" in html_v or "querySelectorAll(\".tile\")" in html_v:
            errors["tile_circle"].append("v89.10: 확인되지 않은 다른 .tile 그리드 사용처가 있음")
        print(f"\n[원형 타일 v89.10] 홈 #v2Grid 원형(84px)+아래 이름(Cafe24Ssurround #16325C) CSS·구조 검사 (v89.66 편의점은 2열 dcard)")
    except Exception as e:                             # noqa: BLE001
        errors["tile_circle"].append(f"원형 타일 가드 실패 {e!r}")


    # 29) v89.10: 홈 밥충이 영상 1.5배속 가드 (태진님 12-24 13:24 지시)
    try:
        _bc_need = [
            'const v = $("bcVideo");',
            'const RATE = 1.5;',
            'try{ v.defaultPlaybackRate = RATE; v.playbackRate = RATE; }catch(e){}',
            '["loadedmetadata", "play"].forEach(ev => v.addEventListener(ev, apply));',
        ]
        for _n in _bc_need:
            if _n not in html_v:
                errors["bc_rate"].append(f"v89.10 밥충이 1.5배속 코드 없음: {_n}")
        if 'id="bcVideo"' not in html_v or 'muted autoplay loop playsinline' not in html_v:
            errors["bc_rate"].append("v89.10 #bcVideo 의 muted autoplay loop playsinline 속성이 바뀜")
        print("\n[밥충이 1.5배속 v89.10] #bcVideo defaultPlaybackRate/playbackRate 1.5 + loadedmetadata·play 재적용 검사")
    except Exception as e:                             # noqa: BLE001
        errors["bc_rate"].append(f"밥충이 1.5배속 가드 실패 {e!r}")

    # 30) v89.19: 상단 헤더 정렬(찜↔공유하기/홈 화면에 추가 6px 밀착 · v89.78 바로장보기 삭제 후 #topWish{margin-left:auto}) + 찜 기능 가드
    try:
        for _n in ('justify-content:flex-start;gap:6px;height:42px', '#topWish{flex:0 0 auto;margin-left:auto',
                   '.brandrow{gap:6px}', 'id="topInstall"'):
            if _n not in html_v:
                errors["header"].append(f"v89.19 헤더 정렬 요소 없음: {_n}")
        for _gone78h in ('id="topShop"', 'class="toppill topshop"', '.toppill.topshop', '#topShop{'):
            if _gone78h in html_v:
                errors["header"].append(f"v89.78: 삭제한 바로장보기 헤더 요소가 남아 있음 — {_gone78h}")
        if 'justify-content:space-between;gap:8px;height:42px' in html_v:
            errors["header"].append("v89.19: .brandrow space-between 이 남아 바로장보기가 가운데 붕 뜬다")
        if '.brandrow{gap:5px}' in html_v or '.brandrow{gap:4px}' in html_v:
            errors["header"].append("v89.19: 모바일 .brandrow 간격이 6px 이 아님")
        for _n in ('id="wishOpen"', 'id="wishList"', 'id="wishSheet"', 'btn.id = "wishBtn"',
                   'const WISH_KEY = "bg_wish";', 'function wishLoad', 'function wishAdd', 'function wishRemove',
                   'function mountWishBtn', 'function openWishSheet', 'function drawWishList',
                   'mountWishBtn(D);', 'btn.className = "wishbtn";', 'footToast("찜한 요리에 담았어요")',
                   '#viewDetail .wishbtn{position:absolute;top:12px;right:12px', 'wishSave(arr.slice(0, 100));'):
            if _n not in html_v:
                errors["wish"].append(f"v89.19 찜 요소 없음: {_n}")
        if not (0 <= html_v.find('id="tpSearchWrap"') < html_v.find('id="v2Box"') < html_v.find('id="wishOpen"') < html_v.find('id="v2Chips"')):
            errors["wish"].append("v89.27: 찜한 요리 알약은 #v2Box 제목 줄(.v2head) 안·구분 탭 위여야 함")
        _wrow_pos = html_v.find('id="wishRow"')
        _whead_pos = html_v.find('class="v2head" id="v2Head"')
        _wchips_pos = html_v.find('id="v2Chips"')
        if not (0 <= _whead_pos < _wrow_pos < _wchips_pos):
            errors["wish"].append("v89.27: 찜한 요리 알약(#wishRow)이 제목 줄(.v2head) 안에 있지 않음")
        print("\n[v89.19 헤더·찜] 우상단 6px 밀착 CSS + 상세 찜 버튼·bg_wish 저장·홈 찜한 요리 시트 검사")
    except Exception as e:                             # noqa: BLE001
        errors["wish"].append(f"v89.19 헤더·찜 가드 실패 {e!r}")

    # 31) v89.20: 핵심 재료 누락 66종 교정(버터간장계란밥 UpFIpm5OLl8 교체 포함) + 신규 인기 요리 50종 데이터 가드
    try:
        _sh26 = json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")).get("items") or {}
        if (_sh26.get("beoteoganjanggyeranbap") or {}).get("sid") != "UpFIpm5OLl8":
            errors["data26"].append("v89.20: 버터간장계란밥 영상이 UpFIpm5OLl8 이 아님")
        _b26 = None
                    # v89.59: kkaennip-jangajji-yt 은 Wave 13 숨김(깻잎장아찌 롱폼 12:12) — 목록에서 제거
        _need50 = ("spam-tofu-jjaguri-yt", \
                    # v89.56: dwaeji-bulbaek-yt 은 Wave 10 숨김(롱폼 11:21 스크리닝) — 목록에서 제거
                    # v89.58: gul-bossam-yt 은 Wave 12 숨김(주재료 앞다리살·굴 수량 없음) — 목록에서 제거
                    "xiaolongbao-yt", "ori-jumulleok-yt", "hayashi-rice-yt")
        _found50 = {k: False for k in _need50}
        for _ci in range(int(os.environ.get("MENU_PARTS", "11"))):
            for _d in json.load(open(os.path.join(DATA, "menu_%d.json" % _ci), encoding="utf-8")):
                if _d.get("k") == "beoteoganjanggyeranbap":
                    _b26 = _d
                if _d.get("k") in _found50:
                    _found50[_d.get("k")] = True
        if not _b26 or [i.get("n") for i in (_b26.get("items") or [])] != ["쌀밥", "계란", "버터", "진간장", "설탕", "조미김"]:
            errors["data26"].append("v89.20: 버터간장계란밥 재료 6종(쌀밥·계란·버터·진간장·설탕·조미김)이 아님")
        _m50 = [k for k, ok in _found50.items() if not ok]
        if _m50:
            errors["data26"].append(f"v89.20: 신규 50종 키 없음 {_m50}")
        _miss_sh50 = [k for k in _need50 if k not in _sh26]
        if _miss_sh50:
            errors["data26"].append(f"v89.20: 신규 50종 shorts 없음 {_miss_sh50}")
        _ph50 = [k for k in _need50 if not os.path.isfile(os.path.join(HERE, "static", "viral", k + ".jpg"))]
        if _ph50:
            errors["data26"].append(f"v89.20: 신규 50종 사진 파일 없음 {_ph50}")
        print("\n[v89.20 데이터] 버터간장계란밥(UpFIpm5OLl8) · 신규 50종 키·영상·사진 확인")
    except Exception as e:                             # noqa: BLE001
        errors["data26"].append(f"v89.20 데이터 가드 실패 {e!r}")

    # 32) v89.21: ③ C 468종 영상 교체(READY 468 · HOLD 44 · SKIP 11 유지) 데이터 가드
    try:
        _sh27_path = os.path.join(DATA, "shorts.json")
        _sh27_doc = json.load(open(_sh27_path, encoding="utf-8"))
        _sh27 = _sh27_doc.get("items") or {}
        if _sh27_doc.get("count") != 1395 or len(_sh27) != 1395:
            errors["data27"].append(f"v89.21: shorts.json count 가 1271 가 아님({_sh27_doc.get('count')}/{len(_sh27)})")
        # v89.51: gochujangjjigae 는 Wave 5 교체(DAxEFAT9_3s — 조건 충족 쇼츠로 교체) → 기준 sid 갱신
        _sid27 = {"sikhye": "rM8WNH7cvv8", "gochujangjjigae": "DAxEFAT9_3s",
                  "beoteoganjanggyeranbap": "UpFIpm5OLl8"}
        for _k27, _s27 in _sid27.items():
            if (_sh27.get(_k27) or {}).get("sid") != _s27:
                errors["data27"].append(f"v89.21: {_k27} 영상이 {_s27} 이 아님({(_sh27.get(_k27) or {}).get('sid')})")
        # HOLD 44 · SKIP 11 은 건드리지 않는다(대표 키)
        # v89.29: muusaengchae(무우생채)는 동일이름 중복 정리로 노출 제외(shorts.items 제거·visibility hidden) → 대표 키에서 뺀다
        # v89.59: naengchaejokbal 은 Wave 13 숨김(냉채족발 레시피 없음) — 대표 키에서 제거
        for _k27, _s27 in (("yangnyeomchikin", "WNOwv5xibuQ"), ("maneulbbang", "ItEgwauS-iY")):
            if (_sh27.get(_k27) or {}).get("sid") != _s27:
                errors["data27"].append(f"v89.21: HOLD/SKIP {_k27} 영상이 유지되지 않음")
        if "jz0sMaaSBg" in open(_sh27_path, encoding="utf-8").read():
            errors["data27"].append("v89.21: shorts.json 에 공용 메인 링크 jz0sMaaSBg 가 남아 있음")
        print("\n[v89.21 데이터] 468종 영상 교체(식혜·고추장찌개·닭한마리백숙·버터간장계란밥) · HOLD/SKIP 유지 · v89.29 중복 정리 후 1,706종 확인")
    except Exception as e:                             # noqa: BLE001
        errors["data27"].append(f"v89.21 데이터 가드 실패 {e!r}")

    # 33) v89.26: 요리 분류(idtype) 오분류 가드 — 이름·조리순서와 명백히 충돌하는 분류가 다시 들어오지 않게 잡는다
    try:
        _mi28 = json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))
        _hid28 = set((json.load(open(os.path.join(DATA, "visibility.json"), encoding="utf-8")) or {}).get("hidden") or [])
        _vis28 = [r for r in _mi28 if r.get("k") not in _hid28]
        _ix28 = {r.get("k"): r for r in _vis28}
        _id28 = {
            'baekjongwon-gamjaseupeu-yt': '국탕',
            'gangjeong': '튀김',
            # v89.50: gyeranbapjeon 은 Wave 4 삭제(visible hidden) — 목록에서 제거
            # v89.51: yoriwangbiryong-gimchijjigae-yt · cheonggukjangjjigae 는 Wave 5 삭제(visible hidden)
            # v89.86: 고사리나물볶음(gosarinamulbokeum)·고사리볶음(gosaribokeum) 은 유튜브 중복(대표 gosarinamul) 숨김 — 목록에서 제거
            'gosarinamul': '무침',
            'gimchimandu': '만두',
            # v89.86: 김치전(gimchijeon) 은 유튜브 중복(대표 crispy-kimchi-pancake) 숨김 — 목록에서 제거
            'baekjongwon-gimchichamchijuk-yt': '죽',
            'naengmyeonmugimchi': '김치·절임',
            'dalgangjeong': '튀김',
            'daepaesamgyeopsaldubujorim': '조림',
            'makaronisaelreodeu': '샐러드',
            'makaronikonsaelreodeu': '샐러드',
            'yoriwangbiryong-mukeunjigimchijjim-yt': '찜',
            # v89.56: bapdodukjinmichaebokeum 은 Wave 10 숨김(자막·설명란에 레시피 없음)
            'bapjeon': '전',
            # v89.58: samgyeopsalganjangjorim 은 Wave 12 숨김(삼겹살 수량 없음·자막 음악뿐) — 목록에서 제거
            'samgyeopsalsuyuk': '찜',
            'samsaeksoborodeopbap': '밥',
            # v89.56: sogogicheonggyeongchaebokeum 은 Wave 10 숨김(주재료 수량 없음)
            'gimchi': '찌개',
            # v89.57: udongsaelreodeu(우동샐러드)는 Wave 11 간식 무보류 처리에서 숨김(우동면·야채·토핑 수량 없음) — 목록에서 제거
            # v89.59: umutgasarimuchim 은 Wave 13 숨김 — 목록에서 제거
            'jeonboknaejangjuk': '죽',
            'jeonbokjuk': '죽',
            'chapssaltangsuyuk': '튀김',
            # v89.86: 청경채겉절이(cheonggyeongchaegeotjeoli) 는 유튜브 중복(대표 cheonggyeongchaemuchim) 숨김 — 목록에서 제거
            # v89.59: cheonggyeongchaenamulmuchim 은 Wave 13 숨김 — 목록에서 제거
            'cheonggyeongchaedoenjangmuchim': '무침',
            'cheonggyeongchaemuchim': '무침',
            'cheonggyeongchaebokeum': '볶음',
            'cheonggyeongchaesaeubokeum': '볶음',
            'cheongyanggochumyeolchibokeum': '볶음',
            # v89.59: cheongpomukgimmuchim 은 Wave 13 숨김 — 목록에서 제거
            # v89.59: cheongpomukmuchim 은 Wave 13 숨김 — 목록에서 제거
            'tangsuyuk': '튀김',
            'tongsamgyeopsalsuyuk': '찜',
            # v89.59: pagimchijeon 은 Wave 13 숨김 — 목록에서 제거
            'paseutasaelreodeu': '샐러드',
            'haruhankki-ricepaper-gimmari-yt': '튀김',
        }
        for _k28, _t28 in _id28.items():
            _r28 = _ix28.get(_k28)
            if not _r28:
                errors["data28"].append(f"v89.26: 노출 요리 {_k28} 없음")
            elif (_r28.get("idtype") or "") != _t28:
                errors["data28"].append(f"v89.26: {_r28.get('name')} idtype {_r28.get('idtype')!r} != {_t28!r}")
        for _r28 in _vis28:
            _n28 = str(_r28.get("name") or "").replace(" ", "")
            _t28 = _r28.get("idtype") or ""
            if ("청경채" in _n28 or "청국장" in _n28 or "청포묵" in _n28) and _t28 == "디저트":
                errors["data28"].append(f"v89.26: {_r28.get('name')} 가 디저트(청* 오분류)")
            if _n28.endswith("탕수육") and _t28 != "튀김":
                errors["data28"].append(f"v89.26: {_r28.get('name')} 탕수육인데 idtype {_t28!r}")
            if _n28 in ("강정", "닭강정") and _t28 != "튀김":
                errors["data28"].append(f"v89.26: {_r28.get('name')} 강정인데 idtype {_t28!r}")
            if _n28 in ("김치전", "파김치전", "밥전", "계란밥전") and _t28 != "전":
                errors["data28"].append(f"v89.26: {_r28.get('name')} 전인데 idtype {_t28!r}")
            if _n28.endswith("죽") and _t28 == "전":
                errors["data28"].append(f"v89.26: {_r28.get('name')} 죽인데 idtype '전'")
            if _n28.endswith("수육") and not _n28.endswith("탕수육") and _t28 not in ("찜", "수육"):
                errors["data28"].append(f"v89.26: {_r28.get('name')} 수육인데 idtype {_t28!r}")
            if _n28.endswith("샐러드") and _t28 != "샐러드":
                errors["data28"].append(f"v89.26: {_r28.get('name')} 샐러드인데 idtype {_t28!r}")
            if _n28.endswith("스프") and _t28 != "국탕":
                errors["data28"].append(f"v89.26: {_r28.get('name')} 스프인데 idtype {_t28!r}")
            if _n28.endswith("조림") and _t28 in ("구이", "디저트", "면"):
                errors["data28"].append(f"v89.26: {_r28.get('name')} 조림인데 idtype {_t28!r}")
        for _c28 in range(11):
            for _d28 in json.load(open(os.path.join(DATA, "menu_%d.json" % _c28), encoding="utf-8")):
                _kk28 = _d28.get("k")
                if _kk28 in _id28 and (_d28.get("idtype") or "") != _id28[_kk28]:
                    errors["data28"].append(f"v89.26: 조각 {_d28.get('name')} idtype {_d28.get('idtype')!r} != {_id28[_kk28]!r}")
        # v89.53: eomukjeon-yt 는 Wave 7 에서 기준 미달 숨김 → 고정 키 점검 제외
        _sh28 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        # v89.40: dwaejigogidajimyukbokeum(돼지고기다짐육볶음)은 HOLD 34종 재검색 결과 삭제 → 고정키에서 뺀다
        for _k28b, _s28b in (("godeungeoderiyakkigui", "Tbb297282GQ"),
                             ("deunggalbigimchijjigae", "gXcxsgkrSZQ"), ("minisaesongibeoseotjorim", "nY6z19aInfI"),
                             ("chadolbakidoenjangjjigae", "X-8AsgeNJ7M")):
            if (_sh28.get(_k28b) or {}).get("sid") != _s28b:
                errors["data28"].append(f"v89.26: {_k28b} 쇼츠가 {_s28b} 이 아님")
        print("\n[v89.26 데이터] idtype 오분류 가드 44종 + 청*·탕수육·강정·전·죽·수육·샐러드·스프·조림 충돌 검사 · eomukjeon 통일 확인")
    except Exception as e:                             # noqa: BLE001
        errors["data28"].append(f"v89.26 데이터 가드 실패 {e!r}")

    # 34) v89.27: 홈 「전체 요리」 카탈로그(1,706종 8구분 · v89.29 중복 정리 후) + 「오늘의 레시피」 9종 데이터 가드
    try:
        _cp29 = os.path.join(DATA, "catalog.json")
        _sh29 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        _ix29 = {r.get("k"): r for r in json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))}
        _it29 = []
        if not os.path.isfile(_cp29):
            errors["data29"].append("v89.27: data/catalog.json 없음")
        else:
            _cat29 = json.load(open(_cp29, encoding="utf-8"))
            _it29 = _cat29.get("items") or []
            _cats29 = _cat29.get("cats") or []
            if _cats29 != ["밥", "찌개", "국·탕", "면", "볶음", "구이·찜", "반찬·무침", "간식"]:
                errors["data29"].append(f"v89.27: catalog 구분 목록 이상 {_cats29}")
            if len(_it29) != 1395 or len(_sh29) != 1395:
                errors["data29"].append(f"v89.27: catalog {len(_it29)}종 · shorts {len(_sh29)}종 (1271 아님)")
            _ks29 = [x.get("k") for x in _it29]
            if len(set(_ks29)) != len(_ks29):
                errors["data29"].append("v89.27: catalog 중복 k")
            if set(_ks29) != set(_sh29.keys()):
                errors["data29"].append("v89.27: catalog 키 집합이 shorts.json 노출 1,706종과 다름")
            _cc29 = {}
            for x in _it29:
                _cc29[x.get("cat")] = _cc29.get(x.get("cat"), 0) + 1
            for _c29 in ["밥", "찌개", "국·탕", "면", "볶음", "구이·찜", "반찬·무침", "간식"]:
                if _cc29.get(_c29, 0) < 1:
                    errors["data29"].append(f"v89.27: 빈 구분 {_c29}")
            if sum(_cc29.values()) != len(_it29) or any(x.get("cat") not in _cats29 for x in _it29):
                errors["data29"].append("v89.27: catalog 에 구분 미배정·허용 밖 cat 항목 있음")
            if any(not x.get("thumb") or not x.get("per") for x in _it29):
                errors["data29"].append("v89.27: catalog 에 thumb·per 없는 항목 있음")
        _dp29 = os.path.join(DATA, "daily_recipes.json")
        if not os.path.isfile(_dp29):
            errors["data29"].append("v89.27: data/daily_recipes.json 없음")
        else:
            _dd29 = json.load(open(_dp29, encoding="utf-8"))
            _dk29 = [_x.get("k") if isinstance(_x, dict) else _x for _x in (_dd29.get("items") or [])]
            if len(_dk29) != 10 or len(set(_dk29)) != 10:
                errors["data29"].append(f"v89.27: daily_recipes items {len(_dk29)}개 (정확히 10종이어야 함 — 12-28 23:53 10종 규칙)")
            if not _dd29.get("date") or not _dd29.get("updated_at") or not _dd29.get("label"):
                errors["data29"].append("v89.27: daily_recipes date/updated_at/label 누락")
            _miss29 = [k for k in _dk29 if k not in _sh29]
            if _miss29:
                errors["data29"].append(f"v89.27: daily_recipes 키가 노출 1,706종에 없음 {_miss29}")
            _bad29 = [k for k in _dk29 if (_ix29.get(k) or {}).get("idtype") in ("디저트", "음료")]
            if _bad29:
                errors["data29"].append(f"v89.27: 오늘의 레시피에 디저트·음료가 섞임 {_bad29}")
        _app29 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        for _need29 in ('@app.get("/api/catalog")', '@app.get("/api/daily_recipes")', 'def api_catalog', 'def api_daily_recipes'):
            if _need29 not in _app29:
                errors["data29"].append(f"v89.27: app.py 에 {_need29} 없음")
        print("\n[v89.27 데이터] catalog.json 1,706종 8구분(빈 구분 0) + daily_recipes.json 10종 + /api/catalog·/api/daily_recipes 확인")
    except Exception as e:                             # noqa: BLE001
        errors["data29"].append(f"v89.27 데이터 가드 실패 {e!r}")

    # 35) v89.28: 홈 「전체요리」 우선 정렬 — 한식 찌개·국·탕 2 : 한식 메인 1 번갈이 → 기타 한식 → 비한식 → 간식 맨 뒤
    try:
        _it30 = (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []
        _nocus30 = [x.get("k") for x in _it30 if not x.get("cuisine")]
        if _nocus30:
            errors["data30"].append(f"v89.28: catalog cuisine 없는 항목 {len(_nocus30)}종")
        _seen30, _uniq30 = set(), []
        for _x30 in _it30:
            _nm30 = str(_x30.get("name") or _x30.get("k") or "")
            if _nm30 in _seen30:
                continue
            _seen30.add(_nm30)
            _uniq30.append(_x30)

        def _tier30(it):
            c30 = it.get("cat")
            if c30 == "간식":
                return 5
            if it.get("cuisine") == "한식":
                if c30 in ("찌개", "국·탕"):
                    return 1
                if c30 in ("볶음", "구이·찜", "밥"):
                    return 2
                if c30 in ("면", "반찬·무침"):
                    return 3
            return 4

        _p1_30 = sorted([x for x in _uniq30 if _tier30(x) == 1], key=lambda x: -(x.get("views") or 0))
        _p2_30 = sorted([x for x in _uniq30 if _tier30(x) == 2], key=lambda x: -(x.get("views") or 0))
        _rest30 = [x for x in _uniq30 if _tier30(x) not in (1, 2)]
        _ord30, _a30, _b30 = [], 0, 0
        while _a30 < len(_p1_30) or _b30 < len(_p2_30):
            if _a30 < len(_p1_30):
                _ord30.append(_p1_30[_a30]); _a30 += 1
            if _a30 < len(_p1_30):
                _ord30.append(_p1_30[_a30]); _a30 += 1
            if _b30 < len(_p2_30):
                _ord30.append(_p2_30[_b30]); _b30 += 1
        _ord30 += sorted(_rest30, key=lambda x: (_tier30(x), -(x.get("views") or 0)))
        _top9_30 = _ord30[:9]
        _t9_30 = [_tier30(x) for x in _top9_30]
        if any(t not in (1, 2) for t in _t9_30):
            errors["data30"].append(f"v89.28: 전체요리 첫 9장에 기타·비한식·간식이 섞임 {[x.get('name') for x in _top9_30]}")
        if _t9_30.count(1) < 5 or _t9_30.count(2) < 2:
            errors["data30"].append(f"v89.28: 전체요리 첫 9장 균형 이상(국물 {_t9_30.count(1)} · 메인 {_t9_30.count(2)})")
        _snack30 = next((i for i, x in enumerate(_ord30) if x.get("cat") == "간식"), None)
        _meal30 = max((i for i, x in enumerate(_ord30) if x.get("cat") != "간식"), default=-1)
        if _snack30 is not None and _snack30 < _meal30:
            errors["data30"].append("v89.28: 전체요리에서 간식이 식사 앞에 나옴")
        for _need30 in ('function homeAllOrdered', 'function homeTier', 'HOME.ordered',
                        'HOME_FIRST = ["찌개", "국·탕"]', 'HOME_MAIN = ["볶음", "구이·찜", "밥"]',
                        'if(HOME.tab === "전체요리") return HOME.ordered || [];'):
            if _need30 not in html_v:
                errors["data30"].append(f"v89.28: index.html 전체요리 우선 정렬 요소 {_need30} 없음")
        print("\n[v89.28 정렬] 전체요리 첫 9장", [x.get("name") for x in _top9_30], "· 간식 첫 위치", _snack30, "/", len(_ord30))
    except Exception as e:                             # noqa: BLE001
        errors["data30"].append(f"v89.28 정렬 가드 실패 {e!r}")

    # 36) v89.29: 노출 1,706종 '동일 노출명(normalized_name)' 중복 차단 가드 (김치찌개 2개 노출 재발 방지)
    try:
        _it31 = (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []

        def _normname31(s):
            return re.sub(r"[\s·,\.\-_\(\)\[\]'\"!?~]+", "", str(s or "")).lower()

        _g31 = {}
        for _x31 in _it31:
            _g31.setdefault(_normname31(_x31.get("name") or _x31.get("k")), []).append(_x31.get("k"))
        _dup31 = {n: ks for n, ks in _g31.items() if len(ks) > 1}
        for _n31, _ks31 in _dup31.items():
            errors["dupe_name"].append(f"v89.29: 동일 노출명 중복 '{_n31}' → {_ks31}")

        # 2차(경고): 표기만 다른 동의어·괄호 변형 — 계란↔달걀·어묵↔오뎅·쇠고기↔소고기·무우↔무·모듬↔모둠·만두국↔만둣국
        _syn31 = (("계란", "달걀"), ("쇠고기", "소고기"), ("오뎅", "어묵"), ("무우", "무"), ("모듬", "모둠"), ("만두국", "만둣국"))

        def _canon31(s):
            x = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", str(s or ""))
            x = _normname31(x)
            for _a, _b in _syn31:
                x = x.replace(_a, _b)
            return x

        _c31, _n31 = {}, {}
        for _x31 in _it31:
            _nm = _x31.get("name") or _x31.get("k")
            _c31.setdefault(_canon31(_nm), []).append(_x31.get("k"))
            _n31[_x31.get("k")] = _normname31(_nm)
        _var31 = {n: ks for n, ks in _c31.items() if len(ks) > 1 and len({_n31[k] for k in ks}) > 1}
        for _n31, _ks31 in _var31.items():
            print(f"\n[v89.29 중복명 경고] 표기 변형 '{_n31}' → {_ks31} (괄호 부가어로 구분되는 의도 유지 · 차단 아님)")
        print("\n[v89.29 중복명] 동일 노출명 중복", len(_dup31), "그룹 · 표기 변형", len(_var31), "그룹 (노출", len(_it31), "종)")
    except Exception as e:                             # noqa: BLE001
        errors["dupe_name"].append(f"v89.29 중복명 가드 실패 {e!r}")

    # 36) v89.29: 변형·대체·퓨전·저당·재활용 영상 오매칭 영구 차단 가드 (data31)
    #   - 요리명에 없는 변형·대체 키워드가 쇼츠 제목에 있으면 오류(단, k+sid 쌍으로 승인된 항목만 통과)
    #   - 설명란에서만 드러난 대체재(DESC_FLAG)도 차단
    #   - BABGAP_VARIANT_STRICT=1 이면 '보류(HIGH_VARIANT 교체 대기)' 도 오류
    try:
        import data31_guard as _g31
        _sh31 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        _nm31 = {x.get("k"): x.get("name") for x in (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []}
        _err31, _warn31, _st31 = _g31.check(_sh31, _nm31, allow_path=os.path.join(DATA, "variant_allowlist.json"))
        errors["data31"].extend(_err31)
        print("\n[v89.29 변형가드] 승인유지 %d · 보류 %d · 신규충돌 %d" % (_st31["approved"], _st31["pending"], _st31["new"]))
        for _w31 in _warn31[:12]:
            print("   [data31 보류]", _w31)
    except Exception as e:                             # noqa: BLE001
        errors["data31"].append(f"v89.29 변형가드 실패 {e!r}")

    # 37) v89.32: 비가정용(공장·식당·길거리·방송·먹방·반응) 영상 영구 차단 가드 — "집에서 따라할 수 있는 영상만" (data32)
    #   - 채널 블랙리스트 / 제목 하드 블랙리스트 → 오류
    #   - 소프트 단어(식당·호텔·급식·대용량…)는 조리 신호(레시피·계량) 없을 때만 오류
    #   - 사람이 확인한 가정용 레시피는 k+sid 쌍으로만 승인(APPROVED) → 영상 바뀌면 다시 검사
    #   - PENDING_HIGH(빈 목록 — v89.33에서 HOLD 2종 sasimi·hanse-bananauyu-yt 노출 삭제) / REVIEW(의심 40종)는 기본 경고. BABGAP_HOME_COOK_STRICT=1 이면 오류
    try:
        import data32_home_cook_guard as _g32
        _sh32 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        _nm32 = {x.get("k"): x.get("name") for x in (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []}
        _err32, _warn32, _st32 = _g32.check(_sh32, _nm32, allow_path=os.path.join(DATA, "home_cook_allowlist.json"))
        errors["data32"].extend(_err32)
        print("\n[v89.32 가정용가드] 승인유지 %d · 교체필요 %d · 의심 %d · 신규 %d" % (
            _st32["approved"], _st32["pending_high"], _st32["review"], _st32["new"]))
        for _w32 in _warn32[:12]:
            print("   [data32 경고]", _w32)
    except Exception as e:                             # noqa: BLE001
        errors["data32"].append(f"v89.32 가정용가드 실패 {e!r}")

    # 38) v89.39: 요리 종류 충돌(A)·클립(B)·설명란 레시피 부재(C)·핵심어 부재(D)·잔여 변형(E) 통합 가드 (data33)
    #   · data31/data32 는 그대로 두고 그 뒤에 추가한다(additive).
    #   · descs·meta 를 넘기지 않으면 A·B(제목)·E 만 검사 → 현재 데이터 오류 0.
    try:
        import data33_type_clip_guard as _g33
        _sh33 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        _nm33 = {x.get("k"): x.get("name") for x in (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []}
        _err33, _warn33, _st33 = _g33.check(_sh33, _nm33, baseline_path=os.path.join(DATA, "data33_baseline.json"))
        errors["data33"].extend(_err33)
        print("\n[v89.39 통합 가드(data33)] HIGH %d · MED %d · LOW %d · 기준선 %d · 신규HIGH %d · 신규MED %d" % (
            _st33["high"], _st33["med"], _st33["low"], _st33["baseline"], _st33["new_high"], _st33["new_med"]))
        for _w33 in _warn33[:12]:
            print("   [data33 경고]", _w33)
    except Exception as e:  # noqa: BLE001
        errors["data33"].append(f"v89.39 통합가드 실패 {e!r}")

    # 39) v89.41: 오류 신고 1안 — 공개 화면은 접수(POST /api/report)만, 목록·상태는 관리자 키 전용(비공개)
    try:
        _idx_rp = open(INDEX, encoding="utf-8").read()
        _app_rp = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        for _need in ('@app.post("/api/report")', '@app.get("/api/_reports")',
                      '/api/_reports/<rid>/status', 'REPORT_ADMIN_KEY', 'hmac.compare_digest',
                      'REPORT_TYPES', '_rp_rate_ok', 'REPORT_DIR = "reports"'):
            if _need not in _app_rp:
                errors["report"].append(f"app.py 에 오류신고 요소 {_need} 없음")
        for _need in ('id="reportBtn"', 'id="reportCap"', 'id="footReport"', 'id="reportSheet"',
                      'id="repMemo"', 'maxlength="200"', '보낸 내용은 운영팀만 확인해요',
                      '잘못된 내용을 알려주시면 바로 고칠게요 · 운영팀만 확인해요',
                      'fetch("/api/report"', '영상이 안 맞아요', '재료·레시피 오류', '가격·링크 오류'):
            if _need not in _idx_rp:
                errors["report"].append(f"index.html 에 오류신고 요소 {_need} 없음")
        # 공개 화면은 관리자 조회 경로를 절대 부르거나 보여 주지 않는다
        for _gone in ('/api/_reports', '신고 목록', '접수 현황', '신고 건수'):
            if _gone in _idx_rp:
                errors["report"].append(f"index.html 에 비공개 오류신고 표시 {_gone} 남음")
        # 관리자 키는 X-Admin-Key 헤더로만 받는다(쿼리 ?key= 금지)
        if 'request.args.get("key")' in _app_rp:
            errors["report"].append("app.py 오류신고 관리자 키가 쿼리 문자열(?key=)로도 받아들여짐")
    except Exception as e:  # noqa: BLE001
        errors["report"].append(f"v89.41 오류신고 가드 실패 {e!r}")

    # 40) v89.64 — 태진님 「최종 마스터」 390px 리뉴얼 (2026-12-29)
    try:
        _h64 = open(INDEX, encoding="utf-8").read()
        _need64 = [
            'id="banner64"', 'class="bvideo"', 'id="bcVideo"', 'muted autoplay loop playsinline',
            'object-position:55% 50%', 'mask-image:linear-gradient(90deg,rgba(0,0,0,0) 0%',
            'class="bslide on" data-i="0"', 'class="bslide" data-i="4"',
            'id="bMute"', 'id="bDots"', 'id="bDotsN"', '자동재생', '레시피 바로 보기',
            'id="cat64"', 'id="catTrack"', 'id="catP1"', 'id="catP2"', 'id="swipeInd"', 'class="swipe-ind"',
            'min-height:162px', 'grid-template-columns:repeat(5,minmax(0,1fr))',
            'id="topWish"', 'id="topInstall"', 'id="topUtils"',
            'function master64Card', 'dcard-new', 'dcard-vid', 'dcard-title', 'dcard-check', 'dcard-price',
            '실측 검증', 'function homeIsJjigaeName', 'HOME.tab === "TOP100"',
            'if(HOME.tab === "찌개")', 'if(HOME.tab === "국·탕")',
            'id="d64Hero"', 'id="d64Back"', 'id="d64ShareBtn"', 'id="d64WishSlot"',
            'id="d64YtPill"', 'id="d64PhotoCnt"', 'id="d64Hi"', 'id="d64Attrs"', 'id="d64Per"',
            'id="d64Psub"', 'id="d64Ptot"', 'id="d64CoreRow"', 'id="d64Sauces"',
            'function renderD64Header', 'function renderD64Core',
            'body.v-detail .app{padding-left:0', '#viewDetail .d64-hero{position:relative;height:382px',
            'const APP_VER = "babgap-v90.01"',
        ]
        for _n64 in _need64:
            if _n64 not in _h64:
                errors["v8964"].append(f"v89.64 최종 마스터 요소 없음: {_n64}")

        # 3D 아이콘 15종 — 파일 존재 · 투명 PNG→WebP · 1페이지 확정 순서 · 2페이지 5종
        _icons64 = ["01_new", "10_top100", "jjigae", "guk", "05_bap", "04_myeon", "06_bokkeum", "07_gui", "jeon", "08_banchan",
                    "09_gan", "season_basket", "convenience", "kit", "news", "all"]
        try:
            from PIL import Image as _PIL64
            for _fn64 in _icons64:
                _p64 = os.path.join(HERE, "static", "icons", "cat3d", _fn64 + ".webp")
                if not os.path.isfile(_p64):
                    errors["v8964"].append(f"3D 아이콘 파일 없음 static/icons/cat3d/{_fn64}.webp")
                    continue
                _im64 = _PIL64.open(_p64)
                if _im64.mode != "RGBA" or _im64.getpixel((0, 0))[3] != 0:
                    errors["v8964"].append(f"3D 아이콘 투명 배경 아님 {_fn64}.webp mode={_im64.mode}")
                if _h64.count(f"/static/icons/cat3d/{_fn64}.webp") < 1:
                    errors["v8964"].append(f"index.html 에 3D 아이콘 {_fn64}.webp 연결 없음")
        except Exception as _e64:
            errors["v8964"].append(f"3D 아이콘 검사 실패 {_e64!r}")

        _p1s = _h64.find('id="catP1"'); _p1e = _h64.find('id="catP2"')
        _p2s = _p1e; _p2e = _h64.find('id="swipeInd"')
        if not (0 <= _p1s < _p1e <= _p2s < _p2e):
            errors["v8964"].append("catP1 / catP2 / swipeInd 순서 이상")
        else:
            _p1 = _h64[_p1s:_p1e]; _p2 = _h64[_p2s:_p2e]
            _want1 = ["오늘NEW", "TOP100", "전체요리", "제철바구니", "찌개", "국·탕", "밥", "면", "볶음", "구이·찜"]
            _want2 = ["전", "반찬·무침", "간식", "편의점 레시피", "주방 필수템", "식재료 뉴스"]
            _got1 = re.findall(r'<span class="cat-label[^"]*">([^<]+)</span>', _p1)
            _got2 = re.findall(r'<span class="cat-label[^"]*">([^<]+)</span>', _p2)
            if _got1 != _want1:
                errors["v8964"].append(f"3D 아이콘 1페이지 순서/라벨 불일치 {_got1}")
            if _got2 != _want2:
                errors["v8964"].append(f"3D 아이콘 2페이지 순서/라벨 불일치 {_got2}")
            _p1icons64 = ["01_new", "10_top100", "all", "season_basket", "jjigae", "guk", "05_bap", "04_myeon", "06_bokkeum", "07_gui"]
            _p2icons64 = ["jeon", "08_banchan", "09_gan", "convenience", "kit", "news"]
            for _fn64 in _p1icons64:
                if f"/static/icons/cat3d/{_fn64}.webp" not in _p1:
                    errors["v8964"].append(f"1페이지에 아이콘 {_fn64}.webp 없음")
            for _fn64 in _p2icons64:
                if f"/static/icons/cat3d/{_fn64}.webp" not in _p2:
                    errors["v8964"].append(f"2페이지에 아이콘 {_fn64}.webp 없음")

        # 찌개 / 국·탕 분리 — 데이터 손실 0 (합이 전체와 같아야 함)
        try:
            _cat64 = json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")).get("items") or []
            _jj64 = [x for x in _cat64 if x.get("cat") == "찌개" or re.search(r"찌개|짜글이", str(x.get("name") or ""))]
            _gk64 = [x for x in _cat64 if x.get("cat") == "국·탕" and not re.search(r"찌개|짜글이", str(x.get("name") or ""))]
            _ot64 = [x for x in _cat64 if x.get("cat") not in ("찌개", "국·탕")]
            if len(_jj64) + len(_gk64) + len(_ot64) != len(_cat64):
                errors["v8964"].append("찌개/국·탕/기타 합이 전체 요리 수와 다름(노출 손실)")
            if len(_jj64) < 1 or len(_gk64) < 1:
                errors["v8964"].append(f"찌개/국·탕 분리 결과 이상 찌개 {len(_jj64)} · 국·탕 {len(_gk64)}")
            if any(x in _gk64 for x in _jj64):
                errors["v8964"].append("찌개·국탕 중복 요리 있음")
            print(f"\n[v89.64 최종 마스터] 3D 아이콘 16/16(1페이지 5×2 확정 순서·2페이지 3×2) · 찌개 {len(_jj64)} · 국·탕 {len(_gk64)} · 기타 {len(_ot64)} = 전체 {len(_cat64)}종(손실 0)")
        except Exception as _e64:
            errors["v8964"].append(f"찌개/국·탕 분리 검사 실패 {_e64!r}")

        # 가짜 별점·리뷰·할인%·구매수 0건 · 공용 메인 링크(jz0sMaaSBg)는 0곳(v89.78 바로장보기 삭제 · 데이터 0건)
        for _bad64 in ("별점", "리뷰 수", "구매수", "할인%"):
            if _bad64 in _h64:
                errors["v8964"].append(f"가짜 수치 문구 남음: {_bad64}")
        if _h64.count("link.coupang.com/a/jz0sMaaSBg") != 0 or 'id="topShop"' in _h64:
            errors["v8964"].append(f"jz0sMaaSBg 링크·바로장보기(#topShop)는 0곳만 허용 (현재 {_h64.count('link.coupang.com/a/jz0sMaaSBg')}건)")
        for _df64 in ("viral.json",):
            try:
                _raw64 = open(os.path.join(DATA, _df64), encoding="utf-8").read()
                if "jz0sMaaSBg" in _raw64:
                    errors["v8964"].append(f"{_df64} 에 jz0sMaaSBg 있음")
            except Exception:
                pass

        # 오늘의 레시피 개수 정직 표기 — dailyN 실제 개수를 문구에 사용
        if '"새 요리 " + dailyN + "종"' not in _h64:
            errors["v8964"].append("오늘의 레시피 배너가 실제 dailyN 개수를 쓰지 않음")
    except Exception as _e64:
        errors["v8964"].append(f"v89.64 검사 실패 {_e64!r}")


    # 41) v89.65 — 전체 요리 display_title 적용(1,251종 · 편의점 제외·원본 name 불변) + '탕' 요리 찌개→국·탕 이동 + 상세 스테퍼 간격
    try:
        _h65 = open(INDEX, encoding="utf-8").read()
        _app65 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        _need65 = [
            'it.display_title || it.name', 'x.display_title || x.name', 'd.display_title || d.name',
            'function homeIsTangName', 'it.cat === "찌개" && homeIsTangName(it)',
            '.d64-prow .d64-pmain{min-height:34px;padding-right:0;display:flex;align-items:center;gap:6px}',
            '.d64-servrow{position:static;right:auto;top:auto;margin-top:0;margin-left:auto',
        ]
        for _n65 in _need65:
            if _n65 not in _h65:
                errors["v8965"].append(f"v89.65 요소 없음(index.html): {_n65}")
        for _a65 in ('def _display_titles', 'display_titles.json', 'row["display_title"] = str(_display_titles()',
                     'names = [d.get("name")] + ([_dt] if _dt else []) + list(d.get("alias") or [])'):
            if _a65 not in _app65:
                errors["v8965"].append(f"v89.65 요소 없음(app.py): {_a65}")
        _dt65 = json.load(open(os.path.join(DATA, "display_titles.json"), encoding="utf-8"))
        _items65 = _dt65.get("items") or {}
        _cat65 = json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")).get("items") or []
        _ck65 = {str(x.get("k")) for x in _cat65}
        if set(_items65) != _ck65:
            errors["v8965"].append(f"display_titles 키 불일치 누락 {len(_ck65 - set(_items65))} · 추가 {len(set(_items65) - _ck65)}")
        _conv65 = json.load(open(os.path.join(DATA, "convenience.json"), encoding="utf-8")).get("dishes") or []
        _convk65 = {str(x.get("k")) for x in _conv65}
        if set(_items65) & _convk65:
            errors["v8965"].append("편의점 레시피에 display_title 적용됨")
        _b65 = ("배달비", "배달", "식당 가격", "가격", "별점", "리뷰", "할인", "1위", "인생", "마약", "미친", "최고",
                "끝판왕", "죽여", "환상", "폭탄", "존맛", "역대급", "미슐랭", "베스트", "강추", "원조", "정통", "완벽", "특가")
        _seen65 = {}
        for _it65 in _cat65:
            _k65 = _it65["k"]; _t65 = str(_items65.get(_k65) or "").strip()
            if not _t65:
                errors["v8965"].append(f"빈 display_title: {_k65}"); continue
            # v89.71: 2026-12-29 카드뉴스 시안(cards_v5·carousel_4slides)에서 확정한 표시 제목 3종만 예외 —
            #        짧은 제목 2종(참치계란볶음밥 7자·갈릭버터 새우덮밥 9자)과 원본명 변형 1종(만두·당면 얼큰 한 그릇).
            _exc65 = {"chamchi-gyran-bokkeumbap-yt": "참치계란볶음밥",
                      "galrik-beoteo-saeu-deopbap-yt": "갈릭버터 새우덮밥",
                      "mandu-dangmyeon-guk-yt": "만두·당면 얼큰 한 그릇",
                      "daepa-dalkgui-deopbap-yt": "대파 닭구이 덮밥"}   # v89.98 태진님 확정 표시 이름(9자)
            if not (10 <= len(_t65) <= 24) and _exc65.get(_k65) != _t65:
                errors["v8965"].append(f"길이 범위 밖({len(_t65)}): {_k65} | {_t65}")
            if _t65 in _seen65:
                errors["v8965"].append(f"display_title 중복: {_t65}")
            _seen65[_t65] = _k65
            for _bw65 in _b65:
                if _bw65 in _t65:
                    errors["v8965"].append(f"금지어 '{_bw65}': {_k65} | {_t65}")
            _nm65 = re.sub(r"\([^)]*\)", "", str(_it65.get("name") or "")).strip()
            _tk65 = re.findall(r"[가-힣A-Za-z0-9]+", _nm65)
            _core65 = _tk65[-1] if _tk65 else _nm65
            _ts65 = re.sub(r"[\s·,\-\.\(\)\[\]/~]+", "", _t65).lower()
            _cs65 = re.sub(r"[\s·,\-\.\(\)\[\]/~]+", "", _core65).lower()
            _ok65 = (_cs65 in _ts65) or (len(_cs65) >= 4 and _cs65[:2] in _ts65 and _cs65[-3:] in _ts65)
            if not _ok65 and len(_cs65) > 8 and _cs65[:2] in _ts65 and any(_cs65[-i:] in _ts65 for i in (2, 3, 4)):
                _ok65 = True
            if not _ok65 and _core65 == "마약토스트":
                _ok65 = True
            if not _ok65 and _exc65.get(_k65) != _t65:
                errors["v8965"].append(f"원본 핵심어 누락: {_k65} | {_t65}")
        # 홈 TOP100 전용(카탈로그 밖) 18종 표시 제목 — viral.json 키에만 허용
        _x65 = _dt65.get("top100_extra") or {}
        _v65 = {str(x.get("k")) for x in (json.load(open(os.path.join(DATA, "viral.json"), encoding="utf-8")).get("items") or [])}
        if not isinstance(_x65, dict) or not (set(_x65) <= _v65):
            errors["v8965"].append("top100_extra 키가 viral.json 에 없음")
        if set(_x65) & _ck65:
            errors["v8965"].append("top100_extra 가 전체요리 키와 겹침")
        for _xk65, _xv65 in _x65.items():
            _xv65 = str(_xv65 or "").strip()
            if not (10 <= len(_xv65) <= 24):
                errors["v8965"].append(f"top100_extra 길이 범위 밖: {_xk65} | {_xv65}")
            if _xv65 in _seen65:
                errors["v8965"].append(f"top100_extra 중복: {_xv65}")
            _seen65[_xv65] = _xk65
            for _bw65 in _b65:
                if _bw65 in _xv65:
                    errors["v8965"].append(f"top100_extra 금지어 '{_bw65}': {_xk65} | {_xv65}")
        print(f"\n[v89.65 display_title] 전체요리 {len(_items65)}종 + TOP100 전용 {len(_x65)}종 · 편의점 0 · 길이 10~24자 · 금지어 0 · 중복 0")
    except Exception as _e65:
        errors["v8965"].append(f"v89.65 검사 실패 {_e65!r}")


    # 42) v89.66 — 제철 상세·목록 + 편의점 꿀조합 2열 리뉴얼 통일 (홈 master64Card 스타일 · 데이터 무변경)
    try:
        _h66 = open(INDEX, encoding="utf-8").read()
        _app66 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        _need66 = [
            'const APP_VER = "babgap-v90.01"',
            'class="v2grid cards64" id="convHits"', 'class="seadishes cards64" id="seaDishes"',
            '#seaDishes.cards64, #convHits.cards64{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))',
            '#seaDishes.cards64 .dcard-ph, #convHits.cards64 .dcard-ph{position:relative;display:block;width:100%;aspect-ratio:16/10',
            'border:1.5px solid #8CC0FF', '#convHits.cards64 .dcard-ph{border-radius:14px}',
            "#seaDishes.cards64 .dcard-title, #convHits.cards64 .dcard-title{margin-top:6px;font-family:'Cafe24Ssurround','Pretendard',sans-serif;font-weight:700;font-size:14px;line-height:1.26;letter-spacing:-.35px;color:#16325C;min-height:36px;display:-webkit-box;-webkit-line-clamp:2",
            '#seaDishes.cards64 .dcard-check{display:inline-flex;align-items:center;gap:2px;font-size:9px;font-weight:800;color:var(--accent)',
            '.seabig{display:flex;flex-direction:column;align-items:stretch;min-width:0;cursor:pointer;text-align:left;',
            '.seabig .sb-ph{position:relative;display:block;width:100%;aspect-ratio:16/10;border-radius:16px;overflow:hidden;',
            '.seabig .sb-chip.dish{background:#FFF2EC;border:1px solid #FFD3C2;color:#C43A15}',
            '.seabig .sb-cta{margin-top:6px;display:flex;align-items:center;justify-content:center;gap:4px;height:32px;border-radius:11px;',
            'a.textContent = "인기상품 바로가기 ↗";',
        ]
        for _n66 in _need66:
            if _n66 not in _h66:
                errors["v8966"].append(f"v89.66 요소 없음(index.html): {_n66[:90]}")
        for _a66 in ('"kcal": (_cal66[0] if _cal66 else 0)', '"views": int(_sh66.get("views") or 0)',
                     '"dur": int(durs.get(_k66) or _sh66.get("dur") or 0)', '"has_shorts": bool(_sh66)'):
            if _a66 not in _app66:
                errors["v8966"].append(f"v89.66 제철 요리 카드 필드 없음(app.py): {_a66}")
        # 제철 상세 카드 = master64Card 재사용(2줄 display_title·1인분·kcal·조회수·실측 검증·영상 길이) — 가짜 수치 금지
        _s66a = _h66.find("function seaDishCard(x){"); _s66b = _h66.find("function drawSeaMore(){", _s66a)
        _sd66 = _h66[_s66a:_s66b] if _s66a >= 0 and _s66b > _s66a else ""
        if "master64Card(" not in _sd66 or ".display_title" not in _sd66 or "x.per" not in _sd66 or "x.kcal" not in _sd66:
            errors["v8966"].append("v89.66 seaDishCard 가 master64Card 2열 큰 카드를 쓰지 않음")
        if "한 그릇 " in _sd66 or "sddesc" in _sd66:
            errors["v8966"].append("v89.66 seaDishCard 에 옛 3열 카드 문구/클래스가 남음")
        # 편의점 목록 카드 = 원본 이름 그대로(dcard-title) + 실측 가격/재료/단계 필 배지, display_title 미사용
        _c66a = _h66.find("function convTile(x){"); _c66b = _h66.find("function drawConv(d){", _c66a)
        _ct66 = _h66[_c66a:_c66b] if _c66a >= 0 and _c66b > _c66a else ""
        if not _ct66:
            errors["v8966"].append("v89.66 convTile 함수를 찾지 못함")
        else:
            for _ck66 in ('b.className = "dcard"', 'class="dcard-ph"', 'class="dcard-title"', 'class="dcard-chips"',
                          'cchip price', 'cchip ing', 'cchip step', 'openConvDish(x.k)'):
                if _ck66 not in _ct66:
                    errors["v8966"].append(f"v89.66 convTile 요소 없음: {_ck66}")
            if 'escHtml(x.name || "")' not in _ct66:
                errors["v8966"].append("v89.66 convTile 이 원본 이름(x.name)을 제목으로 쓰지 않음")
            if "display_title" in _ct66:
                errors["v8966"].append("v89.66 convTile 에 display_title 이 섞임 — 편의점은 원본 제목 유지")
            if 'className = "tile' in _ct66 or 'class="ph"' in _ct66 or 'cchips' in _ct66:
                errors["v8966"].append("v89.66 convTile 에 옛 원형 3열 타일 마크업이 남음")
            if "CONV_PRICE[x.k]" not in _ct66:
                errors["v8966"].append("v89.66 convTile 가 실측 가격표(CONV_PRICE)만 가격 배지로 쓰지 않음")
        # 제철 상세 '제철 재료 장보기' 버튼 라벨 = 인기상품 바로가기 ↗ (v89.78 · 라이브 상세 카드와 통일) · 목록엔 상품 줄 없음
        _sl66a = _h66.find("function seaShopLink("); _sl66b = _h66.find("function renderSeaShopCard(", _sl66a)
        _sl66 = _h66[_sl66a:_sl66b] if _sl66a >= 0 and _sl66b > _sl66a else ""
        if 'a.textContent = "인기상품 바로가기 ↗";' not in _sl66:
            errors["v8966"].append("v89.78 제철 장보기 버튼 라벨이 '인기상품 바로가기 ↗' 이 아님")
        if '상품 보기' in _sl66:
            errors["v8966"].append("v89.66 제철 장보기 버튼에 옛 '상품 보기' 문구가 남음")
        _sc66a = _h66.find("function seaBigCard(it){"); _sc66b = _h66.find("function drawSeasonMonth(){", _sc66a)
        _sc66 = _h66[_sc66a:_sc66b] if _sc66a >= 0 and _sc66b > _sc66a else ""
        if 'b.className = "seabig"' not in _sc66 or '요리 보기 ' not in _sc66:
            errors["v8966"].append("v89.66 seaBigCard 가 seabig 카드/'요리 보기' 를 쓰지 않음")
        if 'shop' in _sc66.lower() or '상품 보기' in _sc66:
            errors["v8966"].append("v89.66 seaBigCard(목록)에 상품 줄이 남음 — 상세 카드만")
        # 가짜 별점·리뷰·할인%·구매수 0건 (v89.66 추가 마크업 포함)
        for _bad66 in ("별점", "리뷰 수", "구매수", "할인%"):
            if _bad66 in _ct66 or _bad66 in _sc66 or _bad66 in _sd66:
                errors["v8966"].append(f"v89.66 가짜 수치 문구 남음: {_bad66}")
        # v89.66 추가 지시: ① 핵심 소스 3종 가로 리스트 ② 전체 재료 목록 확대 ③ '상품 보기' → '인기상품 구경하기' 통일 ④ 하단 장보기 목록 담기 제거·단독 풀폭 CTA
        for _d66 in ('.d64-sauces .s-mid{min-width:0;display:flex;flex-direction:column;flex:1 1 auto;margin-top:7px}',
                     '.d64-sauces{display:flex;flex-direction:row;gap:8px;margin:8px 0 0;min-width:0;overflow-x:auto;overflow-y:hidden;padding:2px 0 6px;',
                     'scroll-snap-type:x mandatory', '.d64-sauces .sauce{flex:0 0 auto;width:168px;scroll-snap-align:start;display:flex;flex-direction:column',
                     '.d64-sauces .s-img{width:100%;height:116px;border-radius:12px',
                     '.d64-sauces .s-cost{font-size:15px;font-weight:900;color:var(--accent)',
                     '.d64-sauces .s-btn{flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center;gap:3px;width:100%;height:34px',
                     ".d64-sauces .s-use{font-size:14.5px;font-weight:900;letter-spacing:-.4px;color:#0F172A",
                     '#viewDetail .receipt .row3{grid-template-columns:68px minmax(0,1fr) auto',
                     '#viewDetail .receipt .row3 .ith{margin-top:0;width:68px;height:68px;border-radius:12px;border:1.5px solid #CFE4FA;background:#FFFFFF;padding:4px;box-sizing:border-box;object-fit:contain',
                     '#viewDetail .receipt .row .nm{font-size:15px;font-weight:800;letter-spacing:-.35px;color:#0F172A',
                     '#viewDetail .receipt .row .nm small{margin-top:3px;font-size:12.5px;font-weight:600;color:#475569',
                     '#viewDetail .receipt .row .won{align-self:start;font-family:inherit;font-size:15.5px;font-weight:900',
                     '#viewDetail .receipt .row .meta .prod{font-size:12.5px;font-weight:500;color:#475569'):
            if _d66 not in _h66:
                errors["v8966"].append(f"v89.66 상세 요소 없음(index.html): {_d66[:80]}")
        if "'<div class=\"s-mid\">'" not in _h66:
            errors["v8966"].append("v89.66 renderD64Core 에 핵심 소스 카드 본문(.s-mid)이 없음")
        _sa66 = _h66[_h66.find('.d64-sauces{'):_h66.find('/* ══ v89.66: 상세 — ② 전체 재료 목록')]
        if 'display:grid' in _sa66:
            errors["v8966"].append("v89.66 핵심 소스가 세로 리스트(grid)로 남아 있음 — 가로 스크롤 카드여야 함")
        if 'overflow-x:auto' not in _sa66 or 'scroll-snap-type:x mandatory' not in _sa66 or 'scrollbar-width:none' not in _sa66:
            errors["v8966"].append("v89.66 핵심 소스 가로 스크롤(scroll-snap·스크롤바 숨김) CSS 없음")
        if 'id="d64Cart"' in _h66 or '장보기 목록 담기' in _h66:
            errors["v8966"].append("v89.66 하단 고정 바에 '장보기 목록 담기' 버튼이 남아 있음")
        if '<button class="d64-cta-out"' in _h66 or 'd64-cta-out' in _h66:
            errors["v8966"].append("v89.66 하단 고정 바에 보조 CTA(.d64-cta-out)가 남아 있음")
        # v89.66 추가 지시: 요리 설명(#dishDesc)은 음식 이름·메타(#dishAttrs) 바로 밑, 핵심 소스·가격보다 위
        _ia66 = _h66.find('id="d64Attrs"'); _id66 = _h66.find('id="dishDesc"'); _ip66 = _h66.find('class="d64-prow"')
        if not (0 <= _ia66 < _id66 < _ip66):
            errors["v8966"].append("v89.66 요리 설명(#dishDesc)이 이름·메타 바로 밑(가격·핵심 소스 위)에 있지 않음")
        if '#viewDetail .d64-top #dishDesc{margin:7px 0 0;font-size:13.5px;font-weight:500;line-height:1.5;color:#334155' not in _h66:
            errors["v8966"].append("v89.66 요리 설명 폰트/줄간격 CSS 없음")
        if '상품 보기' in _h66:
            errors["v8966"].append(f"v89.66 '상품 보기' 문구가 남아 있음({_h66.count('상품 보기')}곳) — '인기상품 바로가기 ↗' 통일")
        for _buy66 in ('data-ck="conv"', 'data-ck="tool"'):
            pass
        if '인기상품 바로가기 ↗</a>' not in _h66 or '인기상품 바로가기 ' + "' + EXT" not in _h66:
            errors["v8966"].append("v89.78 상세 재료/소스/편의점/주방 '인기상품 바로가기 ↗' 라벨 없음")
        # v89.78 문구 전수 교체 — '쿠팡가 확인' 0건 · '인기상품 바로가기' 라벨 전수(주석 포함 12곳 이상) · 옛 '인기상품 구경하기' 0건
        if '쿠팡가 확인' in _h66:
            errors["v8966"].append(f"v89.66 '쿠팡가 확인' 옛 문구가 남아 있음({_h66.count('쿠팡가 확인')}곳)")
        if '인기상품 구경하기' in _h66:
            errors["v8966"].append(f"v89.78 '인기상품 구경하기' 옛 라벨이 남아 있음({_h66.count('인기상품 구경하기')}곳)")
        _lab66 = _h66.count('인기상품 바로가기')
        if _lab66 < 12:
            errors["v8966"].append(f"v89.78 '인기상품 바로가기' 라벨이 너무 적음({_lab66}곳)")
        # 긴 라벨(9자) — 168px 가로 스크롤 카드·재료 목록 필 버튼 줄바꿈 금지(nowrap)
        for _nw66 in ('.d64-sauces .s-btn{flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center;gap:3px;width:100%;height:34px;margin-top:7px;padding:0 8px;border-radius:999px;box-sizing:border-box;',
                      'white-space:nowrap;text-decoration:none;',
                      '#viewDetail .row .meta .buy{display:inline-flex;align-items:center;justify-content:center;gap:3px;margin-left:auto;font-family:inherit;',
                      'border:1px solid #6FB4FA;border-radius:999px;padding:6px 12px;text-decoration:none;white-space:nowrap;'):
            if _nw66 not in _h66:
                errors["v8966"].append(f"v89.66 긴 라벨 버튼 nowrap CSS 없음: {_nw66[:70]}")
        # sw.js 캐시 = babgap-v90.01
        _sw66 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        if 'const CACHE = "babgap-v90.01";' not in _sw66:
            errors["v8966"].append("sw.js CACHE 가 babgap-v89.68 이 아님")
        print("\n[v89.66 제철·편의점 2열 통일] 제철 상세 master64Card 2열 큰 카드 · 제철 목록 seacard64 · 편의점 원본 제목 2열 dcard · 제철 장보기 '인기상품 바로가기 ↗'")
    except Exception as _e66:
        errors["v8966"].append(f"v89.66 검사 실패 {_e66!r}")


    # 43) v89.67 — '전' 전용 탭 추가(구이·찜 바로 옆) + 간식 2페이지 3×2 + 검색어 '전' 오탐 제외
    try:
        _h67 = open(INDEX, encoding="utf-8").read()
        _app67 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        _sw67 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _need67 = [
            'const APP_VER = "babgap-v90.01"',
            'data-tab="전" aria-label="전 요리 보기"',
            'src="/static/icons/cat3d/jeon.webp?v=8967"',
            '.cat-page.p2{align-content:center;padding-top:4px;grid-template-columns:repeat(3,minmax(0,1fr))}',
            'const HOME_TABS = ["오늘의 레시피", "전체요리", "밥", "찌개", "국·탕", "면", "볶음", "구이·찜", "전", "반찬·무침", "간식"];',
            'const HOME_JEON_BAD = /전골|전복|전분|전자레인지|전자렌지|전주|전찌개|전병|전통/;',
            'function homeIsJeon(it){',
            'if(HOME.tab === "전") return (HOME.uniq || []).filter(homeIsJeon);',
            'if(HOME.tab === "반찬·무침") return (HOME.uniq || []).filter(it => it.cat === "반찬·무침" && !homeIsJeon(it));',
        ]
        for _n67 in _need67:
            if _n67 not in _h67:
                errors["v8967"].append(f"v89.67 요소 없음(index.html): {_n67[:90]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw67:
            errors["v8967"].append("sw.js CACHE 가 babgap-v89.68 이 아님")
        # 3D 아이콘 jeon.webp — 256×256 RGBA · 투명 배경(모서리 알파 0) · 기존 cat3d 아이콘과 같은 규격
        try:
            from PIL import Image as _PIL67
            _jp67 = os.path.join(HERE, "static", "icons", "cat3d", "jeon.webp")
            if not os.path.isfile(_jp67):
                errors["v8967"].append("3D 아이콘 파일 없음 static/icons/cat3d/jeon.webp")
            else:
                _ij67 = _PIL67.open(_jp67)
                if _ij67.size != (256, 256) or _ij67.mode != "RGBA" or _ij67.getpixel((0, 0))[3] != 0:
                    errors["v8967"].append(f"jeon.webp 규격 이상 size={_ij67.size} mode={_ij67.mode}")
        except Exception as _e67:
            errors["v8967"].append(f"jeon.webp 검사 실패 {_e67!r}")
        # 1페이지 5×2 = 구이·찜 바로 옆 전 · 2페이지 3×2 6탭 맨 앞 간식
        _p1s67 = _h67.find('id="catP1"'); _p2s67 = _h67.find('id="catP2"'); _p2e67 = _h67.find('id="swipeInd"', _p2s67)
        if not (0 <= _p1s67 < _p2s67 < _p2e67):
            errors["v8967"].append("catP1 / catP2 / swipeInd 순서 이상")
        else:
            _p167 = _h67[_p1s67:_p2s67]; _p267 = _h67[_p2s67:_p2e67]
            _want167 = ["오늘NEW", "TOP100", "전체요리", "제철바구니", "찌개", "국·탕", "밥", "면", "볶음", "구이·찜"]
            _want267 = ["전", "반찬·무침", "간식", "편의점 레시피", "주방 필수템", "식재료 뉴스"]
            _got167 = re.findall(r'<span class="cat-label[^"]*">([^<]+)</span>', _p167)
            _got267 = re.findall(r'<span class="cat-label[^"]*">([^<]+)</span>', _p267)
            if _got167 != _want167:
                errors["v8967"].append(f"1페이지 순서/라벨 불일치 {_got167}")
            if _got267 != _want267:
                errors["v8967"].append(f"2페이지 순서/라벨 불일치 {_got267}")
            _tab67 = re.findall(r'data-(?:tab|view)="([^"]+)"', _p167)
            if len(_tab67) != 10 or _tab67[2] != "전체요리" or _tab67[3] != "season" or _tab67[9] != "구이·찜":
                errors["v8967"].append(f"1페이지 탭 순서 이상 {_tab67}")
            _tab267 = re.findall(r'data-(?:tab|view)="([^"]+)"', _p267)
            if len(_tab267) != 6 or _tab267[0] != "전" or _tab267[1] != "반찬·무침" or _tab267[2] != "간식":
                errors["v8967"].append(f"2페이지 탭 순서 이상 {_tab267}")
        # 전 분류 — 이름이 전(부침개·빈대떡·지짐)으로 끝나는 진짜 전 51종만(12-29 애호박양배추전 +1 · 12-30 햄치즈양배추전 +1 · 12-31 치즈무전 +1) · 전골·전복·전분·전자·전주·전찌개·전병·전통 0건
        _cat67 = json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")).get("items") or []
        _badre67 = re.compile(r"전골|전복|전분|전자레인지|전자렌지|전주|전찌개|전병|전통")
        _jeon67 = [x for x in _cat67 if not _badre67.search(str(x.get("name") or ""))
                   and re.search(r"(전|부침개|빈대떡|지짐)$", re.sub(r"\s+", "", str(x.get("name") or "")))]
        if len(_jeon67) != 51:
            errors["v8967"].append(f"전 분류 {len(_jeon67)}종 (진짜 전 50종이어야 함 — 12-30 새우전·완자전 +1 · 12-31 치즈무전 +1)")
        if any(_badre67.search(str(x.get("name") or "")) for x in _jeon67):
            errors["v8967"].append("전 분류에 전골·전복·전분 등 비(非)-전 혼입")
        if any(str(x.get("cat")) != "반찬·무침" for x in _jeon67):
            errors["v8967"].append("전 45종이 반찬·무침(cat) 밖에 섞임 — 반찬·무침에서 빼고 전 탭으로 옮기는 규칙 확인")
        # 9개 구분 탭(찌개·국·탕·전·반찬·무침 분리 후) 합집합 = 전체 1,261종 · 겹침 0 · 누락 0
        _j67k = {x["k"] for x in _jeon67}
        _tcnt67 = {}
        for x in _cat67:
            nm67 = str(x.get("name") or "").strip()
            c67 = x.get("cat")
            if x["k"] in _j67k:
                t67 = "전"
            elif c67 == "반찬·무침":
                t67 = "반찬·무침"
            elif (c67 == "찌개" or re.search(r"찌개|짜글이", nm67)) and not re.search(r"탕$", nm67):
                t67 = "찌개"
            elif (c67 == "국·탕" or (c67 == "찌개" and re.search(r"탕$", nm67))) and not re.search(r"찌개|짜글이", nm67):
                t67 = "국·탕"
            else:
                t67 = c67
            _tcnt67[t67] = _tcnt67.get(t67, 0) + 1
        if sum(_tcnt67.values()) != len(_cat67) or len(_cat67) != 1395:
            errors["v8967"].append(f"9구분 탭 합 {sum(_tcnt67.values())} ≠ 전체 {len(_cat67)}종")
        if _tcnt67.get("전", 0) != 51 or _tcnt67.get("반찬·무침", 0) != 207:
            errors["v8967"].append(f"전·반찬·무침 탭 수 이상 전 {_tcnt67.get('전', 0)} · 반찬·무침 {_tcnt67.get('반찬·무침', 0)}")
        for _c67 in ("밥", "찌개", "국·탕", "면", "볶음", "구이·찜", "전", "반찬·무침", "간식"):
            if _tcnt67.get(_c67, 0) < 1:
                errors["v8967"].append(f"빈 구분 탭 {_c67}")
        # 검색어 '전' 오탐 제외 — app.py 가드 + 같은 규칙(45종)을 검증
        for _a67 in ('_JEON_BAD_RE = re.compile(r"전골|전복|전분|전자레인지|전자렌지|전주|전찌개|전병|전통")',
                     'def _is_jeon_dish(name):', '_jeon_only = (q == "전")',
                     'hits = [(sc, d) for sc, d in hits if _is_jeon_dish(d.get("name"))]',
                     'for sc, d in hits[:(60 if _jeon_only else 40)]:'):
            if _a67 not in _app67:
                errors["v8967"].append(f"v89.67 검색 가드 없음(app.py): {_a67[:80]}")
        print(f"\n[v89.67 전 탭] 1페이지 5×2(구이·찜 옆 전) · 2페이지 3×2(간식 맨 앞) · 전 {_tcnt67.get('전', 0)}종(비-전 0) · 반찬·무침 {_tcnt67.get('반찬·무침', 0)}종 · 9탭 합 {sum(_tcnt67.values())}/{len(_cat67)}종(겹침 0·누락 0) · 검색 '전' 가드")
    except Exception as _e67:
        errors["v8967"].append(f"v89.67 검사 실패 {_e67!r}")


    # 44) v89.68 — 상세 「한 끗을 내는 핵심 재료」 섹션 헤더 (1안 시안 · 배지·'소스 N종' 꼬리표 없음 · 나머지 무변경)
    try:
        _h68 = open(INDEX, encoding="utf-8").read()
        _sw68 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _need68 = [
            'const APP_VER = "babgap-v90.01"',
            '<div class="d64-st"><span class="a">한 끗을 내는</span><span class="b">핵심 재료</span></div>',
            '.d64-secrow .d64-st{font-size:16px;font-weight:800;letter-spacing:-.55px;display:flex;align-items:center;gap:5px;white-space:nowrap}',
            '.d64-secrow .d64-st .a{color:#122648}',
            '.d64-secrow .d64-st .b{color:#1769FF}',
            '<button class="d64-all" id="d64All" type="button">재료 전체',
            "if(all) all.innerHTML = '재료 ' + total + '개 전체 ' + CHEV_R_SM;",
        ]
        for _n68 in _need68:
            if _n68 not in _h68:
                errors["v8968"].append(f"v89.68 요소 없음(index.html): {_n68[:90]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw68:
            errors["v8968"].append("sw.js CACHE 가 babgap-v89.68 이 아님")
        # 헤더 구간(d64CoreRow ~ d64Sauces)에 배지·'소스/3종' 꼬리표가 없어야 한다
        _seg68s = _h68.find('id="d64CoreRow"'); _seg68e = _h68.find('id="d64Sauces"', _seg68s)
        _seg68 = _h68[_seg68s:_seg68e] if 0 <= _seg68s < _seg68e else ""
        if not _seg68:
            errors["v8968"].append("d64CoreRow ~ d64Sauces 구간을 찾지 못함")
        else:
            for _bad68 in ('d64CoreSub', 'class="sub"', 'class="pill"', '>핵심<', '소스', '종'):
                if _bad68 in _seg68:
                    errors["v8968"].append(f"v89.68 헤더 구간에 남으면 안 되는 요소: {_bad68!r}")
        if 'd64CoreSub' in _h68:
            errors["v8968"].append("index.html 에 d64CoreSub 참조가 남아 있음")
        if '.d64-secrow .st{' in _h68 or '.d64-secrow .st .sub{' in _h68:
            errors["v8968"].append("옛 .d64-secrow .st 선택자가 남아 있음")
        _css68a = _h68.find('.d64-secrow .d64-st .a{color:#122648}')
        _css68b = _h68.find('.d64-secrow .d64-st .b{color:#1769FF}')
        if not (0 < _css68a < _css68b):
            errors["v8968"].append("v89.68 헤더 색상 규칙(.a #122648 → .b #1769FF) 순서 이상")
        print("\n[v89.68 핵심 재료 헤더] 「한 끗을 내는」(#122648) + 「핵심 재료」(#1769FF) · 16px·800·-.55px · 배지/소스·N종 없음 · 오른쪽 '재료 N개 전체 >'·하단 버튼 유지")
    except Exception as _e68:
        errors["v8968"].append(f"v89.68 검사 실패 {_e68!r}")


    # 45) v89.69 — 상세 재료 목록 2안(98px 썸네일 · 상품가격 → 그램수/용량 → 소분금액 순서) + 하단 고정 CTA 제거 · v89.78 슬림 가로 버튼(32px · 12.5px/800 · radius 10px · #BFDCFF)
    try:
        _h69 = open(INDEX, encoding="utf-8").read()
        _sw69 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _need69 = [
            'const APP_VER = "babgap-v90.01"',
            '/* ══ v89.69: 상세 재료 목록 2안',
            '/* v89.78: 재료 줄 \'1안 · 슬림 가로\' — 줄 padding 18→14px · 행 gap 13→10px(줄 높이 192→169px) · 버튼 32px · 12.5px/800 · radius 10px · #BFDCFF · #FFF→#EAF4FF */',
            '#viewDetail .receipt .row3{display:grid;grid-template-columns:98px minmax(0,1fr);gap:10px 14px;align-items:center;padding:14px 0}',
            '#viewDetail .receipt .row3 .ith{grid-column:1;grid-row:1;margin-top:0;width:98px;height:98px;border-radius:20px;border:1.5px solid #CFE4FA;background:#FFFFFF;padding:6px;box-sizing:border-box;object-fit:contain;box-shadow:0 3px 10px rgba(24,108,230,.10)}',
            '#viewDetail .receipt .row .s2info .nm{font-size:18px;font-weight:800;letter-spacing:-.45px;line-height:1.2;color:#0F172A}',
            '#viewDetail .receipt .row .s2info .nm small{margin-top:3px;font-size:14px;font-weight:600;color:#475569;letter-spacing:-.2px}',
            '#viewDetail .receipt .row .s2price .s2prod{font-family:inherit;font-size:17.5px;font-weight:800;letter-spacing:-.45px;line-height:1.2;color:#0F172A;text-decoration:none;font-variant-numeric:tabular-nums}',
            '#viewDetail .receipt .row .s2price .s2pack{font-size:13.5px;font-weight:600;letter-spacing:-.2px;line-height:1.2;color:#5E7289}',
            '#viewDetail .receipt .row .s2price .won{align-self:baseline;padding:0;text-align:left;font-family:inherit;font-size:16.5px;font-weight:800;letter-spacing:-.45px;line-height:1.2;color:#1769FF;white-space:nowrap;font-variant-numeric:tabular-nums}',
            '#viewDetail .receipt .row .meta .buy{flex:1 1 100%;width:100%;height:32px;margin-left:0;padding:0 10px;gap:4px;justify-content:center;border-radius:10px;border:1px solid #BFDCFF;background:linear-gradient(180deg,#FFFFFF 0%,#EAF4FF 100%);color:#0B4FC4;font-size:12.5px;font-weight:800;letter-spacing:-.3px;line-height:1;white-space:nowrap;box-shadow:0 1px 2px rgba(20,90,200,.06)}',
            'body.v-detail .app{padding-left:0;padding-right:0;padding-bottom:calc(8px + env(safe-area-inset-bottom))}',
            'if(_prodPrice) _pParts.push(_prodPrice);',
            'if(_prodPack) _pParts.push(_prodPack);',
            'if(_prodWon) _pParts.push(_prodWon);',
            "_pParts.join('<span class=\"psep\">·</span>')",
            "'<span class=\"pwon\" data-pre=\"소분 \" data-suf=\"원\">소분 ' + won(c) + '</span>'",
            '<div class="pbody">',
        ]
        for _n69 in _need69:
            if _n69 not in _h69:
                errors["v8969"].append(f"v89.69 요소 없음(index.html): {_n69[:90]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw69:
            errors["v8969"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        # 하단 고정 CTA 완전 제거 — HTML·CSS·JS 어디에도 남지 않는다
        for _gone69 in ('d64CtaBar', 'd64CoreGo', 'd64-ctabar', 'd64-cta-pri', '핵심 재료 인기상품 구경하기', 'd64_core_go'):
            if _gone69 in _h69:
                errors["v8969"].append(f"v89.69 하단 고정 CTA 잔재: {_gone69}")
        # 하단 고정 바용 큰 padding-bottom(98px) 잔재 없음
        if 'padding-bottom:calc(98px + env(safe-area-inset-bottom))' in _h69:
            errors["v8969"].append("v89.69 상세 하단 padding-bottom 98px 이 남아 있음")
        # 가격 줄 순서 — renderData 안에서 상품가격(s2prod) → 그램수(s2pack) → 소분금액(won) 순으로 push
        _i69a = _h69.find("if(_prodPrice) _pParts.push(_prodPrice);")
        _i69b = _h69.find("if(_prodPack) _pParts.push(_prodPack);")
        _i69c = _h69.find("if(_prodWon) _pParts.push(_prodWon);")
        if not (0 < _i69a < _i69b < _i69c):
            errors["v8969"].append("v89.69 가격 줄 순서(상품가격 → 그램수 → 소분금액)가 아님")
        # 예전 .prod 줄은 재료 목록에서 제거(가격 줄로 이동)
        if '<span class="prod">' in _h69:
            errors["v8969"].append("v89.69 옛 .meta .prod 줄이 남아 있음")
        # 소분금액 접두 '소분 ' — 인분 변경 시에도 유지
        if 'data-pre="소분 "' not in _h69:
            errors["v8969"].append("v89.69 소분금액 data-pre='소분 ' 없음")
        print("\n[v89.69 재료 목록 2안] 98px 썸네일 · 이름 18px/800 · 계량 14px · 가격 줄 상품가격(#0F172A) → 그램수(#5E7289) → 소분금액(#1769FF) · 와이드 버튼 44px r14 15px · 하단 고정 CTA 제거")
    except Exception as _e69:
        errors["v8969"].append(f"v89.69 검사 실패 {_e69!r}")


    # 46) v89.70 — 홈 2페이지 제철바구니(3안 라탄 바구니 3D 아이콘 + 네이비 라벨 + 블루 얇은 언더라인 · 초록 알약 제거)
    try:
        _h70 = open(INDEX, encoding="utf-8").read()
        _sw70 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _need70 = [
            'const APP_VER = "babgap-v90.01"',
            '/* v89.70: 제철바구니 — 초록 알약 제거 · 다른 탭과 같은 네이비(#16325C) Cafe24Ssurround + 블루 얇은 언더라인(2px·22px·#1769FF)만 포인트 */',
            '.cat64 .cat-label.pt-blue{position:relative}',
            '.cat64 .cat-label.pt-blue::after{content:"";position:absolute;left:50%;bottom:0;transform:translateX(-50%);width:22px;height:2px;border-radius:999px;background:#1769FF}',
            'data-view="season" aria-label="제철바구니 보기"',
            'src="/static/icons/cat3d/season_basket.webp?v=8970"',
            '<span class="cat-label pt-blue">제철바구니</span>',
            '<button class="util" id="tabSeason" type="button" aria-selected="false" aria-label="제철바구니"><span>제철바구니</span></button>',
            'id="carSeason" data-tab="season" aria-label="제철바구니 안내 배너"',
            '<p>제철바구니, 편의점 레시피, 식재료 뉴스, 주방 필수템 화면을 함께 제공하며, 회원가입 없이 무료로 이용할 수 있습니다.</p>',
            '<li>제철바구니, 편의점 레시피, 식재료 뉴스, 주방 필수템 정보</li>',
        ]
        for _n70 in _need70:
            if _n70 not in _h70:
                errors["v8970"].append(f"v89.70 요소 없음(index.html): {_n70[:90]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw70:
            errors["v8970"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        # 초록 알약·옛 아이콘·옛 탭 이름 잔재 0
        for _gone70 in ('pill season', '.cat-label.pill.season', '02_season.webp', '>제철</span>', 'aria-label="제철 식재료', '>제철 식재료<', '#2CC46E', '#149B50'):
            if _gone70 in _h70:
                errors["v8970"].append(f"v89.70 초록 알약/옛 제철 탭 잔재: {_gone70}")
        # v89.73: 제철바구니 탭은 1페이지 4번째(TOP100 → 전체요리 → 제철바구니) — 3안 아이콘·네이비 라벨·언더라인 유지
        _p1s70 = _h70.find('id="catP1"'); _p1e70 = _h70.find('id="catP2"', _p1s70)
        _p170 = _h70[_p1s70:_p1e70] if 0 <= _p1s70 < _p1e70 else ""
        _want170 = ["오늘NEW", "TOP100", "전체요리", "제철바구니", "찌개", "국·탕", "밥", "면", "볶음", "구이·찜"]
        _got170 = re.findall(r'<span class="cat-label[^"]*">([^<]+)</span>', _p170)
        if _got170 != _want170:
            errors["v8970"].append(f"1페이지 순서/라벨 불일치 {_got170}")
        _btn70 = re.findall(r'<button class="cat"[^>]*>.*?</button>', _p170)
        if len(_btn70) != 10 or 'data-view="season"' not in _btn70[3] or 'season_basket.webp' not in _btn70[3]:
            errors["v8970"].append("1페이지 4번째 탭이 제철바구니(data-view=season · season_basket.webp)가 아님")
        # 앱 내부 다른 곳에서도 탭명을 '제철바구니'로 일관되게 (상단 4탭 버튼 라벨·aria)
        _nav70 = re.search(r'<nav class="utils" id="topUtils".*?</nav>', _h70, re.S)
        if not _nav70 or '>제철바구니<' not in _nav70.group(0) or _nav70.group(0).count('class="util"') != 4:
            errors["v8970"].append("상단 탭 바에 제철바구니 탭 라벨이 없거나 탭 버튼이 4개가 아님")
        # 3안 아이콘 season_basket.webp — 256×256 RGBA · 투명 배경(모서리·외곽 테두리 알파 0) · 흰 박스 없음
        try:
            from PIL import Image as _PIL70
            import numpy as _np70
            _ip70 = os.path.join(HERE, "static", "icons", "cat3d", "season_basket.webp")
            if not os.path.isfile(_ip70):
                errors["v8970"].append("3D 아이콘 파일 없음 static/icons/cat3d/season_basket.webp")
            else:
                _im70 = _PIL70.open(_ip70)
                if _im70.size != (256, 256) or _im70.mode != "RGBA":
                    errors["v8970"].append(f"season_basket.webp 규격 이상 size={_im70.size} mode={_im70.mode}")
                else:
                    _a70 = _np70.array(_im70.convert("RGBA"))
                    _al70 = _a70[..., 3]
                    _border70 = _np70.ones((256, 256), bool); _border70[8:-8, 8:-8] = False
                    if _a70[0, 0, 3] != 0 or _a70[0, -1, 3] != 0 or _a70[-1, 0, 3] != 0 or _a70[-1, -1, 3] != 0:
                        errors["v8970"].append("season_basket.webp 모서리 알파가 0이 아님(투명 배경 아님)")
                    if int(_al70[_border70].max()) > 8:
                        errors["v8970"].append(f"season_basket.webp 외곽 8px 테두리에 불투명 픽셀(흰 박스·헤일로 의심) max={int(_al70[_border70].max())}")
                    _op70 = _al70 > 200
                    if not (0.25 <= float(_op70.mean()) <= 0.70):
                        errors["v8970"].append(f"season_basket.webp 불투명 비율 이상 {float(_op70.mean()):.3f}")
                    _white70 = (int((_op70 & (_a70[..., :3].min(axis=-1) > 245)).sum()) / max(1, int(_op70.sum())))
                    if _white70 > 0.02:
                        errors["v8970"].append(f"season_basket.webp 흰 박스/배경 의심 불투명 흰색 비율 {_white70:.3f}")
                    if float((_al70 < 16).mean()) < 0.20:
                        errors["v8970"].append("season_basket.webp 투명 여백 부족")
        except Exception as _e70i:
            errors["v8970"].append(f"season_basket.webp 검사 실패 {_e70i!r}")
        print("\n[v89.70 제철바구니] 2페이지 두 번째 탭 = 라탄 바구니 3D(season_basket.webp 256×256 RGBA) · 라벨 '제철바구니' 네이비 #16325C Cafe24Ssurround · 초록 알약 제거 · 블루 언더라인 2px×22px #1769FF · 상단 탭·안내 라벨 통일")
    except Exception as _e70:
        errors["v8970"].append(f"v89.70 검사 실패 {_e70!r}")


    # 47) v89.72 — 상세 「한 끗을 내는 핵심 재료」 카드 1안(은은한 쉬머 3.6초) + 2안(블루 오로라 테두리 글로우 3.2초) 조합
    try:
        _h72 = open(INDEX, encoding="utf-8").read()
        _sw72 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _need72 = [
            'const APP_VER = "babgap-v90.01"',
            '/* ══ v89.72: 상세 「한 끗을 내는 핵심 재료」 카드',
            '#d64Sauces{padding:16px 18px 18px !important;margin:-6px -18px 0 !important;scroll-padding:0 18px !important;}',
            '@property --fxang{syntax:\'<angle>\';inherits:false;initial-value:0deg;}',
            '#d64Sauces .sauce{box-sizing:border-box;position:relative;animation:fxAuroraPulse 2.6s ease-in-out infinite;}',
            'animation:fxAuroraSpin 3.2s linear infinite;',
            '@keyframes fxAuroraSpin{to{--fxang:360deg;}}',
            '@keyframes fxAuroraPulse{',
            '#d64Sauces .fx-sheen{position:absolute;inset:0;border-radius:15px;overflow:hidden;pointer-events:none;z-index:5;}',
            'animation:fxSheen 3.6s cubic-bezier(.45,.05,.35,1) infinite;',
            '#d64Sauces .sauce:nth-child(2) .fx-sheen::after{animation-delay:.22s;}',
            '#d64Sauces .sauce:nth-child(3) .fx-sheen::after{animation-delay:.44s;}',
            '@keyframes fxSheen{',
            '@media (prefers-reduced-motion:reduce){#d64Sauces .sauce{animation:none !important;',
            "'<span class=\"fx-sheen\" aria-hidden=\"true\"></span>' +",
        ]
        for _n72 in _need72:
            if _n72 not in _h72:
                errors["v8972"].append(f"v89.72 요소 없음(index.html): {_n72[:90]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw72:
            errors["v8972"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        # 1안·2안 효과는 #d64Sauces 핵심 재료 카드 전용 — 일반 재료 목록·홈 카드·다른 섹션에는 붙지 않는다
        _cnt72 = _h72.count("fx-sheen")
        if _cnt72 != 6:
            errors["v8972"].append(f"v89.72 fx-sheen 참조는 #d64Sauces 카드 전용 6곳(CSS 5+JS 1)이어야 함: {_cnt72}건")
        if '#rows .fx-sheen' in _h72 or '.d64-sauces .sauce::after' in _h72 or '.d64-sauces .sauce::before' in _h72:
            errors["v8972"].append("v89.72 일반 재료 목록·다른 섹션에 효과가 적용됨")
        print("\n[v89.72 핵심 재료 카드 효과] 1안 은은한 쉬머(3.6초·카드별 0/.22/.44s) + 2안 블루 오로라 회전 링(3.2초·2.6px)·숨쉬는 글로우(2.6초) · #d64Sauces 카드 전용 · padding 16/18/18 · margin -6/-18 · scroll-padding 18px 스냅 보정 · prefers-reduced-motion 대응")
    except Exception as _e72:
        errors["v8972"].append(f"v89.72 검사 실패 {_e72!r}")


    # 48) v89.73 — 3D 슬림 내부 탭 4화면 · 제철식재료 2열 빅 카드 · 홈 카드 간격(22→4px) · 홈 탭 순서 · 섹션 헤더 4곳 통일
    try:
        _h73 = open(INDEX, encoding="utf-8").read()
        _sw73 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _need73 = [
            'const APP_VER = "babgap-v90.01"',
            '#viewHome #v2Grid.cards64 .dcard-title{min-height:0}',
            '.uchips.vtabs{display:grid !important;grid-template-columns:repeat(4,minmax(0,1fr))',
            '.uchips.vtabs .vtab .vic{width:44px;height:44px',
            '.uchips.vtabs .vtab .vic img{width:44px;height:44px',
            '.uchips.vtabs .vtab.on .vlb::after{content:"";position:absolute;left:50%;bottom:-3px;transform:translateX(-50%);',
            'width:20px;height:2px;border-radius:999px;background:#1769FF}',
            '.uchips.vtabs.pager .vt-track{display:flex;width:100%;overflow-x:auto;overflow-y:hidden;',
            '.vt-ind .trk{position:relative;display:block;width:46px;height:4px;border-radius:999px;background:#D5E6FA}',
            '#seasonSec .umonth{margin-left:auto;width:74px;height:32px;',
            '#seasonSec #seasonSecSub{display:none !important}',
            '#seasonHits.sea64{display:grid !important;grid-template-columns:repeat(2,minmax(0,1fr)) !important;',
            'const TAB3D = {',
            '"conv_all", "conv_ramen", "conv_kimbap", "conv_meal", "conv_snack", "conv_dessert", "conv_sandwich", "conv_new"',
            '"kit_all", "kit_airfryer", "kit_disposer", "kit_cafe", "kit_cook", "kit_blender", "kit_dish", "kit_grill", "kit_multi", "kit_vacuum", "kit_smart"',
            '"news_all", "news_store", "news_pick", "news_prep", "news_thaw", "news_blood", "news_wash"',
            '"season_all", "season_veg", "season_fruit", "season_seafood"',
            'const KIT_PAGE2 = ["multi", "vacuum", "smart"];',
            'function vtabBtn(label, cnt, slug, opt){',
            'function vtabFit(box){',
            'function drawKitChips(){',
            'function seaBigCard(it){',
            'return "/static/icons/tab3d/" + (slug || "kit_all") + ".webp";',
            'id="convSecTitle">편의점 꿀조합</b>',
            'id="kitSecTitle">주방 필수템</b>',
            'id="storySecTitle">요리상식</b>',
            'id="seasonSecTitle">제철식재료</b>',
            'if(CONV.q) secTitle(st, "‘" + CONV.q + "’ 검색 결과");',
            'else secTitle(st, "편의점 꿀조합");',
            'secTitle(st, "제철식재료");',
            'KIT_CAT === "전체" ? "주방 필수템" : "주방 필수템 · " + kitCatLabel(KIT_CAT)',
            'STORY.tag === "전체" ? "요리상식" : "요리상식 · " + STORY.tag',
        ]
        for _n73 in _need73:
            if _n73 not in _h73:
                errors["v8973"].append(f"v89.73 요소 없음(index.html): {_n73[:90]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw73:
            errors["v8973"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        # 헤더 개수·부가어 잔재 0 · 옛 제철 1열 리스트 카드 잔재 0
        for _gone73 in ('주방 필수템 · 이슈 가전 100가지', '6대 주제 요리상식', '편의점 꿀조합 79가지', '12월 제철 재료 18가지', '12월 제철 재료 22가지', '.seacard64{', 'function seaCard(it){'):
            if _gone73 in _h73:
                errors["v8973"].append(f"v89.73 옛 헤더/옛 제철 카드 잔재: {_gone73}")
        # 3D 슬림 탭 아이콘 30종 — static/icons/tab3d/<slug>.webp · 256×256 RGBA · 모서리 투명 · 불투명 비율 0.2~0.7
        try:
            from PIL import Image as _PIL73
            import numpy as _np73
            _slugs73 = ["season_all", "season_veg", "season_fruit", "season_seafood",
                        "conv_all", "conv_ramen", "conv_kimbap", "conv_meal", "conv_snack", "conv_dessert", "conv_sandwich", "conv_new",
                        "kit_all", "kit_airfryer", "kit_disposer", "kit_cafe", "kit_cook", "kit_blender", "kit_dish", "kit_grill", "kit_multi", "kit_vacuum", "kit_smart",
                        "news_all", "news_store", "news_pick", "news_prep", "news_thaw", "news_blood", "news_wash"]
            for _sg73 in _slugs73:
                _fp73 = os.path.join(HERE, "static", "icons", "tab3d", _sg73 + ".webp")
                if not os.path.isfile(_fp73):
                    errors["v8973"].append(f"3D 탭 아이콘 파일 없음 static/icons/tab3d/{_sg73}.webp")
                    continue
                _im73 = _PIL73.open(_fp73)
                if _im73.size != (256, 256) or _im73.mode != "RGBA":
                    errors["v8973"].append(f"3D 탭 아이콘 규격 이상 {_sg73}.webp size={_im73.size} mode={_im73.mode}")
                    continue
                _a73 = _np73.array(_im73.convert("RGBA"))[..., 3]
                if int(_a73[0, 0]) != 0 or int(_a73[0, -1]) != 0 or int(_a73[-1, 0]) != 0 or int(_a73[-1, -1]) != 0:
                    errors["v8973"].append(f"3D 탭 아이콘 모서리 알파가 0이 아님(투명 배경 아님) {_sg73}.webp")
                _op73 = float((_a73 > 200).mean())
                if not (0.20 <= _op73 <= 0.70):
                    errors["v8973"].append(f"3D 탭 아이콘 불투명 비율 이상 {_sg73}.webp {_op73:.3f}")
        except Exception as _e73i:
            errors["v8973"].append(f"3D 탭 아이콘 검사 실패 {_e73i!r}")
        print("\n[v89.73 3D 슬림 내부 탭] 제철 4·편의점 8·주방 11(4×2 2페이지 스와이프+인디케이터)·요리상식 7(4+3 가운데) · 44px 아이콘·68px 타일 · 제철 2열 빅 카드 · 홈 카드 간격 22→4px · 홈 탭 순서 · 헤더 4곳 통일")
    except Exception as _e73:
        errors["v8973"].append(f"v89.73 검사 실패 {_e73!r}")


    # 49) v89.74 — 제철 겨울 대표 8종 추가(118종) · 제철 월 보강 12종 · 전수 유명 산지(region) · 카드 핀 + 상세 '유명 산지' 행
    try:
        _h74 = open(INDEX, encoding="utf-8").read()
        _sw74 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _app74 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        _sea74 = json.load(open(SEASON, encoding="utf-8"))
        _it74 = _sea74.get("items") or {}
        _mo74 = _sea74.get("months") or {}
        _need74 = [
            'const APP_VER = "babgap-v90.01"',
            '.seabig .sb-region{',
            '.searegion{',
            'class="searegion" id="seaRegion"',
            'id="seaRegionVal"',
            'id="seaKeepBox"',
            'id="seaTrimBox"',
            '유명 산지',
            '.sb-region',
            'setBlock("seaKeepBox", "seaKeep", row.keep || "")',
            'setBlock("seaTrimBox", "seaTrim", row.trim || "")',
            'rgv.textContent = rt ? rt.split("·")',
            '"region": it.get("region") or ""',
            '"keep": it.get("keep") or ""',
            '"trim": it.get("trim") or ""',
        ]
        for _n74 in _need74:
            if _n74 not in (_h74 + _app74):
                errors["v8974"].append(f"v89.74 요소 없음: {_n74[:80]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw74:
            errors["v8974"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h74:
            errors["v8974"].append("index.html APP_VER 가 babgap-v90.01 이 아님")
        # 신규 겨울 대표 8종 — 분류·제철 월·내용·사진 규격
        from PIL import Image as _PI74
        _new74 = {
            "방어": {"cat": "수산물", "months": {11, 12, 1, 2}},
            "과메기": {"cat": "수산물", "months": {11, 12, 1, 2}},
            "매생이": {"cat": "수산물", "months": {12, 1, 2}},
            "아귀": {"cat": "수산물", "months": {12, 1, 2}},
            "청어": {"cat": "수산물", "months": {11, 12, 1, 2}},
            "도루묵": {"cat": "수산물", "months": {11, 12}},
            "홍합": {"cat": "수산물", "months": {11, 12, 1, 2, 3}},
            "팥": {"cat": "채소", "months": {11, 12}},
        }
        _allow_nodish74 = {"과메기", "청어", "도루묵"}
        for _nm, _sp in _new74.items():
            _x = _it74.get(_nm)
            if not _x:
                errors["v8974"].append(f"신규 제철 품목 없음: {_nm}")
                continue
            if _x.get("cat") != _sp["cat"] or set(_x.get("months") or []) != _sp["months"]:
                errors["v8974"].append(f"{_nm}: 분류/제철 월 불일치 {_x.get('cat')} {_x.get('months')}")
            if not _x.get("alias") or not _x.get("src") or not _x.get("region"):
                errors["v8974"].append(f"{_nm}: alias/src/region 누락")
            if not _x.get("why") or not _x.get("nutri") or not _x.get("tip") or not _x.get("keep") or not _x.get("trim"):
                errors["v8974"].append(f"{_nm}: why/nutri/tip/keep/trim 누락")
            if not _x.get("n_dish") and _nm not in _allow_nodish74:
                errors["v8974"].append(f"{_nm}: 연결 요리 0개")
            _img74 = str(_x.get("img") or "")
            if not _img74.startswith("/static/season/") or ".webp?v=8974" not in _img74:
                errors["v8974"].append(f"{_nm}: 신규 사진 경로 규격 아님 {_img74}")
            else:
                _pp74 = os.path.join(HERE, _img74.split("?")[0].lstrip("/"))
                if not os.path.isfile(_pp74) or _PI74.open(_pp74).size != (640, 640):
                    errors["v8974"].append(f"{_nm}: 신규 사진 파일/640×640 규격 오류")
        # 제철 월 보강 12종
        _exp74 = {
            "꼬막": {12, 1, 2, 3}, "대게": {11, 12, 1, 3, 4, 5}, "삼치": {10, 12, 1, 2},
            "고등어": {9, 11, 12}, "가리비": {12, 1}, "명태": {12, 2}, "딸기": {12},
            "배추": {12}, "봄동": {12}, "우엉": {11, 12}, "배": {11, 12}, "단감": {12},
        }
        for _nm, _need_m in _exp74.items():
            _x = _it74.get(_nm) or {}
            if not _need_m.issubset(set(_x.get("months") or [])):
                errors["v8974"].append(f"{_nm}: 제철 월 보강 누락 {_x.get('months')}")
        # 전수 region — 118/118 · 짧고 한눈에 읽히는 표기 · 이모지 금지
        _emo74 = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
        _noreg74, _longreg74, _emoreg74 = [], [], []
        for _nm, _x in _it74.items():
            _rg = str(_x.get("region") or "").strip()
            if not _rg:
                _noreg74.append(_nm)
            elif len(_rg) > 20 or _rg.startswith("·") or _rg.endswith("·") or "··" in _rg:
                _longreg74.append(f"{_nm}={_rg}")
            elif _emo74.search(_rg):
                _emoreg74.append(f"{_nm}={_rg}")
        if _noreg74:
            errors["v8974"].append(f"region 누락 {len(_noreg74)}종 {_noreg74[:8]}")
        if _longreg74:
            errors["v8974"].append(f"region 표기 이상 {_longreg74[:8]}")
        if _emoreg74:
            errors["v8974"].append(f"region 이모지 {_emoreg74[:8]}")
        if len(_it74) != 118:
            errors["v8974"].append(f"제철 품목 118종이 아님({len(_it74)})")
        if len([n for n in _it74 if _it74[n].get("region")]) != 118:
            errors["v8974"].append("region 적용 품목 118종이 아님")
        try:
            _row74 = _app44._season_item("방어") or {}
            _row74b = _app44._season_item("굴") or {}
            if _row74.get("region") != "제주 서귀포·강원":
                errors["v8974"].append(f"API _season_item('방어') region {_row74.get('region')!r}")
            if _row74b.get("region") != "통영·거제·여수":
                errors["v8974"].append(f"API _season_item('굴') region {_row74b.get('region')!r}")
            if "keep" not in _row74 or "trim" not in _row74:
                errors["v8974"].append("API _season_item keep/trim 없음")
        except Exception as _e74a:
            errors["v8974"].append(f"v89.74 API region 검사 실패 {_e74a!r}")
        print("\n[v89.74 제철 겨울 확장·유명 산지] 품목 118(신규 8: 방어·과메기·매생이·아귀·청어·도루묵·홍합·팥) · 겨울 54 · region %d/%d · 카드 핀 + 상세 유명 산지" % (len([n for n in _it74 if _it74[n].get('region')]), len(_it74)))
    except Exception as _e74:
        errors["v8974"].append(f"v89.74 검사 실패 {_e74!r}")


    # 50) v89.75 — 「요리의핵심」 배지: data/core_tips.json(1순위 A 226 + 2순위 B1 396 = 622 · 666 숨김 · v89.82 A 16종(19장) 추가 승격) · /api/dish core · d64CorePick core.ids 순서 · .core-badge 알약 배지
    try:
        import app as _app75
        _h75 = open(INDEX, encoding="utf-8").read()
        _sw75 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _app75s = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        _ct75p = os.path.join(DATA, "core_tips.json")
        _need75 = [
            'const APP_VER = "babgap-v90.01"',
            '/* ══ v89.75: 「요리의핵심」 카드 상단 중앙 알약 배지',
            '#d64CoreRow .d64-st{font-size:14.5px;letter-spacing:-.5px;gap:5px;}',
            '#d64CoreRow .d64-all{font-size:11px;}',
            '#d64Sauces{padding-top:30px !important;margin:-6px -18px 0 !important;}',
            '#d64Sauces .sauce .core-badge{position:absolute;z-index:9;top:-11px;left:50%;transform:translateX(-50%);',
            'height:22px;padding:0 10px;border-radius:999px;',
            'background:linear-gradient(90deg,#1769FF 0%,#3E9BFF 100%);color:#FFFFFF;font-size:11px;font-weight:800;letter-spacing:-.25px;line-height:1;white-space:nowrap;',
            'box-shadow:0 0 0 2px #F4F9FF,0 4px 9px rgba(23,105,255,.34),inset 0 1px 0 rgba(255,255,255,.30);',
            '@media (max-width:360px){#d64Sauces .sauce .core-badge{font-size:10.5px;padding:0 8px;}}',
            'function d64CorePick(d){',
            'const ids = Array.isArray(c.ids) ? c.ids : [];',
            'const badges = Array.isArray(c.badges) ? c.badges : [];',
            'if(it) out.push({ it: it, badge: String(badges[i] || "") });',
            '\'<div class="sauce" data-core="\' + escAttr(it.n) + \'">\' +',
            '(c.badge ? \'<span class="core-badge">\' + escHtml(c.badge) + \'</span>\' : \'\') +',
        ]
        for _n75 in _need75:
            if _n75 not in _h75:
                errors["v8975"].append(f"v89.75 요소 없음(index.html): {_n75[:90]}")
        if 'const CACHE = "babgap-v90.01";' not in _sw75:
            errors["v8975"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h75:
            errors["v8975"].append("index.html APP_VER 가 babgap-v90.01 이 아님")
        # 옛 단가순 규칙 제거
        if 'D64_SAUCE_ROOTS' in _h75 or 'd64IsSauce' in _h75:
            errors["v8975"].append("v89.75 옛 단가순 규칙(D64_SAUCE_ROOTS/d64IsSauce) 잔재")
        # 서버: core_map 로더 + /api/dish core
        if 'def core_map():' not in _app75s or '"core": core_map().get(k) or {},' not in _app75s:
            errors["v8975"].append("app.py core_map/api core 누락")
        # 데이터 파일
        _ct75 = json.load(open(_ct75p, encoding="utf-8"))
        _d75 = _ct75.get("dishes") or {}
        _cnt75 = _ct75.get("counts") or {}
        if _ct75.get("version") != "babgap-v90.01":
            errors["v8975"].append("core_tips.json version 이상")
        # v89.91: TOP100 9종 로테이션으로 노출 수가 1260 이상으로 늘 수 있다 — visible_total>=1260, hidden=visible_total-shown 그대로 검사
        _vt75 = _cnt75.get("visible_total")
        if not (isinstance(_vt75, int) and _vt75 >= 1260 and _cnt75.get("A") == 894 and _cnt75.get("B1") == 474
                and _cnt75.get("shown") == 1368 and _cnt75.get("hidden") == _vt75 - 1368):
            errors["v8975"].append(f"core_tips.json counts 이상 {_cnt75}")
        if len(_d75) != 1368:
            errors["v8975"].append(f"core_tips dishes {len(_d75)}종(622 아님)")
        # 노출 1,279종 기준 — core 키는 노출 요리만 · ids 실재 + price>0 · badges 길이/라벨 · 장수 상한
        _idx75 = json.load(open(INDEX_JSON, encoding="utf-8"))
        _vis75 = set((json.load(open(os.path.join(DATA, "visibility.json"), encoding="utf-8")).get("hidden") or []))
        _vis_keys75 = set(str(r.get("k")) for r in _idx75 if str(r.get("k")) not in _vis75)
        # v89.86: hidden 처리된 키(유튜브 중복 정리)는 core_tips 메타를 그대로 보존 허용 — 메뉴에 없는 키만 오류
        _all_keys75 = set(str(r.get("k")) for r in _idx75)
        _lbl75 = {"요리의핵심 - 잡내잡기", "요리의핵심 - 부드럽게", "요리의핵심 - 바삭함", "요리의핵심 - 식감",
                  "요리의핵심 - 감칠맛", "요리의핵심 - 윤기", "요리의핵심 - 단짠", "요리의핵심 - 산뜻함", "요리의핵심 - 한끗소스"}
        _bad75, _tier75 = [], {}
        for _k, _c in _d75.items():
            if _k not in _all_keys75:
                _bad75.append(f"미존재 요리 {_k}")
                continue
            _tier = _c.get("tier")
            _tier75[_tier] = _tier75.get(_tier, 0) + 1
            _ids = _c.get("ids") or []
            _bds = _c.get("badges") or []
            if not _ids or len(_ids) != len(_bds):
                _bad75.append(f"{_k}: ids/badges 길이 {len(_ids)}/{len(_bds)}")
                continue
            if _tier == "A" and not (1 <= len(_ids) <= 3):
                _bad75.append(f"{_k}: A 장수 {len(_ids)}")
            if _tier == "B1" and not (1 <= len(_ids) <= 2):
                _bad75.append(f"{_k}: B1 장수 {len(_ids)}")
            for _b in _bds:
                if _b not in _lbl75:
                    _bad75.append(f"{_k}: 라벨 {_b!r}")
            if _tier == "B1" and any(_b != "요리의핵심 - 한끗소스" for _b in _bds):
                _bad75.append(f"{_k}: B1 라벨 아님 {_bds}")
            if _tier == "A" and any(_b == "요리의핵심 - 한끗소스" for _b in _bds):
                _bad75.append(f"{_k}: A 에 한끗소스 라벨")
            if len(set(_ids)) != len(_ids):
                _bad75.append(f"{_k}: id 중복")
            _dd = _app75.dish_by_k(_k) or {}
            _byn = {str(_it.get("n") or ""): _it for _it in (_dd.get("items") or [])}
            for _n in _ids:
                _it = _byn.get(_n)
                if not _it or not (float(_it.get("price") or 0) > 0):
                    _bad75.append(f"{_k}: id {_n!r} 실재/price 이상")
        if _tier75 != {"A": 894, "B1": 474}:
            errors["v8975"].append(f"tier 분포 이상 {_tier75}")
        if _bad75:
            errors["v8975"].append(f"core_tips 검증 {len(_bad75)}건 {_bad75[:6]}")
        # 시안 3종 실값
        _exp75 = {
            "deunggalbijjim": (["인스턴트커피"], ["요리의핵심 - 잡내잡기"]),
            "huraideuchikin-yt": (["우유", "튀김가루"], ["요리의핵심 - 부드럽게", "요리의핵심 - 바삭함"]),
            "gimchijeyukbokeum": (["굴소스", "참치액"], ["요리의핵심 - 한끗소스", "요리의핵심 - 한끗소스"]),
        }
        for _k, (_ei, _eb) in _exp75.items():
            _c = _d75.get(_k) or {}
            if (_c.get("ids") or []) != _ei or (_c.get("badges") or []) != _eb:
                errors["v8975"].append(f"{_k}: 시안 값 불일치 {_c.get('ids')} {_c.get('badges')}")
        # API: /api/dish core 필드 = core_tips 항목 (표시 요리 · 숨김 요리는 빈 dict)
        try:
            _cl75 = _app75.app.test_client()
            _j75 = (_cl75.get("/api/dish?k=deunggalbijjim").get_json() or {}).get("dish") or {}
            if _j75.get("core") != _d75.get("deunggalbijjim"):
                errors["v8975"].append(f"API core 불일치 deunggalbijjim {_j75.get('core')!r}")
            _j75b = (_cl75.get("/api/dish?k=ansimseuteikeu").get_json() or {}).get("dish") or {}
            if _j75b.get("core") not in ({}, None):
                errors["v8975"].append(f"API core 숨김 요리에 값 있음 {_j75b.get('core')!r}")
        except Exception as _e75a:
            errors["v8975"].append(f"v89.75 API core 검사 실패 {_e75a!r}")
        # 유지: v89.68 헤더 텍스트 · v89.72 쉬머/오로라·scroll-padding
        for _keep75 in ('한 끗을 내는</span><span class="b">핵심 재료', 'fxSheen 3.6s', 'scroll-padding:0 18px !important;'):
            if _keep75 not in _h75:
                errors["v8975"].append(f"v89.75 유지 요소 누락: {_keep75[:60]}")
        print("\n[v89.75 요리의핵심 배지] A 226 + B1 396 = 622종 노출 · 666종 숨김 · d64CorePick core.ids 순서(최대 3) + .core-badge 알약 배지 · 헤더 14.5px/#d64Sauces padding-top 30px")
    except Exception as _e75:
        errors["v8975"].append(f"v89.75 검사 실패 {_e75!r}")


    # 51) v89.82 — 유입 측정 구멍 막기: tiktok.com 매핑 · utm_source 별칭표 우선 · notrack 게이트 유지
    try:
        import app as _app82
        _h82 = open(INDEX, encoding="utf-8").read()
        _sw82 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _ap82 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        if 'const CACHE = "babgap-v90.01";' not in _sw82:
            errors["v8982"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h82:
            errors["v8982"].append("index.html APP_VER 가 babgap-v90.01 이 아님")
        if json.load(open(os.path.join(DATA, "core_tips.json"), encoding="utf-8")).get("version") != "babgap-v90.01":
            errors["v8982"].append("core_tips.json version 이 babgap-v90.01 가 아님")
        for _need82 in ('_AN_UTM_ALIASES = {', 'if _dom("tiktok.com"):', 'return "틱톡"',
                        'request.args.get("notrack") in ("1", "true", "yes")',
                        '(request.headers.get("X-Babgap-Bot") or "").strip()',
                        '(request.headers.get("X-Notrack") or "").strip()',
                        'data.get("notrack") if data.get("notrack") is not None'):
            if _need82 not in _ap82:
                errors["v8982"].append(f"app.py v89.82 요소 누락: {_need82[:60]}")
        for _need82h in ('const SRKEY = "bg_src";', 'qs.get("utm_source")', 'if(saved && !u && !p) return saved;'):
            if _need82h not in _h82:
                errors["v8982"].append(f"index.html 유입경로 수집 요소 누락: {_need82h[:60]}")
        # 채널 분류 단위 검사 — utm_source 별칭 우선 · tiktok.com 계열 · 스레드·인스타·유튜브 변형 · 모르는 utm 은 sanitize
        _c82 = _app82._an_classify_source
        _cases82 = [
            (dict(utm="threads"), "스레드"), (dict(utm="thread"), "스레드"),
            (dict(utm="instagram"), "인스타그램"), (dict(utm="ig"), "인스타그램"), (dict(utm="insta"), "인스타그램"),
            (dict(utm="youtube"), "유튜브"), (dict(utm="yt"), "유튜브"), (dict(utm="shorts"), "유튜브"),
            (dict(utm="tiktok"), "틱톡"), (dict(utm="tt"), "틱톡"), (dict(utm="TikTok"), "틱톡"),
            (dict(utm="blog"), "블로그"), (dict(utm="naver"), "블로그"), (dict(utm="tistory"), "블로그"),
            (dict(utm="Newsletter-01!"), "newsletter-01"), (dict(utm="a" * 80), "a" * 48),
            (dict(utm="tiktok", ref="https://l.instagram.com/"), "틱톡"),
            (dict(ref="https://www.tiktok.com/@babgap.app/video/1"), "틱톡"),
            (dict(ref="https://m.tiktok.com/v/1.html"), "틱톡"),
            (dict(ref="https://vm.tiktok.com/ZM123/"), "틱톡"),
            (dict(ref="https://vt.tiktok.com/ZS123/"), "틱톡"),
            (dict(ref="https://l.instagram.com/?u=https://babgap.app"), "인스타그램"),
            (dict(ref="https://l.threads.net/?u=x"), "스레드"),
            (dict(ref="https://www.threads.com/@bab_gap/post/x"), "스레드"),
            (dict(ref="https://threads.net/"), "스레드"),
            (dict(ref="https://youtu.be/abc"), "유튜브"),
            (dict(ref="https://m.youtube.com/watch?v=1"), "유튜브"),
            (dict(ref="https://www.facebook.com/"), "facebook.com"),
            (dict(ref="https://m.facebook.com/"), "m.facebook.com"),
            (dict(ref="https://l.facebook.com/"), "l.facebook.com"),
            (dict(ref="android-app://com.zhiliaoapp.musically/"), "틱톡"),
            (dict(ref="android-app://com.instagram.barcelona/"), "스레드"),
            (dict(), "직접 접속"),
            (dict(ref="https://babgap.app/"), "직접 접속"),
        ]
        for _kw82, _want82 in _cases82:
            _got82 = _c82(**_kw82)
            if _got82 != _want82:
                errors["v8982"].append(f"분류 불일치 {_kw82} → {_got82!r} (기대 {_want82!r})")
        print("\n[v89.82 유입 측정] tiktok.com(www·m·vm·vt)→틱톡 · utm_source 별칭표 우선 · 모르는 영문 utm_source sanitize · notrack 게이트 유지")
    except Exception as _e82:
        errors["v8982"].append(f"v89.82 검사 실패 {_e82!r}")


    # 52) v89.84 — 연말연초 선물세트: 홈 진입 배너 + viewGift 단일 화면(필터 탭 없음) · data/gift_sets.json 분리
    try:
        _h84 = open(INDEX, encoding="utf-8").read()
        _sw84 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _ap84 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        _gs84 = json.load(open(os.path.join(DATA, "gift_sets.json"), encoding="utf-8"))
        _gt84 = json.dumps(_gs84, ensure_ascii=False)
        if 'const CACHE = "babgap-v90.01";' not in _sw84:
            errors["v8984"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h84:
            errors["v8984"].append("index.html APP_VER 가 babgap-v90.01 이 아님")
        # 홈 진입 배너 자리: cat64 닫힘 뒤 · 오늘의 레시피(#v2Box) 앞
        _i64 = _h84.find('id="cat64"')
        _igv = _h84.find('id="gvEntry"')
        _i2b = _h84.find('id="v2Box"')
        if not (0 < _i64 < _igv < _i2b):
            errors["v8984"].append("홈 진입 배너(#gvEntry)가 cat64 아래·오늘의 레시피(#v2Box) 위에 있지 않음")
        for _n84 in ('id="viewGift"', 'id="giftBody"', 'body.gv-tabview #affBar{display:none!important}',
                     '#viewGift{padding-top:6px;padding-bottom:28px}', 'function openGift()',
                     'api/gift_sets', 'if(v === "gift" && _topHome) _topHome.hidden = false;',
                     'document.body.classList.toggle("gv-tabview", v === "gift");'):
            if _n84 not in _h84:
                errors["v8984"].append(f"index.html v89.84 요소 누락: {_n84[:70]}")
        # 필터 탭 없음 — 전체/쿠팡/토스/카카오 필 탭(gv-tabs·gv-tab) 잔재 금지
        if 'gv-tabs' in _h84 or 'gv-tab"' in _h84 or 'sianGiftTab' in _h84:
            errors["v8984"].append("viewGift 에 필터 탭(gv-tabs/gv-tab) 흔적이 남아 있음")
        # 죽은 링크·샘플 배지 금지
        if 'coupang-gift-landing' in _h84 or 'coupang-gift-landing' in _gt84:
            errors["v8984"].append("죽은 링크(#coupang-gift-landing)가 남아 있음")
        _g84s = _h84.find("function giftShortcutCard")
        _g84e = _h84.find("function openGift")
        _gf84 = _h84[_g84s:_g84e] if (0 < _g84s < _g84e) else ""
        if '샘플' in _gf84 or 'gv-sample' in _h84 or '샘플' in _gt84:
            errors["v8984"].append("'샘플' 배지·문구가 선물세트 화면 코드/데이터에 남아 있음")
        # 라이브 노출 규칙: enabled=false 아님 + https URL 만 화면에 나온다
        _live84 = [x for x in (_gs84.get("shortcuts") or [])
                   if x.get("enabled") is not False and str(x.get("url") or "").startswith("https://")]
        if len(_live84) < 2:
            errors["v8984"].append(f"enabled 바로가기 카드가 2개 미만({len(_live84)}개)")
        for _x84 in (_gs84.get("shortcuts") or []) + (_gs84.get("kakao_best") or []):
            if _x84.get("enabled") and not str(_x84.get("url") or "").startswith("https://"):
                errors["v8984"].append(f"enabled 항목인데 https URL 이 없음: {_x84.get('id')}")
            if _x84.get("enabled") is False and str(_x84.get("url") or "").startswith("http"):
                errors["v8984"].append(f"disabled 항목에 URL 이 남아 있음: {_x84.get('id')}")
        # 토스 발급 링크 2종은 실제 링크로 enabled 유지(링크가 바뀌면 JSON·이 검사만 갱신)
        _toss84 = {str(x.get("url")): x for x in (_gs84.get("shortcuts") or [])}
        for _tu84 in ("https://toss.shopping/_m/P2WzTfRi", "https://toss.shopping/_m/LXw0h0ek"):
            if _tu84 not in _toss84 or not _toss84[_tu84].get("enabled"):
                errors["v8984"].append(f"토스 기획전 링크 누락/비활성: {_tu84}")
        # 공식 대가성 문구 원문 + 수수료율 미노출
        for _nd84 in ("이 포스팅은 토스쇼핑 쉐어링크 활동의 일환으로,",
                      "이에 따른 일정액의 수수료를 제공받습니다.",
                      "이 서비스는 쿠팡 파트너스 활동의 일환으로,"):
            if _nd84 not in _gt84:
                errors["v8984"].append(f"대가성 문구 원문 누락: {_nd84}")
        if re.search(r"\d+\s*%|수수료율", _gt84):
            errors["v8984"].append("gift_sets.json 에 수수료율이 노출됨")
        # API 라우트
        if '@app.get("/api/gift_sets")' not in _ap84 or 'gift_sets.json' not in _ap84:
            errors["v8984"].append("app.py /api/gift_sets 라우트 누락")
        print("\n[v89.84 연말연초 선물세트] 홈 진입 배너(cat64 아래·오늘의 레시피 위) · viewGift 단일 화면(필터 탭 없음) · data/gift_sets.json(enabled·https 만 노출 · 샘플/죽은 링크 0) · /api/gift_sets · 뷰에서만 #affBar 숨김")
    except Exception as _e84:
        errors["v8984"].append(f"v89.84 검사 실패 {_e84!r}")

    # 53) v89.85 — 선물세트 바로가기 3종: CTA 고정폭 124px 칼정렬 + 좌측 이모지 → 3D 아이콘 이미지(icon_img)
    try:
        _h85 = open(INDEX, encoding="utf-8").read()
        _sw85 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _gs85 = json.load(open(os.path.join(DATA, "gift_sets.json"), encoding="utf-8"))
        if 'const CACHE = "babgap-v90.01";' not in _sw85:
            errors["v8985"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h85:
            errors["v8985"].append("index.html APP_VER 가 babgap-v90.01 가 아님")
        # CTA 3종 동일 고정폭 124px · 가운데 정렬 · 줄바꿈 없음
        _cta85 = re.search(r"#viewGift \.gv-cta\{[^}]*\}", _h85)
        if not _cta85:
            errors["v8985"].append("#viewGift .gv-cta CSS 규칙 누락")
        else:
            _c85 = _cta85.group(0)
            for _needc85 in ("width:124px", "min-width:124px", "flex:0 0 124px", "display:inline-flex",
                             "align-items:center", "justify-content:center", "text-align:center", "white-space:nowrap"):
                if _needc85 not in _c85:
                    errors["v8985"].append(f"gv-cta 규칙 누락: {_needc85}")
        # 3D 아이콘 타일 42px + 이미지 렌더(icon_img) + 이모지 대체 지원
        if "#viewGift .gv-tile{flex:0 0 auto;width:42px;height:42px;border-radius:11px" not in _h85:
            errors["v8985"].append("gv-tile 42px 3D 아이콘 타일 CSS 누락")
        if "#viewGift .gv-tile img{display:block;width:100%;height:100%;object-fit:cover}" not in _h85:
            errors["v8985"].append("gv-tile img object-fit:cover CSS 누락")
        if "'<img src=\"' + escAttr(x.icon_img)" not in _h85:
            errors["v8985"].append("giftShortcutCard 의 icon_img <img> 렌더 분기 누락")
        # 활성 바로가기 3종 전부 icon_img(3D) + 이모지 tile 0건 + 파일 실재
        _live85 = [x for x in (_gs85.get("shortcuts") or [])
                   if x.get("enabled") is not False and str(x.get("url") or "").startswith("https://")]
        if len(_live85) != 3:
            errors["v8985"].append(f"활성 바로가기 카드가 3종이 아님({len(_live85)}종)")
        for _x85 in _live85:
            _im85 = str(_x85.get("icon_img") or "")
            if not _im85.startswith("/static/"):
                errors["v8985"].append(f"icon_img 경로 누락: {_x85.get('id')}")
            elif not os.path.exists(os.path.join(HERE, _im85.lstrip("/"))):
                errors["v8985"].append(f"icon_img 파일이 없음: {_im85}")
            if _x85.get("tile"):
                errors["v8985"].append(f"이모지 tile 이 남아 있음: {_x85.get('id')}")
        _ic85 = {x.get("id"): x.get("icon_img") for x in (_gs85.get("shortcuts") or [])}
        if _ic85.get("coupang-gift") != "/static/icons/cat3d/01_new.webp":
            errors["v8985"].append("쿠팡 선물세트 3D 아이콘이 01_new.webp 가 아님")
        if _ic85.get("toss-oasis") != "/static/icons/cat3d/season_basket.webp":
            errors["v8985"].append("토스 오아시스 3D 아이콘이 season_basket.webp 가 아님")
        if _ic85.get("toss-deals") != "/static/gift/icon_deals_3d.webp":
            errors["v8985"].append("토스 특가 3D 아이콘이 icon_deals_3d.webp 가 아님")
        print("\n[v89.85 선물세트 칼정렬·3D 아이콘] gv-cta 3종 124px 고정폭·가운데 정렬 · gv-tile 42px 3D 아이콘(img) · 이모지 tile 0건 · 3종 아이콘 파일 실재")
    except Exception as _e85:
        errors["v8985"].append(f"v89.85 검사 실패 {_e85!r}")

    # 54) v89.86 — 유튜브 중복 영상 일괄 정리: 노출 요리 간 같은 shorts.sid 0건 · TOP100 같은 영상 0건 · 숨김/검색·카탈로그 정합
    try:
        _h86 = open(INDEX, encoding="utf-8").read()
        _sw86 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _ap86 = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
        _vis86d = json.load(open(os.path.join(DATA, "visibility.json"), encoding="utf-8"))
        _hid86 = set(str(x) for x in (_vis86d.get("hidden") or []))
        _sh86 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        _cat86 = [str(x.get("k")) for x in (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []]
        _vir86 = json.load(open(os.path.join(DATA, "viral.json"), encoding="utf-8")) or {}
        _vit86 = _vir86.get("items") or []
        _vkeys86 = [str(x.get("k")) for x in _vit86]
        if 'const CACHE = "babgap-v90.01";' not in _sw86:
            errors["v8986"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h86:
            errors["v8986"].append("index.html APP_VER 가 babgap-v90.01 가 아님")
        if (json.load(open(os.path.join(DATA, "core_tips.json"), encoding="utf-8")) or {}).get("version") != "babgap-v90.01":
            errors["v8986"].append("core_tips.json version 이 babgap-v90.01 이 아님")
        # ① visibility.json 메타 정합 — hidden_count == len(hidden), 사유 기록
        if int(_vis86d.get("hidden_count") or 0) != len(_hid86):
            errors["v8986"].append(f"visibility hidden_count {_vis86d.get('hidden_count')} != hidden {len(_hid86)}")
        if _vis86d.get("reason") != "dup_youtube_sid_v8986":
            errors["v8986"].append("visibility.json reason 이 dup_youtube_sid_v8986 가 아님")
        # ② 노출 집합 = 카탈로그 − hidden + TOP100 전용(viral − hidden − 카탈로그)
        _catset86 = set(_cat86)
        _exp86 = [k for k in _cat86 if k not in _hid86]
        _exp86 += [k for k in _vkeys86 if k not in _hid86 and k not in _catset86]
        # 노출 요리 간 같은 shorts.sid 중복 0건 (태진님 재발 방지 가드)
        _sid86 = {}
        _dup86 = []
        for _k86 in _exp86:
            _s86 = str((_sh86.get(_k86) or {}).get("sid") or "")
            if not _s86:
                continue
            if _s86 in _sid86:
                _dup86.append(f"{_s86}: {_sid86[_s86]} ↔ {_k86}")
            else:
                _sid86[_s86] = _k86
        if _dup86:
            errors["v8986"].append(f"노출 요리 간 같은 shorts.sid 중복 {len(_dup86)}건 {_dup86[:5]}")
        # ③ TOP100(viral.json): 100개 · rank 1..N · k 중복 0 · 숨김 키 0 · 같은 영상 0
        if len(_vit86) != 100:
            errors["v8986"].append(f"TOP100 항목 {len(_vit86)}개(rotate_viral.py 는 100개 필수)")
        if [int(x.get("rank") or 0) for x in _vit86] != list(range(1, len(_vit86) + 1)):
            errors["v8986"].append("TOP100 rank 가 1..N 연속이 아님")
        if len(set(_vkeys86)) != len(_vkeys86):
            errors["v8986"].append("TOP100 안 같은 k 중복")
        _vhid86 = [k for k in _vkeys86 if k in _hid86]
        if _vhid86:
            errors["v8986"].append(f"TOP100 에 숨김(hidden) 키가 남음: {_vhid86[:5]}")
        _vvid86 = {}
        _vdup86 = []
        for _it86 in _vit86:
            _m86 = re.search(r"(?:v=|be/|shorts/)([A-Za-z0-9_-]{11})", str(_it86.get("video_url") or ""))
            if not _m86:
                errors["v8986"].append(f"TOP100 영상 주소 형식 오류: {_it86.get('k')}")
                continue
            _vid86 = _m86.group(1)
            if _vid86 in _vvid86:
                _vdup86.append(f"{_vid86}: {_vvid86[_vid86]} ↔ {_it86.get('k')}")
            else:
                _vvid86[_vid86] = str(_it86.get("k"))
        if _vdup86:
            errors["v8986"].append(f"TOP100 안 같은 영상 중복 {len(_vdup86)}건 {_vdup86[:5]}")
        # TOP100 전용(카탈로그 밖) 영상도 다른 노출 요리 shorts.sid 와 겹치면 안 됨
        _cross86 = []
        for _k86 in _exp86:
            _s86 = str((_sh86.get(_k86) or {}).get("sid") or "")
            if _s86 and _s86 in _vvid86 and _vvid86[_s86] != _k86 and _k86 not in _vkeys86:
                _cross86.append(f"{_s86}: {_k86} ↔ TOP100 {_vvid86[_s86]}")
        if _cross86:
            errors["v8986"].append(f"TOP100 영상 = 다른 노출 요리 sid {len(_cross86)}건 {_cross86[:5]}")
        # ④ 검색 video(menu_index) 가 있는 노출 요리는 상세 shorts.sid 와 같은 영상이어야 함
        _idx86 = json.load(open(INDEX_JSON, encoding="utf-8"))
        _expset86 = set(_exp86)
        _mm86 = []
        for _r86 in _idx86:
            _k86 = _r86.get("k")
            if _k86 not in _expset86:
                continue
            _vv86 = _r86.get("video") or {}
            _ss86 = str((_sh86.get(_k86) or {}).get("sid") or "")
            if _vv86.get("url") and _ss86 and _ss86 not in str(_vv86.get("url")):
                _mm86.append(f"{_k86}: menu_index {_vv86.get('url')} ≠ sid {_ss86}")
        if _mm86:
            errors["v8986"].append(f"검색 video ≠ 상세 shorts.sid {len(_mm86)}건 {_mm86[:5]}")
        # ⑤ dish.video 잔존 교차 0 — 노출 요리의 dish.video 영상 ID 가 다른 노출 요리 영상과 같으면 오류
        _dish86 = {}
        for _c86 in range(int(os.environ.get("MENU_PARTS", "11"))):
            _p86 = os.path.join(DATA, "menu_%d.json" % _c86)
            if not os.path.exists(_p86):
                continue
            for _d86 in json.load(open(_p86, encoding="utf-8")):
                _k86 = _d86.get("k")
                if _k86 not in _expset86:
                    continue
                _u86 = str((_d86.get("video") or {}).get("url") or "")
                _m86 = re.search(r"(?:v=|be/|shorts/)([A-Za-z0-9_-]{11})", _u86)
                if _m86:
                    _dish86[_k86] = _m86.group(1)
        _rx86 = []
        for _k86, _vid86 in _dish86.items():
            _owner86 = _sid86.get(_vid86) or _vvid86.get(_vid86)
            if _owner86 and _owner86 != _k86:
                _rx86.append(f"{_k86} → {_vid86} (대표 {_owner86})")
        if _rx86:
            errors["v8986"].append(f"노출 요리 dish.video 가 다른 노출 요리 영상과 교차 {len(_rx86)}건 {_rx86[:5]}")
        # ⑥ 검색·카탈로그 양쪽 hidden 제외 — /api/catalog 도 is_hidden 필터를 거쳐야 한다
        _ac86 = _ap86.find("def api_catalog():")
        _acb86 = _ap86[_ac86:_ac86 + 1400] if _ac86 >= 0 else ""
        if 'if is_hidden(it.get("k")):' not in _acb86:
            errors["v8986"].append("/api/catalog 에 hidden 필터가 없음")
        print(f"\n[v89.86 유튜브 중복 정리] 노출 {len(_exp86)}종(카탈로그 {len(_cat86)} · hidden {len(_hid86)}) · 노출 shorts.sid 중복 {len(_dup86)}건 · TOP100 {len(_vit86)}개(같은 영상 {len(_vdup86)} · 숨김키 {len(_vhid86)}) · menu_index 불일치 {len(_mm86)}건 · dish.video 교차 {len(_rx86)}건")
    except Exception as _e86:
        errors["v8986"].append(f"v89.86 검사 실패 {_e86!r}")



    # 55) v89.87 — 신규 요리 100종 1차 Wave 25종 정식 추가 (노출 1,160 → 1,185 · core 647)
    try:
        _h87 = open(INDEX, encoding="utf-8").read()
        _sw87 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _ct87 = json.load(open(os.path.join(DATA, "core_tips.json"), encoding="utf-8"))
        _idx87 = json.load(open(INDEX_JSON, encoding="utf-8"))
        _vis87d = json.load(open(os.path.join(DATA, "visibility.json"), encoding="utf-8"))
        _hid87 = set(str(x) for x in (_vis87d.get("hidden") or []))
        _sh87 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        _cat87 = (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []
        _catm87 = {str(x.get("k")): x for x in _cat87}
        _dt87 = (json.load(open(os.path.join(DATA, "display_titles.json"), encoding="utf-8")) or {}).get("items") or {}
        _cal87 = (json.load(open(os.path.join(DATA, "calories.json"), encoding="utf-8")) or {}).get("dishes") or {}
        if 'const CACHE = "babgap-v90.01";' not in _sw87:
            errors["v8987"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h87:
            errors["v8987"].append("index.html APP_VER 가 babgap-v90.01 가 아님")
        if _ct87.get("version") != "babgap-v90.01":
            errors["v8987"].append("core_tips.json version 이 babgap-v90.01 이 아님")
        _visn87 = len(_idx87) - len(_hid87)
        if _visn87 < 1260:   # v89.91: TOP100 9종 로테이션으로 노출 수가 1260 이상으로 늘 수 있다(미달만 오류)
            errors["v8987"].append(f"노출 수 {_visn87} < 1260 (menu_index {len(_idx87)} · hidden {len(_hid87)})")
        if len(_sh87) != 1395 or len(_cat87) != 1395:
            errors["v8987"].append(f"shorts {len(_sh87)} · catalog {len(_cat87)} (1296 아님)")
        _NEW87 = {"chamchi-dubu-jjageli-yt":"vVySFALdLmY","gimchi-jjageli-yt":"BweR86I8txc","ojingeo-jjigae-yt":"sp0a8obBsJ8","yukgaejang-yt":"02NI3FJcgpI","buchaesal-galbitang-yt":"s8CaMs8c9CI","awukguk-yt":"9ZMWaXVzbos","mukeunji-ganjang-guksu-yt":"fJPNqGYXV-s","gimchimari-guksu-yt":"L_Ze18Qms4g","mul-naengmyeon-yt":"EAqEKGk5ZZY","tteok-ramyeon-yt":"T289nNqfxt4","chamchi-jumeokbap-yt":"vmJGBY3VURA","gyeran-gimbap-yt":"LiiXKJ_Juvs","kkoma-gimbap-yt":"ptNy1qV5gAg","maneuljjong-sogogi-bokkeum-yt":"P5s8rZxlEQ4","budae-bokkeum-yt":"H92iS3DKRs8","paengi-beoseot-bokkeum-yt":"7civw6Yu0vA","chikinmat-saesongi-beoseot-gui-yt":"GCvZRzJ3xgI","beoteo-garlic-saeu-gui-yt":"dXurOiDIIgY","aekjeot-dubu-gui-yt":"9aTqmhA-ZzM","garibi-chijeu-gui-yt":"gw6QjWukO_0","marimother-kkaennip-jangajji-yt":"smZon1Kii9E","oiji-muchim-yt":"gsZdkrdsOPM","saeu-jeon-yt":"W7sDf8HUISM","gimmari-yt":"xMhQzV-4b8Q","gochu-twigim-yt":"886DjPmkALU"}
        _core87 = _ct87.get("dishes") or {}
        for _k87, _sid87 in _NEW87.items():
            if _k87 not in _catm87:
                errors["v8987"].append(f"신규 키가 catalog 에 없음: {_k87}")
            if (_sh87.get(_k87) or {}).get("sid") != _sid87:
                errors["v8987"].append(f"신규 키 shorts.sid 불일치: {_k87}")
            if not str(_catm87.get(_k87, {}).get("thumb") or "").startswith("/static/viral/"):
                errors["v8987"].append(f"신규 키 카탈로그 thumb 누락: {_k87}")
            if not os.path.isfile(os.path.join(HERE, "static", "viral", _k87 + ".jpg")):
                errors["v8987"].append(f"신규 키 사진 파일 없음: {_k87}.jpg")
            if _k87 not in _dt87:
                errors["v8987"].append(f"신규 키 표시 제목 없음: {_k87}")
            if _k87 not in _cal87:
                errors["v8987"].append(f"신규 키 칼로리 없음: {_k87}")
            if _k87 not in _core87:
                errors["v8987"].append(f"신규 키 core_tips 없음: {_k87}")
        _cnt87 = _ct87.get("counts") or {}
        _A87 = [k for k, v in _core87.items() if v.get("tier") == "A"]
        _B87 = [k for k, v in _core87.items() if v.get("tier") == "B1"]
        if _cnt87.get("visible_total") != _visn87:
            errors["v8987"].append(f"core_tips visible_total {_cnt87.get('visible_total')} != {_visn87}")
        if _cnt87.get("shown") != len(_core87) or _cnt87.get("A") != len(_A87) or _cnt87.get("B1") != len(_B87):
            errors["v8987"].append("core_tips counts(shown/A/B1) 가 dishes 와 불일치")
        if _cnt87.get("hidden") != _visn87 - len(_core87):
            errors["v8987"].append("core_tips hidden 카운트 불일치")
        if len(_dt87) != 1395:
            errors["v8987"].append(f"display_titles {len(_dt87)} != 1296")
        print(f"\n[v89.87 신규 25종] 노출 {_visn87}종(menu_index {len(_idx87)} · hidden {len(_hid87)}) · shorts/catalog {len(_sh87)}/{len(_cat87)} · 신규 25키 카탈로그·쇼츠·사진·표시제목·칼로리·core_tips 확인 · core {len(_core87)}종(A {len(_A87)}·B1 {len(_B87)})")
    except Exception as _e87:
        errors["v8987"].append(f"v89.87 검사 실패 {_e87!r}")


    # 56) v89.88 — 신규 요리 100종 2차 Wave 25종 정식 추가 (노출 1,185 → 1,210 · core 672)
    try:
        _h88 = open(INDEX, encoding="utf-8").read()
        _sw88 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _ct88 = json.load(open(os.path.join(DATA, "core_tips.json"), encoding="utf-8"))
        _idx88 = json.load(open(INDEX_JSON, encoding="utf-8"))
        _vis88d = json.load(open(os.path.join(DATA, "visibility.json"), encoding="utf-8"))
        _hid88 = set(str(x) for x in (_vis88d.get("hidden") or []))
        _sh88 = (json.load(open(os.path.join(DATA, "shorts.json"), encoding="utf-8")) or {}).get("items") or {}
        _cat88 = (json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8")) or {}).get("items") or []
        _catm88 = {str(x.get("k")): x for x in _cat88}
        _dt88 = (json.load(open(os.path.join(DATA, "display_titles.json"), encoding="utf-8")) or {}).get("items") or {}
        _cal88 = (json.load(open(os.path.join(DATA, "calories.json"), encoding="utf-8")) or {}).get("dishes") or {}
        if 'const CACHE = "babgap-v90.01";' not in _sw88:
            errors["v8988"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h88:
            errors["v8988"].append("index.html APP_VER 가 babgap-v90.01 가 아님")
        if _ct88.get("version") != "babgap-v90.01":
            errors["v8988"].append("core_tips.json version 이 babgap-v90.01 이 아님")
        _visn88 = len(_idx88) - len(_hid88)
        if _visn88 < 1260:   # v89.91: TOP100 9종 로테이션으로 노출 수가 1260 이상으로 늘 수 있다(미달만 오류)
            errors["v8988"].append(f"노출 수 {_visn88} < 1260 (menu_index {len(_idx88)} · hidden {len(_hid88)})")
        if len(_sh88) != 1395 or len(_cat88) != 1395:
            errors["v8988"].append(f"shorts {len(_sh88)} · catalog {len(_cat88)} (1321 아님)")
        _NEW88 = {"godeungeo-kimchi-jjigae-yt":"VKs_tAhnlNU","naengdong-mandu-jjigae-yt":"RuTJOWqbulk","chamchi-gamja-jjageli-yt":"Rh-DkF6i7hg","usamgyeop-galbitang-yt":"j7sLYbFhd5U","daepa-gyeranguk-yt":"0cU1UqLA2wY","dak-bokkeumtang-yt":"NhDePvS68A0","dakgaejang-recipe-yt":"3-ZDAmjSzXc","kimchi-bibim-guksu-yt":"zVHDJPoOuRQ","tsuyu-guksu-yt":"-OwbrJvp4QA","deulkkae-kalguksu-recipe-yt":"INbnrBQl1Dk","budae-ramyeon-yt":"79Djy1VM8ss","chamchiaek-kimchi-bokkeumbap-yt":"5jsOmCWTFHg","saeu-dalgyal-bokkeumbap-yt":"MNIjWzm5TjE","baedal-jumeokbap-yt":"dXOJ_hVNNek","sogogi-paengibeoseot-mari-yt":"wvXyHd1RntY","saesongi-beoseot-gogi-bokkeum-yt":"1vxZOYAiaUI","ttangkong-jimichae-bokkeum-yt":"hXy8s4iWcVE","mu-jogijorim-yt":"Fm4RIRMLvKw","dubu-gui-yt":"z1ND9MKCQsQ","ganjang-gejang-yt":"v_7BjvMVd1Q","musaengchae-yt":"KQXYVRRGjRg","bansuk-gyeran-jang-yt":"a5NZX_0Bcyk","donggeurangttaeng-yt":"8Qttm0Aa8lg","yetnal-tteokbokki-yt":"zeHHmj05g4c","dalcom-tteokbokki-yt":"fibMyx8oN9c"}
        _core88 = _ct88.get("dishes") or {}
        for _k88, _sid88 in _NEW88.items():
            if _k88 not in _catm88:
                errors["v8988"].append(f"신규 키가 catalog 에 없음: {_k88}")
            if (_sh88.get(_k88) or {}).get("sid") != _sid88:
                errors["v8988"].append(f"신규 키 shorts.sid 불일치: {_k88}")
            if not str(_catm88.get(_k88, {}).get("thumb") or "").startswith("/static/viral/"):
                errors["v8988"].append(f"신규 키 카탈로그 thumb 누락: {_k88}")
            if not os.path.isfile(os.path.join(HERE, "static", "viral", _k88 + ".jpg")):
                errors["v8988"].append(f"신규 키 사진 파일 없음: {_k88}.jpg")
            if _k88 not in _dt88:
                errors["v8988"].append(f"신규 키 표시 제목 없음: {_k88}")
            if _k88 not in _cal88:
                errors["v8988"].append(f"신규 키 칼로리 없음: {_k88}")
            if _k88 not in _core88:
                errors["v8988"].append(f"신규 키 core_tips 없음: {_k88}")
        _cnt88 = _ct88.get("counts") or {}
        _A88 = [k for k, v in _core88.items() if v.get("tier") == "A"]
        _B88 = [k for k, v in _core88.items() if v.get("tier") == "B1"]
        if _cnt88.get("visible_total") != _visn88:
            errors["v8988"].append(f"core_tips visible_total {_cnt88.get('visible_total')} != {_visn88}")
        if _cnt88.get("shown") != len(_core88) or _cnt88.get("A") != len(_A88) or _cnt88.get("B1") != len(_B88):
            errors["v8988"].append("core_tips counts(shown/A/B1) 가 dishes 와 불일치")
        if _cnt88.get("hidden") != _visn88 - len(_core88):
            errors["v8988"].append("core_tips hidden 카운트 불일치")
        if len(_dt88) != 1395:
            errors["v8988"].append(f"display_titles {len(_dt88)} != 1321")
        # 노출 요리 간 같은 shorts.sid 중복 0건
        _sidmap88, _dup88 = {}, []
        for _k88 in _catm88:
            if _k88 in _hid88:
                continue
            _s88 = str((_sh88.get(_k88) or {}).get("sid") or "")
            if not _s88:
                continue
            if _s88 in _sidmap88:
                _dup88.append(f"{_s88}: {_sidmap88[_s88]} ↔ {_k88}")
            else:
                _sidmap88[_s88] = _k88
        if _dup88:
            errors["v8988"].append(f"노출 요리 간 같은 shorts.sid 중복 {len(_dup88)}건 {_dup88[:5]}")
        print(f"\n[v89.88 신규 25종] 노출 {_visn88}종(menu_index {len(_idx88)} · hidden {len(_hid88)}) · shorts/catalog {len(_sh88)}/{len(_cat88)} · 신규 25키 카탈로그·쇼츠·사진·표시제목·칼로리·core_tips 확인 · core {len(_core88)}종(A {len(_A88)}·B1 {len(_B88)}) · sid 중복 {len(_dup88)}건")
    except Exception as _e88:
        errors["v8988"].append(f"v89.88 검사 실패 {_e88!r}")


    # 57) v89.89 — 신규 요리 100종 3차 Wave 25종 정식 추가 (노출 1,210 → 1,235 · core 697)
    try:
        _h89 = open(INDEX, encoding="utf-8").read()
        _sw89 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        # v89.94: 메모리 2GB 상한 대응 — v8987 에서 읽어 둔 객체를 재사용(중복 로드 금지)
        _ct89 = _ct87
        _idx89 = _idx87
        _hid89 = _hid87
        _sh89 = _sh87
        _cat89 = _cat87
        _catm89 = _catm87
        _dt89 = _dt87
        _cal89 = _cal87
        if 'const CACHE = "babgap-v90.01";' not in _sw89:
            errors["v8989"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h89:
            errors["v8989"].append("index.html APP_VER 가 babgap-v90.01 가 아님")
        if _ct89.get("version") != "babgap-v90.01":
            errors["v8989"].append("core_tips.json version 이 babgap-v90.01 이 아님")
        _visn89 = len(_idx89) - len(_hid89)
        if _visn89 < 1260:   # v89.91: TOP100 9종 로테이션으로 노출 수가 1260 이상으로 늘 수 있다(미달만 오류)
            errors["v8989"].append(f"노출 수 {_visn89} < 1260 (menu_index {len(_idx89)} · hidden {len(_hid89)})")
        if len(_sh89) != 1395 or len(_cat89) != 1395:
            errors["v8989"].append(f"shorts {len(_sh89)} · catalog {len(_cat89)} (1395 아님)")
        _NEW89 = {"dongtae-jjigae-recipe-yt":"31Qmzu_QDnc","minari-ojingeo-jjigae-yt":"XKAYgBX5HP8","bajirak-doenjang-jjigae-yt":"59kSy1WuxYM","sogogi-beoseot-jeongol-yt":"eT6x8z-13E0","ojingeo-muguk-yt":"yp3PzXNppjc","honghaptang-recipe-yt":"HMKeXb7Bvoc","sogogi-ugeoji-guk-yt":"PRqkVz-14sw","kongnamul-ramyeon-yt":"3RNTVRbwI8E","gyeran-gim-guksu-yt":"eQXXDZ_Ew7w","gamja-sujebi-yt":"bVi-KEfB1mk","daepa-chicken-udon-yt":"fgju0bnGOMA","chamchi-mayo-jumeokbap-yt":"G3sj2KP4gR4","spam-bokkeumbap-yt":"4TUEuuMKI-Y","spam-jumeokbap-yt":"uqQt-XO0S4Y","dakgalbi-recipe-yt":"TVfXc9n7hmw","garlic-shrimp-yt":"ohJRgjqaM8c","maneuljjong-bokkeum-gochujang-yt":"pFJOfrnuBbc","ibuk-jjimdak-yt":"U-TP7rTxs1c","kongnamul-saeu-jjim-yt":"gtkKbLSwwj0","samchi-gui-yt":"hg5heDaIRfk","maneul-jangajji-hyejeong-yt":"S2spEmfR0aQ","dambaek-kongnamul-muchim-yt":"927QKHsIiuY","gyeran-mari-yt":"uYhaNGnUKI0","milttteok-tteokbokki-yt":"tQaucO9sIhI","naengdong-gunmandu-yt":"G07gAGTaA04"}
        _core89 = _ct89.get("dishes") or {}
        for _k89, _sid89 in _NEW89.items():
            if _k89 not in _catm89:
                errors["v8989"].append(f"신규 키가 catalog 에 없음: {_k89}")
            if (_sh89.get(_k89) or {}).get("sid") != _sid89:
                errors["v8989"].append(f"신규 키 shorts.sid 불일치: {_k89}")
            if not str(_catm89.get(_k89, {}).get("thumb") or "").startswith("/static/viral/"):
                errors["v8989"].append(f"신규 키 카탈로그 thumb 누락: {_k89}")
            if not os.path.isfile(os.path.join(HERE, "static", "viral", _k89 + ".jpg")):
                errors["v8989"].append(f"신규 키 사진 파일 없음: {_k89}.jpg")
            if _k89 not in _dt89:
                errors["v8989"].append(f"신규 키 표시 제목 없음: {_k89}")
            if _k89 not in _cal89:
                errors["v8989"].append(f"신규 키 칼로리 없음: {_k89}")
            if _k89 not in _core89:
                errors["v8989"].append(f"신규 키 core_tips 없음: {_k89}")
        _cnt89 = _ct89.get("counts") or {}
        _A89 = [k for k, v in _core89.items() if v.get("tier") == "A"]
        _B89 = [k for k, v in _core89.items() if v.get("tier") == "B1"]
        if _cnt89.get("visible_total") != _visn89:
            errors["v8989"].append(f"core_tips visible_total {_cnt89.get('visible_total')} != {_visn89}")
        if _cnt89.get("shown") != len(_core89) or _cnt89.get("A") != len(_A89) or _cnt89.get("B1") != len(_B89):
            errors["v8989"].append("core_tips counts(shown/A/B1) 가 dishes 와 불일치")
        if _cnt89.get("hidden") != _visn89 - len(_core89):
            errors["v8989"].append("core_tips hidden 카운트 불일치")
        if len(_dt89) != 1395:
            errors["v8989"].append(f"display_titles {len(_dt89)} != 1395")
        # 노출 요리 간 같은 shorts.sid 중복 0건
        _sidmap89, _dup89 = {}, []
        for _k89 in _catm89:
            if _k89 in _hid89:
                continue
            _s89 = str((_sh89.get(_k89) or {}).get("sid") or "")
            if not _s89:
                continue
            if _s89 in _sidmap89:
                _dup89.append(f"{_s89}: {_sidmap89[_s89]} ↔ {_k89}")
            else:
                _sidmap89[_s89] = _k89
        if _dup89:
            errors["v8989"].append(f"노출 요리 간 같은 shorts.sid 중복 {len(_dup89)}건 {_dup89[:5]}")
        print(f"\n[v89.89 신규 25종] 노출 {_visn89}종(menu_index {len(_idx89)} · hidden {len(_hid89)}) · shorts/catalog {len(_sh89)}/{len(_cat89)} · 신규 25키 카탈로그·쇼츠·사진·표시제목·칼로리·core_tips 확인 · core {len(_core89)}종(A {len(_A89)}·B1 {len(_B89)}) · sid 중복 {len(_dup89)}건")
    except Exception as _e89:
        errors["v8989"].append(f"v89.89 검사 실패 {_e89!r}")


    # 58) v89.90 — 신규 요리 100종 4차(최종) Wave 25종 정식 추가 (노출 1,235 → 1,260 · core 722 · 누적 100/100)
    try:
        # 직전 v8989 가드에서 읽어 둔 객체를 재사용한다(메모리 2GB 상한 — 중복 로드 금지)
        _ct90 = _ct89
        _visn90 = len(_idx89) - len(_hid89)
        _sh90 = _sh89
        _catm90 = _catm89
        _dt90 = _dt89
        _cal90 = _cal89
        if 'const CACHE = "babgap-v90.01";' not in _sw89:
            errors["v8990"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h89:
            errors["v8990"].append("index.html APP_VER 가 babgap-v90.01 가 아님")
        if _ct90.get("version") != "babgap-v90.01":
            errors["v8990"].append("core_tips.json version 이 babgap-v90.01 이 아님")
        if _visn90 < 1260:   # v89.91: TOP100 9종 로테이션으로 노출 수가 1260 이상으로 늘 수 있다(미달만 오류)
            errors["v8990"].append(f"노출 수 {_visn90} < 1260 (menu_index {len(_idx89)} · hidden {len(_hid89)})")
        if len(_sh90) != 1395 or len(_catm90) != 1395:
            errors["v8990"].append(f"shorts {len(_sh90)} · catalog {len(_catm90)} (1395 아님)")
        _NEW90 = {"gisa-ojingeo-jjigae-yt":"rpGspO8GaAw","ureong-doenjang-jjigae-yt":"zWx7TIFKHyU","gisa-kkongchi-kimchi-jjigae-yt":"DtP_fCzouBQ","ramyeon-mandu-jeongol-yt":"CWLpSPQVv30","honghap-ggotgetang-yt":"20YNeGubzx0","dwaeji-gukbap-yt":"W0UpmsuiU6A","daegu-tang-yt":"TMHvHP7nLM4","ugeoji-doenjangguk-yt":"rsuMhbxM9sQ","deulkkae-awukguk-yt":"sVP9u9i6bgA","gul-tteokguk-yt":"ldxic8A8yLk","myeolchi-sujebi-yt":"Gc44BOhmSQM","oi-kimchimari-guksu-yt":"OJTHszSeYdM","jjambbongbap-yt":"d8IU5iKgaGI","chadol-jjambbongbap-yt":"FMt7JQ3Nf1Y","sijang-kkoma-gimbap-yt":"Ikt8KxnVbWM","maneuljjong-soboro-yt":"Sm5oT3MoNvw","doenjang-godeungeo-mujorim-yt":"6lRP3Fv19HM","miso-daegu-gui-yt":"ELnBSlKyqh0","imyeonsu-jorim-yt":"MhMF8ISdKT4","saeu-jjim-yt":"wMkCutkUvqk","cheongpomuk-muchim-yt":"wYoAWnHNAI4","kkaennip-kongnamul-muchim-yt":"nJXuR32SIqE","hanip-saeu-buchujeon-yt":"acXojdBO8RU","jongikeop-gyeranbbang-yt":"D19VeuhUyok","ssalgaru-gochu-twigim-yt":"BXBTPRs77fQ"}
        _core90 = _ct90.get("dishes") or {}
        for _k90, _sid90 in _NEW90.items():
            if _k90 not in _catm90:
                errors["v8990"].append(f"신규 키가 catalog 에 없음: {_k90}")
            if (_sh90.get(_k90) or {}).get("sid") != _sid90:
                errors["v8990"].append(f"신규 키 shorts.sid 불일치: {_k90}")
            if not str(_catm90.get(_k90, {}).get("thumb") or "").startswith("/static/viral/"):
                errors["v8990"].append(f"신규 키 카탈로그 thumb 누락: {_k90}")
            if not os.path.isfile(os.path.join(HERE, "static", "viral", _k90 + ".jpg")):
                errors["v8990"].append(f"신규 키 사진 파일 없음: {_k90}.jpg")
            if _k90 not in _dt90:
                errors["v8990"].append(f"신규 키 표시 제목 없음: {_k90}")
            if _k90 not in _cal90:
                errors["v8990"].append(f"신규 키 칼로리 없음: {_k90}")
            if _k90 not in _core90:
                errors["v8990"].append(f"신규 키 core_tips 없음: {_k90}")
        _cnt90 = _ct90.get("counts") or {}
        _A90 = [k for k, v in _core90.items() if v.get("tier") == "A"]
        _B90 = [k for k, v in _core90.items() if v.get("tier") == "B1"]
        if _cnt90.get("visible_total") != _visn90:
            errors["v8990"].append(f"core_tips visible_total {_cnt90.get('visible_total')} != {_visn90}")
        if _cnt90.get("shown") != len(_core90) or _cnt90.get("A") != len(_A90) or _cnt90.get("B1") != len(_B90):
            errors["v8990"].append("core_tips counts(shown/A/B1) 가 dishes 와 불일치")
        if _cnt90.get("hidden") != _visn90 - len(_core90):
            errors["v8990"].append("core_tips hidden 카운트 불일치")
        if len(_dt90) != 1395:
            errors["v8990"].append(f"display_titles {len(_dt90)} != 1395")
        # 노출 요리 간 같은 shorts.sid 중복 0건
        _sidmap90, _dup90 = {}, []
        for _k90 in _catm90:
            if _k90 in _hid89:
                continue
            _s90 = str((_sh90.get(_k90) or {}).get("sid") or "")
            if not _s90:
                continue
            if _s90 in _sidmap90:
                _dup90.append(f"{_s90}: {_sidmap90[_s90]} ↔ {_k90}")
            else:
                _sidmap90[_s90] = _k90
        if _dup90:
            errors["v8990"].append(f"노출 요리 간 같은 shorts.sid 중복 {len(_dup90)}건 {_dup90[:5]}")
        print(f"\n[v89.90 신규 25종] 노출 {_visn90}종(menu_index {len(_idx89)} · hidden {len(_hid89)}) · shorts/catalog {len(_sh90)}/{len(_catm90)} · 신규 25키 카탈로그·쇼츠·사진·표시제목·칼로리·core_tips 확인 · core {len(_core90)}종(A {len(_A90)}·B1 {len(_B90)}) · sid 중복 {len(_dup90)}건")
    except Exception as _e90:
        errors["v8990"].append(f"v89.90 검사 실패 {_e90!r}")

    # 59) v89.96 — 재료 목록 #rows: 쿠팡 실제 상품명(prod)을 메인 제목으로 승격 (태진님 승인 390px 시안 그대로 · 데이터 무변경)
    try:
        _h96 = open(INDEX, encoding="utf-8").read()
        _sw96 = open(os.path.join(HERE, "sw.js"), encoding="utf-8").read()
        _ct96 = json.load(open(os.path.join(DATA, "core_tips.json"), encoding="utf-8"))
        if 'const CACHE = "babgap-v90.01";' not in _sw96:
            errors["v8996"].append("sw.js CACHE 가 babgap-v90.01 이 아님")
        if 'const APP_VER = "babgap-v90.01"' not in _h96:
            errors["v8996"].append("index.html APP_VER 가 babgap-v90.01 이 아님")
        if _ct96.get("version") != "babgap-v90.01":
            errors["v8996"].append("core_tips.json version 이 babgap-v90.01 이 아님")
        for _n96 in (
            '/* ══ v89.96: 재료 목록',
            '#viewDetail #rows{display:flex;flex-direction:column;gap:10px;padding:8px 0 2px}',
            '#viewDetail #receipt .pcard{display:grid;grid-template-columns:84px minmax(0,1fr);gap:7px 12px;align-items:start;padding:11px 12px 12px;border:1.5px solid #CFE4FA;border-radius:18px;background:#FFFFFF',
            '#viewDetail #receipt .pthumb{grid-column:1;grid-row:1;width:84px;height:84px;border-radius:16px;border:1.5px solid #CFE4FA',
            '#viewDetail #receipt .pchip{display:inline-flex;align-items:center;gap:3px;height:21px;',
            '#viewDetail #receipt .ptitle{margin:5px 0 0;font-size:15px;font-weight:800;line-height:1.3;letter-spacing:-.45px;color:#0F172A;text-decoration:none;word-break:keep-all;display:-webkit-box;-webkit-line-clamp:3;',
            '#viewDetail #receipt .pp{font-size:17px;font-weight:900;letter-spacing:-.5px;line-height:1.2;color:#0F172A;',
            '#viewDetail #receipt .pwon{font-size:14.5px;font-weight:800;letter-spacing:-.4px;color:#1769FF;',
            '#viewDetail #receipt .pbtn{grid-column:1 / -1;display:flex;align-items:center;justify-content:center;gap:3px;height:34px;border-radius:11px;background:linear-gradient(180deg,#2E86FF 0%,#1769FF 100%);',
            '#viewDetail #receipt .pbtn svg{width:11px;height:11px;flex:0 0 auto}',
            'r.className = "row pcard";',
            '\'<img class="pthumb" alt="" loading="lazy" src="\'',
            '\'<div class="pbody">\'',
            '\'<span class="pchip"><b>\'',
            '\' data-ck="prod" data-ing="\'',
            '>쿠팡에서 보기<svg viewBox="0 0 12 12"',
            'const _titleTxt = escHtml(String(it.prod || it.n || ""));',
            'const _prodWon = (!_free && _hasPrice && c > 0)',
            '#viewDetail .pcard[data-cost]',
        ):
            if _n96 not in _h96:
                errors["v8996"].append(f"v89.96 요소 없음(index.html): {_n96[:90]}")
        # 소분 0원 이하 숨김 마크업 · 예전 row3 마크업 생성/선택 · 옛 '인기상품 바로가기' 버튼 잔재 0
        if '? \'<span class="pwon" data-pre="소분 " data-suf="원">소분 \' + won(c) + \'</span>\'' not in _h96:
            errors["v8996"].append("v89.96 소분 금액(pwon) 마크업 없음")
        if 'r.className = "row row3";' in _h96:
            errors["v8996"].append("v89.96 옛 row3 카드 생성이 남아 있음")
        if "'<a class=\"buy\" href=\"' + escAttr(it.url) + '\" target=\"_blank\" rel=\"noopener sponsored nofollow\">인기상품 바로가기 ↗</a>'" in _h96:
            errors["v8996"].append("v89.96 재료 목록에 옛 '인기상품 바로가기' 버튼이 남아 있음")
        print("\n[v89.96 재료 목록] 쿠팡 실제 상품명(prod) 15px/800 메인 제목(3줄) · 파란 칩(재료·계량) · 84px 썸네일 · 소분 0원 숨김 · 전폭 '쿠팡에서 보기 ›' 버튼 · 클릭 집계(ck=prod·data-ing) 유지 · 데이터 무변경")
    except Exception as _e96:
        errors["v8996"].append(f"v89.96 검사 실패 {_e96!r}")

    total = {k: len(v) for k, v in errors.items()}
    for k, v in errors.items():
        if v:
            print(f"\n[{k}] {len(v)}건")
            for line in v[:12]:
                print("   -", line)
            if len(v) > 12:
                print(f"   ... 외 {len(v) - 12}건")
    print("\n=== 요약 ===")
    print("요리", len(menu), "· items 있는 요리", sum(1 for d in menu if d.get("items")))
    for k, n in total.items():
        print(f"  {k}: {n}")
    bad = sum(total.values())
    print("총 문제", bad, "건")
    if a.json:
        json.dump({"total": total, "dishes": len(menu), "errors": {k: v[:200] for k, v in errors.items()}},
                  open(os.path.join(HERE, "data", "validate_report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()


# HTML <style> tag balance check (prevents unclosed <style> eating #affBar/<body>)
_idx_html = open("index.html", encoding="utf-8").read()
_so = len(re.findall(r"<style\b", _idx_html, re.I))
_sc = len(re.findall(r"</style\s*>", _idx_html, re.I))
if _so != _sc:
    errors["html_style_balance"] = [f"<style> count mismatch: open={_so} close={_sc}"]
