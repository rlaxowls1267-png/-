# -*- coding: utf-8 -*-
"""쿠팡 파트너스 오픈API '인기 상품' 링크 캐시 + 순환 갱신 (2026-12-24, v89).

왜 캐시인가
    상품검색 API(`/products/search`)는 호출 한도가 있고(공식 50회/분), 초과하면 일정 기간
    차단될 수 있다. 그래서 요청마다 부르지 않고 키워드별 결과를 `data/coupang_popular.json`
    에 쌓아 두고, 앱(app.py)은 캐시만 읽는다. 캐시에 없는 키워드는 기존 링크로 안전하게
    내려가고(fallback), 순환 갱신이 한도 안에서 채워 나간다.

키
    금고 이름: COUPANG_PARTNERS_ACCESS_KEY / COUPANG_PARTNERS_SECRET_KEY
    (예비 이름 COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 도 받는다.)
    값은 환경변수에서만 읽고 로그·파일·응답에 남기지 않는다.

명령
    python3 coupang_popular.py --status            # 커버리지·대기열·한도 현황
    python3 coupang_popular.py --run [--max N]     # 한도 안에서 대기열 계산 (기본 간격 2.0초)
    python3 coupang_popular.py --run --interval 2.0 --max 140
"""
import argparse
import fcntl
import hashlib
import hmac
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
CACHE = os.path.join(DATA, "coupang_popular.json")
LOCK = os.path.join(DATA, ".coupang_popular.lock")

HOST = "https://api-gateway.coupang.com"
SEARCH_PATH = "/v2/providers/affiliate_open_api/apis/openapi/v1/products/search"
KST = timezone(timedelta(hours=9))

# 한도 보수치 — 공식 문서(상품검색 50회/분)의 60% 이하로만 부른다.
MAX_PER_MIN = 30
DEFAULT_INTERVAL = 2.0


def enabled():
    return bool((os.environ.get("COUPANG_PARTNERS_ACCESS_KEY") and os.environ.get("COUPANG_PARTNERS_SECRET_KEY"))
                or (os.environ.get("COUPANG_ACCESS_KEY") and os.environ.get("COUPANG_SECRET_KEY")))


def _keys():
    a = os.environ.get("COUPANG_PARTNERS_ACCESS_KEY") or os.environ.get("COUPANG_ACCESS_KEY") or ""
    s = os.environ.get("COUPANG_PARTNERS_SECRET_KEY") or os.environ.get("COUPANG_SECRET_KEY") or ""
    return a, s


def _auth(method, path, query):
    access, secret = _keys()
    dt = datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
    msg = dt + method + path + query
    sig = hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return "CEA algorithm=HmacSHA256, access-key=%s, signed-date=%s, signature=%s" % (access, dt, sig)


class RateLimited(Exception):
    pass


def search(keyword, limit=10, timeout=12):
    """상품검색 1회. 실패(429 등)는 예외. 결과는 [{prod, price, url, id, rocket, img, rank}]."""
    q = urllib.parse.urlencode({"keyword": keyword, "limit": int(limit)})
    req = urllib.request.Request(HOST + SEARCH_PATH + "?" + q, method="GET")
    req.add_header("Authorization", _auth("GET", SEARCH_PATH, q))
    req.add_header("Content-Type", "application/json;charset=UTF-8")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            raise RateLimited("HTTP %s" % e.code)
        raise
    if str(body.get("rCode")) not in ("0", "None"):
        msg = str(body.get("rMessage") or "")
        if "limit" in msg.lower() or "한도" in msg or "rate" in msg.lower():
            raise RateLimited(msg[:80])
        raise RuntimeError("rCode=%s %s" % (body.get("rCode"), msg[:80]))
    items = ((body.get("data") or {}).get("productData")) or []
    out = []
    for i, it in enumerate(items):
        try:
            price = int(it.get("productPrice") or 0)
        except Exception:
            price = 0
        out.append({
            "prod": it.get("productName") or "",
            "price": price,
            "url": it.get("productUrl") or "",
            "id": it.get("productId"),
            "rocket": bool(it.get("isRocket")),
            "img": it.get("productImage") or "",
            "rank": int(it.get("rank") or (i + 1)),
            "cat": it.get("categoryName") or "",
        })
    return out


# ── 키워드 정리 ─────────────────────────────────────────────────────
def _norm(s):
    return "".join(str(s or "").split()).replace("(", "").replace(")", "").lower()


# ── v89.5: 물값 0원 원칙 — 순수 물·얼음은 인기 상품을 붙이지 않는다 ─────────────
# (2026-12-24) '물'이 생수 24L 6,900원에 매칭돼 요리 합계에 끼던 버그의 재발 방지.
# app.py WATER_FREE 와 같은 목록을 둔다(공백 제거 후 비교). 육수·김치국물 같은 조리용 혼합물은 넣지 않는다.
WATER_FREE = {"물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "뜨거운물", "따뜻한물",
              "미지근한물", "끓는물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물"}


def is_water_free(name):
    n = "".join(str(name or "").split())
    return bool(n) and n in WATER_FREE

# ── v89.8: 국물·육수·김치국물도 재료 목록·장보기 합계에서 뺀다 (태진님 "당연히 안 파는 거") ──
SOUP_FREE = {"국물", "김치국물", "육수", "코인육수", "육수코인", "육수팩", "다시마육수", "다시마육수팩",
             "멸치육수", "멸치육수팩", "사골육수", "닭육수", "곰탕육수", "냉면육수", "채소육수", "동치미육수",
             "가쓰오육수", "표고불린물"}


def is_soup_free(name):
    n = "".join(str(name or "").split())
    if not n:
        return False
    return n in SOUP_FREE or n.endswith("육수") or n.endswith("국물")

# ── v89.8: 가정용 소분 필터 (태진님 "업소용 대용량 박스 선물세트 이걸 누가사냐" · "무조건 소량") ──
#   금지어가 상품명에 있으면 무조건 탈락 · 일반 재료 ≤25,000원 & ≤2.5kg/L · 고가 신선식품 ≤35,000원 & ≤1.5kg
BAN_WORDS = ("업소용", "식당용", "식자재", "급식", "대용량", "선물세트", "선물용", "명절", "특판",
             "공압식", "포대", "벌크", "도매", "영업용", "상업용", "카페용", "분식집", "고명용", "1600개",
             "box", "박스", "모종", "씨앗", "종자", "묘목", "파종")
PREMIUM_FRESH = ("소고기", "한우", "육우", "소갈비", "갈비", "등갈비", "오겹살", "삼겹살", "목살", "한돈",
                 "킹크랩", "대게", "홍게", "송이", "전복", "연어", "장어", "꽃게", "오리", "닭발", "족발",
                 "아롱사태", "양갈비", "소꼬리", "도가니", "백합", "대하", "왕새우", "은갈치", "갈치",
                 "고등어", "삼치", "조기", "참돔", "농어", "우럭", "광어", "숭어", "낙지", "문어", "주꾸미",
                 "해삼", "가리비", "전어", "꽁치", "명태", "동태", "코다리", "북어", "황태", "굴비", "민어")
TOOL_KW = ("도구", "파운드틀", "틀", "프라이팬", "그릴팬", "팬", "냄비", "식칼", "주방칼", "국자", "거름망",
           "계량 스푼", "계량스푼", "주방 저울", "주방저울", "타이머", "다지기", "스프레이", "트레이",
           "병따개", "확산판", "분리기", "슬라이서", "스탠딩", "덮개", "용기", "거치대", "탈수기", "프레스",
           "가위", "채칼", "계량컵", "식기", "그릇", "접시", "밀대", "튀김망", "뚝배기", "김치통", "석쇠", "솔",
           # v89.13: 주방 필수템 77종 확장 — 주방 도구·수납·위생 키워드
           "그라인더", "진공포장기", "칼갈이", "쓰레기통", "선반", "쌀통", "싱크랙", "전기포트", "찜기",
           "멀티쿠커", "지퍼백", "설거지통", "양념통", "수저통", "물막이", "행주", "클립", "매트", "마카")
APPLIANCE_KW = ("에어프라이어", "전자레인지", "오븐", "밥솥", "믹서기", "믹서", "블렌더", "커피머신", "에스프레소")
_HQTY = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)", re.I)
_HTIMES = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\s*[*x×]\s*(\d+)", re.I)
_HCNT = re.compile(r"(\d+)\s*(개입|개|팩|봉|박스|병|캔|통|묶음|세트|입)")


def product_grams(prod):
    """상품명 → 총량(g/ml). '500g*4팩' → 2000, '1.8L' → 1800. 못 읽으면 None."""
    s = str(prod or "")
    m = _HTIMES.search(s)
    if m:
        return float(m.group(1)) * (1000.0 if m.group(2).lower() in ("kg", "l") else 1.0) * int(m.group(3))
    found = _HQTY.findall(s)
    if not found:
        return None
    w = max(float(a) * (1000.0 if b.lower() in ("kg", "l") else 1.0) for a, b in found)
    cnts = [c for c in _HCNT.findall(s) if int(c[0]) > 1]
    if cnts and not re.search(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)", s[cnts[-1] and 0:]) is None:
        pass
    if cnts:
        w *= int(cnts[-1][0])
    return w


def _is_tool(query, prod):
    q = str(query or "")
    if any(k in q for k in APPLIANCE_KW):
        return True
    return any(k in q for k in TOOL_KW)


def _is_premium_fresh(query, prod):
    hay = "%s %s" % (query or "", prod or "")
    return any(k in hay for k in PREMIUM_FRESH)


def is_household_ok(query, prod, price):
    """가정용 소분 상품인지. 금지어·과가격·대용량이면 False."""
    name = str(prod or "")
    low = name.lower().replace("1박스", "1개")   # '1박스, 1kg' 같은 가정용 표기는 허용
    for w in BAN_WORDS:
        if w.lower() in low:
            return False
    qlow = str(query or "").lower().replace("1박스", "1개")
    if query and any(w.lower() in qlow for w in BAN_WORDS):
        return False
    price = int(price or 0)
    if price <= 0:
        return False
    g = product_grams(name)
    if _is_tool(query, name):
        if any(k in str(query or "") for k in APPLIANCE_KW):
            return price <= 300000
        return price <= 60000          # 냄비·김치통은 용량(L)이 커도 가정용 도구다
    if _is_premium_fresh(query, name):
        return price <= 35000 and (g is None or g <= 1500)
    return price <= 25000 and (g is None or g <= 2500)


def _alt_queries(q):
    """가정용 소분 재검색용 키워드 — '김치 1kg' · '밀떡 500g' · '소포장'."""
    if _is_tool(q, ""):
        return [q + " 가정용", q + " 소형"]
    out = []
    for suf in (" 1kg", " 500g", " 소포장", " 가정용"):
        if not str(q).endswith(suf.strip()):
            out.append(str(q) + suf)
    return out


# ── v89.10: 재료명 ↔ 상품명 정확도 규칙 ────────────────────────────────
# 전수 감사(work/product-match-audit)에서 잡힌 오매칭(허브→USB 멀티허브, 녹말→시약 용액,
# 동태→동태알, 바질→페스토, 와인→비니거 …)이 다시 붙지 않게 금지어·허용 동의어를 둔다.
KW_ALIAS = {
    "모차렐라": ("모짜렐라",),
    "통깨": ("참깨",),
    "노른자": ("난황",),
    "산마늘": ("명이",),
    "녹말": ("전분",),
    "멥쌀": ("백미",),
    "핫치킨소스": ("불닭",),
    "다진돼지고기": ("다짐육",),
    "다진소고기": ("다짐육",),
    "삶은계란": ("반숙란",),
    "달걀물용 달걀": ("계란",),
    "정종": ("준마이",),
    "돼지뼈": ("등뼈",),
    "팟타이면": ("라이스누들",),
    "쿠민가루": ("큐민", "커민"),
    "옥수수콘": ("스위트콘",),
    "옥수수통조림": ("스위트콘",),
    "조미김": ("도시락김", "식탁김", "구이김"),
    "밀가루떡": ("밀떡",),
    "닭고기": ("생닭", "통닭"),
    "밀가루면": ("중화면",),
    "계란": ("대란",),
    "달걀": ("대란",),
    "돼지고기": ("삼겹살", "목살", "앞다리살", "뒷다리살"),
    "식용유": ("콩기름", "카놀라유"),
    "미림": ("맛술",),
}
# 그 재료가 아닌 물건을 부르는 낱말(금지) — 이 낱말이 상품명에 있으면 그 재료의 상품이 아니다
KW_DENY = {
    "허브": ("멀티허브", "usb", "포트"),
    "폰즈": ("리무버", "클렌징", "훼이스"),
    "녹말": ("용액", "starch", "시약"),
    "마카로니": ("뻥튀기",),
    "산마늘": ("깐마늘",),
    "체다치즈": ("소스", "딥"),
    "동태": ("동태알", "곤이", "명란"),
    "노른자": ("오리", "절임", "염장"),
    "바질": ("페스토",),
    "고르곤졸라": ("피자",),
    "소갈비찜": ("밀키트",),
    "메추리알": ("장조림",),
    "자두": ("푸룬", "건자두"),
    "피스타치오": ("스프레드",),
    "멥쌀": ("가루",),
    "마늘": ("다진마늘",),
    "닭고기": ("날개", "윙"),
    "발사믹": ("드레싱",),
    "닭가슴살": ("블랙페퍼",),
    "사태살": ("돼지", "한돈"),
    "핫치킨소스": ("숯불",),
    "돼지감자": ("볶은",),
    "알로에": ("수딩젤",),
    "떡": ("인절미", "카스테라"),
    "김": ("도시락김",),
    "석류": ("주스",),
    "오리고기": ("훈제",),
}


def kw_hit(name, prod):
    """인기 상품이 그 재료·품목의 상품인지(무관 상품 배제 + v89.10 금지어·동의어)."""
    s = unicodedata.normalize("NFKC", str(name or ""))
    for ch in "()[]/,·":
        s = s.replace(ch, " ")
    p = unicodedata.normalize("NFKC", str(prod or ""))
    for ch in "()[]/,·":
        p = p.replace(ch, " ")
    qn = "".join(s.split()).lower()
    pn = "".join(p.split()).lower()
    if not qn or not pn:
        return False
    key = str(name or "").strip()
    for w in KW_DENY.get(key, ()):
        if "".join(str(w).split()).lower() in pn:
            return False          # 그 재료가 아닌 물건(다른 분류·가공품)
    if qn in pn:
        return True
    for a in KW_ALIAS.get(key, ()):
        if "".join(str(a).split()).lower() in pn:
            return True
    toks = [t.lower() for t in s.split() if len(t) >= 2 and not t.isdigit()]
    if toks and all(t in pn for t in toks):
        return True
    if len(toks) == 1 and toks[0] in pn:
        return True
    return any(qn[i:i + 2] in pn for i in range(len(qn) - 1))


def _tokens(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    for ch in "()[]/,·":
        s = s.replace(ch, " ")
    return [t for t in s.split() if t]


def tool_query(name):
    """도구 이름 → 쿠팡 검색어. 괄호 설명은 떼고 규격(cm·L)만 남긴다."""
    n = str(name or "").strip()
    if not n:
        return ""
    if "(" in n:
        base = n.split("(")[0].strip()
        inner = n.split("(", 1)[1].rstrip(")").strip()
        # '식칼(긴 슬라이스 나이프)' → 식칼 / '그릴팬(사각)' → 사각 그릴팬 / '체(고운망)' → 고운망 체
        if base in ("그릴팬", "체"):
            return inner + " " + base
        if inner and any(ch.isdigit() for ch in inner):
            return base + " " + inner
        return base
    return n


def pick_product(query, products):
    """인기 상품 고르기 — v89.8: 가정용 필터를 통과하고 이름이 키워드와 맞는 상품만.
    API 는 판매량·인기순(rank)으로 준다. 통과 상품이 없으면 None(호출부가 소분 키워드로 재검색)."""
    if not products:
        return None
    qn = _norm(query)
    toks = [t for t in _tokens(query) if len(t) >= 2 and not t.isdigit()]
    best = None
    for p in products:
        url = p.get("url") or ""
        if not url.startswith("http"):
            continue
        if not is_household_ok(query, p.get("prod"), p.get("price")):
            continue
        if not kw_hit(query, p.get("prod")):
            continue
        pn = _norm(p.get("prod"))
        hit = bool(qn and qn in pn)
        if not hit and toks:
            hit = all(_norm(t) in pn for t in toks)
        g = product_grams(p.get("prod"))
        small = 0 if (g is not None and g <= 1500) else (1 if g is not None else 2)
        score = (0 if hit else 1, small, p.get("rank") or 99)
        if best is None or score < best[0]:
            best = (score, p)
    if best is None:
        return None
    p = best[1]
    return {"q": query, "prod": p["prod"], "price": p["price"], "url": p["url"], "id": p.get("id"),
            "rocket": p.get("rocket"), "img": p.get("img"), "rank": p.get("rank"),
            "checked": datetime.now(KST).strftime("%Y-%m-%d"), "src": "coupang-partners-api"}


# ── 캐시 ────────────────────────────────────────────────────────────
def load():
    try:
        with open(CACHE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    d.setdefault("version", 1)
    d.setdefault("items", {})
    d.setdefault("failed", {})
    d.setdefault("calls", [])
    d.setdefault("cooldown_until", 0)
    return d


def save(d):
    os.makedirs(DATA, exist_ok=True)
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, CACHE)


# ── 대기열: 노출 1,752종 재료 100% + 조리도구 전체 ────────────────────────
_UNIVERSE = {"at": 0.0, "list": None}


def _read(name):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def kept_keys():
    vis = _read("visibility.json") or {}
    hidden = set(vis.get("hidden") or [])
    idx = _read("menu_index.json") or []
    return [r for r in idx if r.get("k") and r["k"] not in hidden]


def _kit_queries():
    """주방 필수템(KIT) 검색어 — index.html 상수와 같은 목록(22종 → v89.13 99종)."""
    return [
        "야채 다지기", "야채 탈수기", "실리콘 에어프라이어 용기", "오일 스프레이", "주방 가위",
        "계란 타이머", "만능 채칼", "전동 마늘 다지기", "냄비 기름튐 방지 덮개", "실리콘 냉동 큐브 트레이",
        "전자레인지 계란찜기", "국자 거치대 스탠딩", "자석 계량 스푼 세트", "실리콘 냄비 거름망",
        "원터치 병따개", "두부 물기 제거 프레스", "가스레인지 열확산판", "계란 흰자 분리기",
        "냉장고 회전 트레이", "접이식 실리콘 컵 계량", "계란 슬라이서 커터", "디지털 주방 저울",
        # v89.13: 주방 필수템 신규 77종 (총 99종)
        "냉동밥 용기", "양배추 채칼", "전동 소금 후추 그라인더", "실리콘 스팀홀 용기", "무선 진공포장기",
        "싱크대 배수구 거름망", "수세미 거치대", "자동개폐 오일병", "냉장고 자석 선반", "니트릴 장갑",
        "전동 칼갈이", "음식물 쓰레기통", "냄비 뚜껑 거치대", "계란 보관함", "에어프라이어 종이호일",
        "계란말이팬", "밀봉 클립", "스푼 양념통", "실리콘 냄비받침", "슬라이딩 선반",
        "에그쿠커", "유리 양념통 세트", "쌀통", "양념통 선반", "싱크랙",
        "식기건조대", "진공 밀폐용기", "채소 보관용기", "스텐 바트", "미니 블렌더",
        "전기포트", "칼도마 거치대", "프라이팬 정리대", "사각 오일병", "실리콘 찜기",
        "에그팬", "주방 타이머", "싱크대 물막이", "마늘 슬라이서", "감자 필러",
        "요리 핀셋", "생선 가시 제거기", "딸기 꼭지 제거기", "야채 코러", "쌀 세척봉",
        "일회용 위생도마", "냄비 집게", "전동 슬라이서", "멀티쿠커", "접이식 실리콘 채반",
        "에어프라이어", "실리콘 냄비뚜껑", "우유거품기", "미니 실링기", "봉지캡",
        "지퍼백", "실리콘 지퍼백", "밀폐 잡곡통", "그물 보관망", "냉장고 정리함",
        "주방 마카", "전자레인지 뚜껑", "랩커터기", "키친타올 홀더", "설거지통",
        "옥수수 수세미", "극세사 행주", "주방 기름때 제거제", "물빠짐 수저통", "실리콘 식기 건조 매트",
        "주방 서랍 매트", "소금 후추 그라인더", "회전 양념통 세트", "소스통 짜는병", "주방 세제 디스펜서",
        "가루 세제 소분통", "원터치 소금통",
    ]


def _conv_queries():
    """v89.7: 편의점 꿀조합(data/convenience.json) 품목 이름 — 많이 쓰인 순."""
    conv = _read("convenience.json") or {}
    cnt = Counter()
    for d in (conv.get("dishes") or []):
        for it in (d.get("items") or []):
            nm = str(it.get("n") or "").strip()
            if nm:
                cnt[nm] += 1
    return cnt


def universe():
    """[{q, kind, count, names}] — 도구 먼저, 그다음 재료(많이 쓰인 순), 마지막에 편의점 고유 품목."""
    if _UNIVERSE["list"] is not None and time.time() - _UNIVERSE["at"] < 600:
        return _UNIVERSE["list"]
    rows = kept_keys()
    ings = Counter()
    for r in rows:
        for n in (r.get("ing") or []):
            if str(n).strip():
                ings[str(n).strip()] += 1
    tools = Counter()
    tmap = {x.get("k"): (x.get("tools") or []) for x in (_read("tools.json") or []) if isinstance(x, dict)}
    for r in rows:
        for t in tmap.get(r.get("k"), []):
            nm = str(t.get("name") or "").strip()
            if nm:
                tools[nm] += 1
    for x in (_read("tools_top.json") or []):
        nm = str(x.get("name") or "").strip()
        if nm:
            tools[nm] += 0
    dt = _read("dish_tools.json") or {}
    for r in rows:
        for t in (dt.get(r.get("k")) or []):
            nm = str(t.get("n") or t.get("name") or "").strip()
            if nm:
                tools[nm] += 0

    out, seen = [], set()
    # 1) 도구: 도구 목록 → 도구사전 → 주방 필수템
    for nm, c in sorted(tools.items(), key=lambda kv: (-kv[1], kv[0])):
        q = tool_query(nm)
        if q and _norm(q) not in seen:
            seen.add(_norm(q))
            out.append({"q": q, "kind": "tool", "names": [nm], "count": c})
    for q in _kit_queries():
        if _norm(q) not in seen:
            seen.add(_norm(q))
            out.append({"q": q, "kind": "kit", "names": [q], "count": 0})
    # 2) 재료: 많이 쓰인 순
    for nm, c in sorted(ings.items(), key=lambda kv: (-kv[1], kv[0])):
        if is_water_free(nm):              # v89.5: 물·얼음은 가격 갱신·인기 상품 대상이 아니다
            continue
        if _norm(nm) not in seen:
            seen.add(_norm(nm))
            out.append({"q": nm, "kind": "ing", "names": [nm], "count": c})
    # 3) v89.7: 편의점 꿀조합 고유 품목 — 일반 재료와 겹치지 않는 이름만 (이미 캐시에 있으면 pending 에서 빠진다)
    for nm, c in sorted(_conv_queries().items(), key=lambda kv: (-kv[1], kv[0])):
        if is_water_free(nm) or is_soup_free(nm):
            continue
        if _norm(nm) not in seen:
            seen.add(_norm(nm))
            out.append({"q": nm, "kind": "conv", "names": [nm], "count": c})
    _UNIVERSE.update({"list": out, "at": time.time()})
    return out


def pending(data=None):
    d = data or load()
    have = {_norm(k) for k in (d.get("items") or {})}
    failed = d.get("failed") or {}
    out = []
    for u in universe():
        if is_water_free(u.get("q")) or is_soup_free(u.get("q")):
            continue
        if _norm(u["q"]) in have:
            continue
        f = failed.get(u["q"])
        # 실패는 7일 뒤 다시 시도
        if f and (time.time() - float(f.get("ts") or 0)) < 7 * 86400:
            continue
        out.append(u)
    return out


# ── 한도 (파일 잠금 + 슬라이딩 창) ───────────────────────────────────
def _minute_calls(calls, now):
    return len([c for c in calls if now - c < 60])


def _recent_calls(calls, now):
    return [c for c in calls if now - c < 3600]


def run(max_calls=120, interval=DEFAULT_INTERVAL, verbose=True):
    """대기열을 한도 안에서 채운다. 반환: {'ok':n,'skipped':n,'rate_limited':bool}"""
    if not enabled():
        return {"ok": 0, "skipped": 0, "rate_limited": False, "reason": "no key"}
    lockf = open(LOCK, "w")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX)
    except Exception:
        pass
    ok = skipped = 0
    limited = False
    try:
        for _ in range(int(max_calls)):
            d = load()
            now = time.time()
            if d.get("cooldown_until", 0) > now:
                limited = True
                break
            d["calls"] = _recent_calls(d.get("calls") or [], now)
            if _minute_calls(d["calls"], now) >= MAX_PER_MIN:
                time.sleep(max(1.0, 60.5 - (now - min(d["calls"])) if d["calls"] else 1.0))
                now = time.time()
                d["calls"] = _recent_calls(d.get("calls") or [], now)
                if _minute_calls(d["calls"], now) >= MAX_PER_MIN:
                    break
            qs = pending(d)
            if not qs:
                break
            u = qs[0]
            q = u["q"]
            if is_water_free(q):
                continue
            if d["calls"]:
                wait = interval - (now - d["calls"][-1])
                if wait > 0:
                    time.sleep(wait)
            try:
                prods = search(q)
                picked = pick_product(q, prods)
                now2 = time.time()
                d.setdefault("calls", []).append(now2)
                # v89.8: 통과 상품이 없으면 '김치 1kg'·'밀떡 500g' 같은 가정용 소분 키워드로 한 번 더 찾는다
                if not picked:
                    for aq in _alt_queries(q)[:2]:
                        if _minute_calls(d.get("calls") or [], time.time()) >= MAX_PER_MIN:
                            break
                        wait = interval - (time.time() - (d["calls"][-1] if d.get("calls") else 0))
                        if wait > 0:
                            time.sleep(wait)
                        aprods = search(aq)
                        d.setdefault("calls", []).append(time.time())
                        picked = pick_product(q, aprods)
                        if picked:
                            break
                if picked:
                    d["items"][q] = picked
                    d.get("failed", {}).pop(q, None)
                    ok += 1
                    if verbose:
                        print("[OK] %s → %s (%s원)" % (q, str(picked.get("prod"))[:44], picked.get("price")))
                else:
                    d.setdefault("failed", {})[q] = {"reason": "empty", "ts": now2}
                    skipped += 1
                    if verbose:
                        print("[empty] %s" % q)
            except RateLimited as e:
                now2 = time.time()
                # 한도 신호 → 지금 당장 멈추고 1시간 뒤부터 재개
                d["cooldown_until"] = now2 + 3600
                d["rate_limited_at"] = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
                d["rate_limited_msg"] = str(e)[:120]
                save(d)
                limited = True
                print("[RATE LIMIT] %s — 중단하고 1시간 대기" % str(e)[:60])
                break
            except Exception as e:  # 네트워크·기타 오류: 이 항목만 실패로 기록하고 계속
                now2 = time.time()
                d.setdefault("failed", {})[q] = {"reason": repr(e)[:120], "ts": now2}
                d.setdefault("calls", []).append(now2)
                skipped += 1
                if verbose:
                    print("[ERR] %s %r" % (q, e))
            d["at"] = datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00")
            save(d)
    finally:
        try:
            fcntl.flock(lockf, fcntl.LOCK_UN)
        except Exception:
            pass
        lockf.close()
    return {"ok": ok, "skipped": skipped, "rate_limited": limited}


# ── 앱이 읽는 조회 ────────────────────────────────────────────────────
_LOOK = {"at": 0.0, "map": None}


def lookup_map():
    """정규화 이름 → 상품. 60초 캐시."""
    if _LOOK["map"] is not None and time.time() - _LOOK["at"] < 60:
        return _LOOK["map"]
    d = load()
    m = {}
    for q, it in (d.get("items") or {}).items():
        if is_water_free(q) or is_soup_free(q):   # v89.5 물 · v89.8 국물·육수 키는 조회에서도 뺀다
            continue
        if isinstance(it, dict) and it.get("url"):
            m[_norm(q)] = it
    _LOOK.update({"map": m, "at": time.time()})
    return m


def lookup(name):
    """이름(재료명·도구명·검색어) → {'url','prod','price',...} 또는 None."""
    m = lookup_map()
    if not m:
        return None
    n = str(name or "").strip()
    if not n or is_water_free(n) or is_soup_free(n):
        return None
    for k in (n, tool_query(n)):
        got = m.get(_norm(k))
        if got:
            return got
    return None


def refresh_lookup():
    _LOOK["map"] = None


def status():
    d = load()
    un = universe()
    have = {_norm(k) for k in (d.get("items") or {})}
    ing = [u for u in un if u["kind"] == "ing"]
    tool = [u for u in un if u["kind"] in ("tool", "kit")]
    conv = [u for u in un if u["kind"] == "conv"]
    ing_ok = sum(1 for u in ing if _norm(u["q"]) in have)
    tool_ok = sum(1 for u in tool if _norm(u["q"]) in have)
    conv_ok = sum(1 for u in conv if _norm(u["q"]) in have)
    now = time.time()
    calls = _recent_calls(d.get("calls") or [], now)
    return {
        "total_queries": len(un), "ing_total": len(ing), "ing_linked": ing_ok,
        "tool_total": len(tool), "tool_linked": tool_ok,
        "conv_total": len(conv), "conv_linked": conv_ok,
        "total_linked": len(have), "pending": len(pending(d)),
        "failed": len(d.get("failed") or {}),
        "calls_last_hour": len(calls), "cooldown_until": d.get("cooldown_until", 0),
        "at": d.get("at"),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--max", type=int, default=120)
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL)
    a = ap.parse_args()
    if a.status:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
    if a.run:
        r = run(max_calls=a.max, interval=a.interval)
        print(json.dumps(r, ensure_ascii=False))
        print(json.dumps(status(), ensure_ascii=False))
