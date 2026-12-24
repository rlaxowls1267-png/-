# -*- coding: utf-8 -*-
"""모든 재료의 쿠팡 최저가를 식비세이버에서 받아 data/live_prices.json 과 data/prices.json 을 갱신한다.

- 소분 우선: 요리에 1~2번 쓸 양(기준 사용량의 1.5~30배)에 들어오는 가장 작은 팩을 고른다.
- 2차 탐색: 1차 소분 창에서 하나도 안 걸린 재료만 창을 한 단계 넓혀(가정용 규격 900ml·1.8L·1kg까지)
  최저가를 한 번 더 찾는다(2026-12-16 태진님 지시 — 업소용 3kg·18L 박스는 계속 뺀다).
- 결과는 기존 prices.json 과 같은 스키마 + unit_price·leftover_uses 를 저장.
- 실패한 재료는 기존 단가를 유지하고 목록을 남긴다.

사용:
    python3 collect_prices.py                 # menu.json items 의 모든 재료
    python3 collect_prices.py --limit 100 --workers 3
    python3 collect_prices.py --names 대파,마늘
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
import price_source as ps                            # noqa: E402
import recipe_sources as rs                          # noqa: E402
from qty import Q                                    # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
LIVE = os.path.join(HERE, "data", "live_prices.json")
BOOK = os.path.join(HERE, "data", "prices.json")
LPTAG = "AF0945470"
OFFICIAL_LINK = "https://link.coupang.com/a/jz0sMaaSBg"   # 모든 쿠팡 상품 클릭 링크(공식 추적 링크)
# 물·얼음은 파는 상품이 아니어서 사진을 붙이지 않는다
NO_PHOTO = {"물", "얼음", "끓는물", "뜨거운물", "찬물"}
# v89.5: 물값 0원 원칙 — 가격 갱신 목록에서 빠지는 순수 물·얼음 (app.py WATER_FREE 와 같은 목록)
WATER_FREE = {"물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "끓는물", "뜨거운물",
              "따뜻한물", "미지근한물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물"}


def is_water_free(name):
    n = "".join(str(name or "").split())
    return bool(n) and n in WATER_FREE
# 사람이 직접 확인해 '사진을 붙이면 안 되는' 재료 (data/photo_deny.json)
DENY = {}


def load_deny(path=None):
    """data/photo_deny.json — 재료 → 사진을 붙이지 않는 이유. 검토 후 손으로 채운다."""
    p = path or os.path.join(HERE, "data", "photo_deny.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        DENY.clear()
        DENY.update({k: v for k, v in (d.get("deny") or {}).items()})
    except Exception:                                   # noqa: BLE001
        DENY.clear()
    return DENY


def target_grams(name):
    """그 재료를 요리 한 번에 쓰는 대략의 양(g)."""
    q = Q.get(name)
    if not q:
        return 100.0
    unit, side, main, gu = q
    amt = main or side or 1
    if unit in ("g", "ml"):
        return float(amt)
    return float(amt) * (gu or 1)


REF_BOOK = {}
# 재료 분류(ingredients.json cat) → 100g당 단가 상한. 이보다 비싼 상품은 '엉뚱한 대용량·가공품'으로 본다.
CAT_CAP = {
    "양념·소스": 8000, "채소": 3000, "과일·견과": 3500, "육류": 7000, "해산물": 9000, "곡물·면": 3000,
    "유제품·계란": 4500, "장·소스": 4000, "양념·향신": 8000, "기름·오일": 7000,
    "음료·주류": 5000, "기타": 9000,
}
CAT = {}


def ref_unit(name):
    """참고 단가표의 100g당 가격 (있으면)."""
    v = REF_BOOK.get(name) or {}
    if v.get("price") and v.get("pack_g"):
        return v["price"] * 100.0 / v["pack_g"]
    return None
PACK_PRICE_CAP = 30000          # 한 팩 가격 상한 (집밥 1~2인분 장보기 기준)
# 분류별 한 팩 가격 상한 — 양념·소스·기름은 1~2인분 장보기에 큰 통이 필요 없다
CAT_PRICE_CAP = {"양념·소스": 12000, "양념·향신": 12000, "장·소스": 15000, "기름·오일": 20000,
                 "해산물": 20000}
# 사진도 가격도 붙이지 않는 두루뭉술한 재료 이름
GENERIC = {"채소", "야채", "해물", "재료", "양념", "약간", "기", "스테비올배당체", "스테비아"}
PACK_GRAMS_CAP = 10000          # 한 팩 용량 상한
# 분류별 한 팩 용량 상한 — 1~2인분 장보기에 5kg 박스는 필요 없다
CAT_GRAMS_CAP = {"양념·소스": 1000, "채소": 3000, "과일·견과": 3000, "육류": 3000, "해산물": 2000, "곡물·면": 5000,
                 "양념·향신": 1000, "장·소스": 2000, "기름·오일": 2000, "유제품·계란": 3000}
PER_USE_COST_CAP = 12000        # 한 번 쓸 때 드는 금액 상한


def load_cat():
    try:
        rows = json.load(open(os.path.join(HERE, "data", "ingredients.json"), encoding="utf-8"))
        CAT.clear()
        CAT.update({g["n"]: g.get("cat") or "기타" for g in rows if g.get("n")})
    except Exception:                                   # noqa: BLE001
        pass


def _multipack(spec):
    """'20g×100', '1kg×3', '500g, 4개' 같은 묶음 상품인가."""
    s = str(spec or "")
    for n in re.findall(r"[×xX*]\s*(\d+)", s):
        if int(n) >= 3:
            return True
    for n in re.findall(r"(\d+)\s*개", s):
        if int(n) >= 12:
            return True
    return False


def sane(name, price, pg, spec, title=None):
    """집밥 1~2인분 장보기에 말이 되는 상품인가.

    · 한 팩 3만원·5kg·12개 이상 묶음은 뺀다 (대용량·박스)
    · 상품명이 그 재료 그 자체인지(photo_ok)까지 본다 — 엉뚱한 가공식품 차단
    """
    if not price or not pg:
        return False
    if price > PACK_PRICE_CAP or pg > 5000:
        return False
    if _multipack(spec):
        return False
    if pg > CAT_GRAMS_CAP.get(CAT.get(name) or "", 5000):
        return False
    if title is not None and not photo_ok(name, title):
        return False
    return True


def cand_row(name, c, pg=None):
    """상품 카드 → 후보 한 건(사진·상품명·가격·링크가 같은 상품을 가리킨다)."""
    pg = pg or ps.pack_grams(c["spec"], name) or 0
    return {
        "prod": c["title"],
        "price": c["price"],
        "pack": c["spec"],
        "pack_g": int(round(pg)),
        "img": ps.thumb(c.get("img") or ""),
        "url": OFFICIAL_LINK,
        "pid": c.get("pid") or "",
        "unit_price": int(round(c["price"] * 100.0 / pg)) if pg else None,
        "checked": c.get("checked") or "",
    }


def _tail_is_spec(tail):
    """이름 뒤에 남는 것이 수량·규격뿐인가. ' 300g, 1개' ✓ · ' 우유 41g' ✗ · ' 않은 1kg' ✗"""
    s = re.sub(r"[\(\（\[][^)\)\]\）]*[)\)\]\）]", " ", str(tail))      # (냉동) 같은 괄호 설명
    s = re.sub(r"\d+(?:\.\d+)?\s*(?:kg|g|ml|mL|l|L|개입|개|입|구|팩|봉지|봉|매|장|미|마리|단|컵|모|포|캔|병|통|%|\+)",
               " ", s)
    s = re.sub(r"[\s,\)\]\}\.\-·/~]", "", s)
    return s == ""


def photo_ok(name, title):
    """상품명이 그 재료 '그 자체'인지 — 사진과 가격을 붙여도 되는 확신이 있는지 본다.

    재료 이름이 상품명의 머리(수량·규격 앞 마지막 낱말)에 와야 한다.
      '백설 갈색설탕 1kg' ✓ · '곰곰 만능두부 300g, 1개' ✓ · '썰은김치 1.1kg' ✓
      '들어가지 않은 다진마늘 1kg' ✗ · '소금집 잠봉 슬라이스' ✗ · '홈런볼 소금 우유' ✗
    """
    n = str(name or "").lower().strip()
    t = str(title or "").lower()
    if not n or n not in t:
        return False
    for m in re.finditer(re.escape(n), t):
        j = m.end()
        if j < len(t) and re.match(r"[가-힣a-z0-9]", t[j]):
            continue                      # 이름 뒤에 다른 말이 붙음(소금집·양파링)
        if _tail_is_spec(t[j:]):
            return True
        # 이름 바로 뒤에 수량·규격이 오면 그 상품으로 본다 ('가쓰오부시 500g 훈연…')
        if re.match(r"[^0-9]{0,4}\d+(?:\.\d+)?\s*(?:kg|g|ml|mL|l|L|개|입|구|팩|봉|매|장|미|마리|단|컵|모)",
                    t[j:]):
            return True
    return False


def pick_cands(name, cards, target, want=3, max_head=8, relax=False, tier=0):
    """쿠팡 카드 → 1~3순위 후보(사진 포함).

    2026-12-16 부터 고르는 규칙은 small_pack.py 하나만 본다(1~2인분 소분 창 → 결제금액 작은 순).
    '사진이 열리고 그 재료가 맞는 상품'만 남기고, 사진이 깨진 후보는 다음 후보로 넘긴다.
    tier=1 은 2차 탐색(가정용 기본 규격까지 한 단계 넓힌 창)이다.
    """
    import small_pack as spk
    if name in DENY:
        return None
    got = spk.pick(name, CAT.get(name), cards, target, ref_unit(name),
                   CAT_CAP.get(CAT.get(name) or ""), ps.PROCESSED, want=want, tier=tier)
    if got:
        got["n"] = name
        got["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return got


def _pick_cands_old(name, cards, target, want=3, max_head=8, relax=False):
    if name in GENERIC:
        return None
    if name in NO_PHOTO or name in DENY:
        base = _pick_price_only(name, cards, target, relax=relax)
        if base:
            base["img"] = ""
        return base
    bad = [w for w in ps.PROCESSED if w not in name]
    rows = []
    for c in cards:
        if "쿠팡" not in c["platform"]:
            continue
        if not c.get("available", True):      # 품절·판매중지 표시가 있는 카드
            continue
        t = c["title"]
        if name not in t:
            continue
        if t.find(name) > 30:
            continue
        if any(w in t for w in bad):
            continue
        if any(w in t for w in ("없이", "무첨가", "첨가", "풍미", "들어간", "사용한", "함유", "대신", "겸용")):
            continue
        pg = ps.pack_grams(c["spec"], name)
        if not pg:
            continue
        rows.append((pg, c["price"] * 100.0 / pg, c))
    ordered = _order_rows(name, rows, target, relax=relax)
    if not ordered:
        return None
    cands, seen = [], set()
    for pg, per100, c in ordered:
        if len(cands) >= want:
            break
        if not photo_ok(name, c["title"]):
            continue
        key = (c.get("pid") or "") + "|" + c["title"]
        if key in seen:
            continue
        seen.add(key)
        row = cand_row(name, c, pg)
        if not ps.img_ok(row["img"]):
            continue
        cands.append(row)
    if not cands:
        base = _pick_price_only(name, cards, target, relax=relax)
        if base:
            base["img"] = ""
        return base
    top = cands[0]
    return {
        "n": name,
        "pack": top["pack"],
        "pack_g": top["pack_g"],
        "price": top["price"],
        "prod": top["prod"],
        "url": top["url"],
        "img": top["img"],
        "unit_price": top["unit_price"],
        "leftover_uses": round(top["pack_g"] / max(1.0, target), 1),
        "checked": top["checked"] or time.strftime("%m. %d."),
        "src": "sikbisaver",
        "via": "식비세이버 " + (top["pid"] or ""),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "cands": cands,
    }


def _order_rows(name, rows, target, allow_img=False, relax=False):
    """소분 우선 → 결제금액 작은 순 (기존 pick_small 과 같은 규칙)."""
    if relax:
        # 한 단계 풀어 주되 '그 재료가 맞는 상품'만 — 2만원·3kg·제목 확인
        rows = [r for r in rows if r[2]["price"] <= 20000 and r[0] <= 3000
                and photo_ok(name, r[2]["title"])
                and not any(w in r[2]["title"] for w in (w for w in ps.PROCESSED if w not in name))]
    else:
        rows = [r for r in rows if sane(name, r[2]["price"], r[0], r[2].get("spec"), r[2].get("title"))]
    if not rows:
        return []
    lo, hi = target * 1.2, target * 80

    def ok_price(r):
        return r[2]["price"] <= 30000

    small = [r for r in rows if lo <= r[0] <= hi and ok_price(r)]
    if small:
        small.sort(key=lambda r: (r[2]["price"], r[0], r[1]))
        ordered = small
    else:
        wide = [r for r in rows if lo <= r[0] <= hi]
        if wide:
            wide.sort(key=lambda r: (r[2]["price"], r[0]))
            ordered = wide
        else:
            ordered = sorted(rows, key=lambda r: (r[2]["price"], r[0], r[1]))
    ru = ref_unit(name)
    ref = REF_BOOK.get(name) or {}
    # 참고 단가표 값이 '소분·정상 상품'일 때만 단가를 견준다(대용량 박스가 기준이 되면 소분이 늘 비싸 보인다)
    if ru and sane(name, ref.get("price"), ref.get("pack_g"), ref.get("pack"), ref.get("prod")):
        if not (ru * 0.35 <= ordered[0][1] <= ru * 3.0):
            return []
    pg0, c0 = ordered[0][0], ordered[0][2]
    if c0["price"] > 30000 and pg0 / max(1.0, target) > 40:
        return []
    return ordered


def _pick_price_only(name, cards, target, relax=False):
    """사진 없이 가격만 고르는 경로 — 단, '그 재료가 맞는 상품'이어야 한다."""
    bad = [w for w in ps.PROCESSED if w not in name]
    rows = []
    for c in cards:
        if "쿠팡" not in c["platform"]:
            continue
        if not c.get("available", True):
            continue
        t = c["title"]
        if name not in t or t.find(name) > 30:
            continue
        if any(w in t for w in bad):
            continue
        if any(w in t for w in ("없이", "무첨가", "첨가", "풍미", "들어간", "사용한", "함유", "대신", "겸용")):
            continue
        pg = ps.pack_grams(c["spec"], name)
        if not pg:
            continue
        rows.append((pg, c["price"] * 100.0 / pg, c))
    ordered = _order_rows(name, rows, target, relax=relax)
    if not ordered:
        return None
    ordered = [r for r in ordered if photo_ok(name, r[2]["title"])]
    if not ordered:
        return None
    pg, per100, c = ordered[0]
    return {
        "n": name, "pack": c["spec"], "pack_g": int(round(pg)), "price": c["price"],
        "prod": c["title"],
        "url": OFFICIAL_LINK,
        "unit_price": int(round(per100)),
        "leftover_uses": round(pg / max(1.0, target), 1),
        "checked": c.get("checked") or time.strftime("%m. %d."),
        "src": "sikbisaver", "via": "식비세이버 " + c.get("pid", ""),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "img": "",
    }


def _skip_wide(name):
    """2차 탐색을 해도 상품이 붙지 않는 이름 (물·얼음·두루뭉술한 말·사진 금지 재료)."""
    import small_pack as spk
    return name in DENY or name in spk.NO_PRICE or name in spk.GENERIC_NAMES or name in GENERIC


def wide_queries(name, limit=3):
    """2차 탐색 검색어 — 가정용 규격(900ml·1.8L·1kg)까지 넣은 사다리(1차 '이름'은 뺀다)."""
    import small_pack as spk
    try:
        qs = spk.queries(name, CAT.get(name), tier=1)
    except Exception:                                   # noqa: BLE001
        qs = []
    return [q for q in qs if q and q != name][:limit]


def pick_wide(name, pick_name, cards, target, want=3):
    """2차 탐색 — 1차 소분 창에서 못 찾은 재료를 한 단계 넓힌 창으로 다시 고른다.

    규칙은 1차와 같다: 쿠팡 카드만 · 그 재료가 맞는 상품명 · 쿠팡 CDN 사진 · 결제금액 가장 싼 것.
    넓힌 창에서도 업소용 대용량(HOME_PRICE_CAP·HOME_PACK_CAP_G)은 뺀다.
    """
    got = pick_cands(pick_name, cards, target, want=want, tier=1)
    if got:
        got["n"] = name
        got["tier"] = 2
    return got


def pick_small(name, cards, target):
    """기존 호출부 호환: 1순위 후보 하나만."""
    got = pick_cands(name, cards, target, want=1)
    if got:
        got.pop("cands", None)
    return got


def names_from_menu():
    m = json.load(open(MENU, encoding="utf-8"))
    names = sorted({i["n"] for d in m for i in (d.get("items") or []) if not is_water_free(i.get("n"))})
    return names


def load_verified(path=None):
    """data/verified_prices.json — 사람이 직접 확인한 실제 판매가(재료 → 상품·규격·가격).

    자동 수집이 '실제로 파는 단위'가 아닌 값을 잡으면(예: 순두부 350g 납개) 이 값을 쓴다.
    """
    p = path or os.path.join(HERE, "data", "verified_prices.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        return {k: v for k, v in (d.get("items") or {}).items() if v.get("price") and v.get("pack_g")}
    except Exception:                                   # noqa: BLE001
        return {}


def apply_verified(out=LIVE):
    """확인한 실제 판매가를 수집 결과에 덮어쓴다(사진·링크·단가까지 같은 상품으로 맞춤).

    순서: 수집 → 이 함수 → sanitize_live → merge_book.
    사진은 쿠팡 CDN 사진일 때만 붙이고, 없으면 기존 사진을 지키도록 비운다.
    """
    ver = load_verified()
    if not ver:
        return 0
    data = ps.load(out)
    items = data.setdefault("items", {})
    n_done = 0
    for n, v in ver.items():
        rec = dict(v)
        rec["n"] = n
        pg = int(rec["pack_g"])
        rec["pack_g"] = pg
        rec["price"] = int(rec["price"])
        rec["unit_price"] = int(round(rec["price"] * 100.0 / pg))
        rec["leftover_uses"] = round(pg / max(1.0, target_grams(n)), 1)
        rec.setdefault("checked", time.strftime("%Y-%m-%d"))
        rec.setdefault("src", "확인")
        img = ps.thumb(rec.get("img") or "")
        if img and ps.coupang_img(img):
            rec["img"] = img
        else:
            old = (items.get(n) or {}).get("img") or ""
            rec["img"] = old if ps.coupang_img(ps.thumb(old)) else ""
        rec["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        rec.pop("cands", None)
        items[n] = rec
        n_done += 1
    ps.save(data, out)
    print("확인한 실제 판매가 반영 %d개: %s" % (n_done, ", ".join(list(ver)[:8])), flush=True)
    return n_done


def collect(names, workers=3, delay=1.0, out=LIVE, second_only=False):
    load_deny()
    load_cat()
    try:
        REF_BOOK.update(json.load(open(BOOK, encoding="utf-8")))
    except Exception:
        pass
    try:
        data = json.load(open(out, encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        data = {"at": None, "items": {}}
    items = data.setdefault("items", {})
    ok, fail = 0, []

    def work(n):
        try:
            exist = items.get(n) or {}
            import small_pack as _spk
            if n in _spk.GENERIC_NAMES or n in _spk.NO_PRICE or n in GENERIC or n in DENY:
                return n, None, "SKIP_GENERIC"        # '나물'·'기름'에 숙주나물·참기름을 붙이지 않는다
            # 2차는 '값이 비어 있는 재료'만 (2026-12-16 태진님 지시) — 이미 값이 있던 재료를
            # 넓힌 창의 큰 팩으로 덮어쓰지 않는다(고구마 500g→3kg·참깨 1kg→1kg 등).
            if second_only and exist.get("price") and exist.get("pack_g"):
                return n, None, "SKIP_HAVE_VALUE"
            got = None
            last = None                              # (검색에 쓴 이름, 카드) — 2차 탐색에 다시 쓴다
            tgt = target_grams(n)
            if not second_only:
                for q in [n] + ([ps.ALIAS_QUERY[n]] if n in getattr(ps, "ALIAS_QUERY", {}) else []):
                    page = ps.fetch(q)
                    cards = [dict(c, title=c["title"]) for c in ps.parse_cards(page)]
                    last = (q, cards)
                    got = pick_cands(q, cards, tgt, want=3)
                    if got:
                        break
                    time.sleep(delay)
            # 2차 탐색 — 1차 소분 창에서 못 찾은 재료만, 창을 한 단계 넓혀 최저가로 한 번 더
            if not got and not _skip_wide(n):
                if last is not None:
                    got = pick_wide(n, last[0], last[1], tgt)
                # 1차 페이지가 없으면(2차만 다시 돌릴 때) 이름으로 한 번은 받아 본다
                for q in ([] if last is not None else [n]) + wide_queries(n):
                    if got:
                        break
                    page = ps.fetch(q)
                    got = pick_wide(n, n, ps.parse_cards(page), tgt)
                    time.sleep(delay)
            if got:
                if got.get("tier") == 2 and exist.get("price") and exist.get("pack_g"):
                    return n, None, "SKIP_HAVE_VALUE"      # 안전장치: 2차 결과로 기존 값 덮지 않음
                got["n"] = n
                # 후보의 상품명·링크는 원래 재료 이름 기준으로 다시 만든다(별칭 검색 대비)
                for cd in got.get("cands") or []:
                    cd["url"] = OFFICIAL_LINK
                # 마지막 관문: 재료 이름 기준 단가 규칙(price_rules)에 걸리면 담지 않는다.
                # (별칭 검색이 다른 재료 상품을 잡아 오는 경우 — '마늘가루'의 '마늘분말'처럼
                #  같은 재료는 price_rules.SYNONYM 이 통과시킨다)
                try:
                    import price_rules as _pr
                    if _pr.problems(n, got, _spk.vcat(n)):
                        return n, None, "단가 규칙에 걸리는 상품(다른 재료)"
                except Exception:                  # noqa: BLE001
                    pass
            time.sleep(delay)
            return n, got, None
        except Exception as e:                       # noqa: BLE001
            time.sleep(delay)
            return n, None, repr(e)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(work, n): n for n in names}
        for i, fu in enumerate(as_completed(futs), 1):
            n, got, err = fu.result()
            if got:
                items[n] = got
                ok += 1
                stage = " [2차·넓힌 창]" if got.get("tier") == 2 else ""
                print(f"[{i}/{len(names)}] {n}: {got['price']}원 {got['pack']} "
                      f"({got['unit_price']}원/100g, 약 {got['leftover_uses']}회분){stage}", flush=True)
            elif err == "SKIP_HAVE_VALUE":
                print(f"[{i}/{len(names)}] {n}: 이미 값 있음 — 2차 대상 아님", flush=True)
            else:
                fail.append((n, err or ("쿠팡 카드 없음/용량 파싱 실패" if not second_only
                                        else "2차 넓힌 창에도 맞는 상품 없음")))
                print(f"[{i}/{len(names)}] {n}: 실패", flush=True)
            if i % 25 == 0:
                data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                ps.save(data, out)
    data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    data["src"] = "sikbisaver"
    ps.save(data, out)
    return ok, fail


def clean_cands(cands):
    """후보 목록에서 쿠팡 CDN 사진·파트너스 링크·상품명이 모두 있는 것만 남긴다.

    화면은 후보 사진을 그대로 보여 주므로 다른 쇼핑몰 사진(CJ더마켓·컬리·현대몰)이나
    사진이 빈 후보가 남으면 재료 사진 자리가 깨진다(2026-12-16 첫 자동 갱신).
    """
    out = []
    for c in cands or []:
        img = ps.thumb(c.get("img") or "")
        url = str(c.get("url") or "")
        if not ps.coupang_img(img) or url != OFFICIAL_LINK or not c.get("prod"):
            continue
        out.append(dict(c, img=img))
    return out


def sanitize_live(path=LIVE):
    """live_prices.json 을 검사 규칙(쿠팡 사진·대표=1순위)에 맞게 정리한다.

    · 대표 사진이 다른 쇼핑몰 CDN 이면 같은 상품(가격·상품명)의 쿠팡 사진 후보로 바꾸고,
      그런 후보가 없으면 사진만 비운다(단가·상품명은 그대로 둔다).
    · 후보 목록에서는 쿠팡 사진이 없는 후보를 빼고, 대표 상품 후보를 1순위로 올린다.
    · 이 값을 단가표에 덮을지는 merge_book 이 사진을 보고 다시 정한다.
    """
    data = ps.load(path)
    items = data.setdefault("items", {})
    cleared, trimmed = [], 0
    for n, v in items.items():
        img = ps.thumb(v.get("img") or "")
        raw = v.get("cands") or []
        cands = clean_cands(raw)
        if len(cands) != len(raw):
            trimmed += 1
        rep = None
        for c in cands:
            if (c.get("price") == v.get("price")
                    and str(c.get("prod") or "") == str(v.get("prod") or "")):
                rep = c
                break
        if rep is not None:
            img = rep["img"]                 # 사진과 가격이 같은 상품을 가리키게
        elif not ps.coupang_img(img):
            if img:
                cleared.append(n)
            img = ""                        # 다른 쇼핑몰 사진은 붙이지 않는다
        if cands:
            if rep is not None:
                cands = [rep] + [c for c in cands if c is not rep]
            first = [c for c in cands if c.get("img") == img]
            cands = first + [c for c in cands if c.get("img") != img] if first else []
            if cands:
                v["cands"] = cands
            else:
                v.pop("cands", None)
        elif v.get("cands"):
            v.pop("cands", None)              # 쿠팡 사진이 남는 후보가 없다
        v["img"] = img
    ps.save(data, path)
    if cleared:
        print("다른 쇼핑몰 사진이라 비운 재료 %d개: %s" % (len(cleared), ", ".join(cleared[:8])), flush=True)
    return len(cleared), trimmed


def merge_book(out=LIVE, book_path=BOOK):
    """수집값을 prices.json(참고 단가표)에 합쳐 오프라인에서도 최신값을 쓰게 한다.

    쿠팡 사진이 아닌 값(다른 쇼핑몰 CDN)은 단가표를 덮지 않는다 — 기존에 붙어 있던
    쿠팡 사진·링크를 지키기 위해서다.
    """
    live = json.load(open(out, encoding="utf-8")).get("items", {})
    book = json.load(open(book_path, encoding="utf-8"))
    if not os.path.exists(book_path + ".orig"):
        json.dump(book, open(book_path + ".orig", "w", encoding="utf-8"), ensure_ascii=False)
    changed = 0
    kept = []
    for n, v in live.items():
        cur = book.get(n) or {}
        if v.get("price") and v.get("pack_g"):
            img = ps.thumb(v.get("img") or "")
            cur_img = ps.thumb(cur.get("img") or "")
            if not ps.coupang_img(img):
                if ps.coupang_img(cur_img):
                    kept.append(n)
                    continue                   # 사진이 없거나 다른 쇼핑몰 사진 → 기존 쿠팡 사진·단가 그대로
                img = ""
            book[n] = {
                "n": n, "pack": v["pack"], "pack_g": v["pack_g"], "price": v["price"],                "prod": v["prod"], "url": v["url"], "src": "sikbisaver",
                "checked": v.get("checked"), "unit_price": v.get("unit_price"),
                "leftover_uses": v.get("leftover_uses"),
                "via": v.get("via"), "img": img,
            }
            if (cur.get("price") != v["price"]) or (cur.get("pack") != v["pack"]):
                changed += 1
    json.dump(book, open(book_path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    if kept:
        print("사진이 없거나 쿠팡 사진이 아니라 덮지 않은 재료 %d개: %s" % (len(kept), ", ".join(kept[:8])), flush=True)
    return changed, len(book)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--no-merge", action="store_true")
    ap.add_argument("--only-missing", action="store_true", help="사진이 아직 없는 재료만")
    ap.add_argument("--second", action="store_true", help="2차 탐색(넓힌 창)만 — price_fail.json 의 실패 재료")
    a = ap.parse_args()
    if a.names:
        names = [x.strip() for x in a.names.split(",") if x.strip()]
    else:
        names = names_from_menu()
    if a.only_missing:
        try:
            have = json.load(open(LIVE, encoding="utf-8")).get("items", {})
        except Exception:                               # noqa: BLE001
            have = {}
        names = [n for n in names if not (have.get(n) or {}).get("img")]
    if a.second:
        try:
            names = [x["n"] for x in json.load(open(os.path.join(HERE, "data", "price_fail.json"),
                                                    encoding="utf-8")) if x.get("n")]
            have = json.load(open(LIVE, encoding="utf-8")).get("items", {})
            names = [n for n in names if not (have.get(n) or {}).get("price")]
        except Exception:                               # noqa: BLE001
            print("price_fail.json 이 없습니다")
            return
    if a.limit:
        names = names[:a.limit]
    print(f"대상 {len(names)}개" + (" (2차 탐색만)" if a.second else ""), flush=True)
    ok, fail = collect(names, workers=a.workers, delay=a.delay, second_only=a.second)
    print(f"\n성공 {ok} · 실패 {len(fail)}")
    for n, why in fail[:40]:
        print("  실패:", n, "-", why)
    if not a.no_merge:
        changed, total = merge_book()
        print(f"prices.json 갱신 {changed}건 · 총 {total}개 재료")


if __name__ == "__main__":
    main()
