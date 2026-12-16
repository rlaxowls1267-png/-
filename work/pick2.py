# -*- coding: utf-8 -*-
"""가격이 빈 재료용 상품 고르기 — small_pack.pick 보다 이름 규칙을 조금 넓힌 판.

small_pack.pick 은 '재료 이름이 상품명 머리에 와야' 해서 '소갈비살·크래미(F2)' 같은
정상 상품도 버린다. 여기서는
  · 괄호 밖 상품명에 재료 이름이 '낱말로' 들어 있고(앞이 한글로 붙어 있지 않고)
  · 이름 뒤에 붙은 말이 '다른 가공품'(제스트·시럽·차·페스토…)이 아니면
같은 재료로 보고, 집밥 1~2인분에 맞는 팩(3만원·6kg 이하) 중 100g당이 싼 것을 고른다.
"""
import re

import price_source as ps

DENY_TAIL = ("제스트", "시럽", "주스", "즙", "잼", "쨈", "차", "캔디", "과자", "쿠키", "빵",
             "케이크", "소스", "드레싱", "가루", "분말", "파우더", "오일", "식초", "초콜릿",
             "아이스크림", "요거트", "요구르트", "스무디", "칩", "스낵", "안주", "선물", "세트",
             "통조림", "캔", "밀키트", "반찬", "도시락", "김밥", "볶음밥", "만두", "피클", "장아찌",
             "절임", "무침", "조림", "찜", "튀김", "구이", "스테이크", "탕", "국", "찌개",
             "액상", "농축", "엑기스", "환", "정", "식", "페스토", "크림", "무스", "샐러드",
             "전", "떡", "면", "국수", "라면", "우동", "파스타", "스프", "밥", "죽", "카레",
             "젤리", "푸딩", "맛", "향", "분", "캔디", "양갱", "부각", "튀각", "조미", "훈제",
             "말랭이", "무침용", "볶음용", "비빔용")
ALLOW_TAIL = ("살", "순살", "살코기", "국거리", "구이용", "찜용", "불고기용", "다짐육", "앞다리",
              "뒷다리", "목살", "삼겹", "슬라이스", "채", "다진", "손질", "깐", "국산", "국내산")
MULTI_WORDS = ("골라", "택1", "모둠", "혼합", "믹스", "증정", "선택", "세트", "mix", "패키지")
GENERIC = {"소스", "양념", "육수", "나물", "버섯", "견과류", "해산물", "생선", "회", "채소", "야채",
           "해물", "재료", "기름", "조미료", "장아찌", "허브", "향신료", "잎", "순", "속",
           "소금후추", "양념장", "고명", "마", "기", "약간", "쌀밥", "불닭볶음면"}


def _flat(s):
    return re.sub(r"\s+", "", str(s or "").lower())


def _noparen(s):
    return re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", str(s or ""))


def title_ok(name, title):
    n = _flat(name)
    if not n:
        return False
    base = _noparen(title)
    tb = _flat(base)
    tt = _flat(title)
    if any(w in tt for w in MULTI_WORDS):
        return False
    if n not in tb:
        return False
    bad = [w for w in ps.PROCESSED if _flat(w) not in n]
    for w in bad:
        if _flat(w) in tb:
            return False
    for m in re.finditer(re.escape(n), tb):
        i, j = m.start(), m.end()
        if i > 0 and re.match(r"[가-힣a-z0-9]", tb[i - 1]):
            continue                    # 앞에 한글이 붙어 다른 낱말(사과매실)
        tail = tb[j:j + 4]
        if not tail:
            return True
        if re.match(r"^[a-z]?\d", tail):
            return True                 # 바로 용량(크래미F1KG·두반장2040g)
        if any(tail.startswith(w) for w in ALLOW_TAIL if not n.endswith(w)):
            return True
        if any(tail.startswith(w) for w in DENY_TAIL if not n.endswith(w)):
            continue
        if re.match(r"^[,\s\(\)\[\]\-–·/]", tail):
            return True
        continue
    return False


def pick(name, cards, use_g, cat_cap=None, want=3, any_platform=False):
    if name in GENERIC:
        return None
    rows = []
    for c in cards:
        if "쿠팡" not in c.get("platform", "") and not any_platform:
            continue
        if not c.get("available", True):
            continue
        pg = c.get("pack_g") or 0
        price = c.get("price") or 0
        if not pg or not price:
            continue
        if price > 30000 or pg > 6000:
            continue
        if not title_ok(name, c["title"]):
            continue
        unit = price * 100.0 / pg
        if unit > (cat_cap or 20000):
            continue
        if not ps.coupang_img(ps.thumb(c.get("img") or "")) and not any_platform:
            continue
        rows.append((unit, price, pg, c))
    if not rows:
        return None
    lo, hi = max(20.0, use_g * 1.5), max(3000.0, use_g * 40)
    band = [r for r in rows if lo <= r[2] <= hi]
    if not band:
        band = [r for r in rows if r[2] >= max(20.0, use_g)]
    if not band:
        band = rows
    band.sort(key=lambda r: (0 if "쿠팡" in r[3].get("platform", "") else 1, r[0], r[1]))
    cands = []
    for unit, price, pg, c in band[:want]:
        cands.append({
            "prod": c["title"], "price": price, "pack": c.get("spec") or ("%dg" % pg),
            "pack_g": int(pg), "img": ps.thumb(c.get("img") or ""),
            "unit_price": int(round(unit)), "platform": c.get("platform") or "",
            "pid": c.get("pid") or "", "checked": c.get("checked") or "",
        })
    top = cands[0]
    return {
        "n": name, "pack": top["pack"], "pack_g": top["pack_g"], "price": top["price"],
        "prod": top["prod"], "img": top["img"], "unit_price": top["unit_price"],
        "checked": top["checked"] or "", "platform": top["platform"], "cands": cands,
    }
