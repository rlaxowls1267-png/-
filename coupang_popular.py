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
             "box", "박스", "모종", "씨앗", "종자", "묘목", "파종",
             # v89.14 (2026-12-24 전수감사): 납품 도소매 카톤까지 차단 (세트·묶음·1+1은 식품 전용 FOOD_BULK)
             "납품", "도매처", "카톤", "carton", "사료", "장난감")
FOOD_BULK = ("세트", "묶음", "1+1", "2+1")
PREMIUM_FRESH = ("소고기", "한우", "육우", "소갈비", "갈비", "등갈비", "오겹살", "삼겹살", "목살", "한돈",
                 "킹크랩", "대게", "홍게", "송이", "전복", "연어", "장어", "꽃게", "오리", "닭발", "족발",
                 "아롱사태", "양갈비", "소꼬리", "도가니", "백합", "대하", "왕새우", "은갈치", "갈치",
                 "고등어", "삼치", "조기", "참돔", "농어", "우럭", "광어", "숭어", "낙지", "문어", "주꾸미",
                 "해삼", "가리비", "전어", "꽁치", "명태", "동태", "코다리", "북어", "황태", "굴비", "민어")
TOOL_KW = ("도구", "파운드틀", "틀", "프라이팬", "그릴팬", "팬", "냄비", "식칼", "주방칼", "국자", "거름망",
           "계량 스푼", "계량스푼", "주방 저울", "주방저울", "타이머", "다지기", "스프레이", "트레이",
           "병따개", "확산판", "분리기", "슬라이서", "스탠딩", "덮개", "용기", "거치대", "탈수기", "프레스",
           "가위", "채칼", "계량컵", "식기", "그릇", "접시", "밀대", "튀김망", "뚝배기", "김치통", "석쇠", "솔",
           "거품기", "시루", "계란물", "채반", "바스켓",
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


# ── v89.14 (2026-12-24 전수감사): 카테고리별 가정용 상한·가격 상한 ────────────
# (key, label, cap g/ml, cap text, price cap, keywords) — audit_products.py 와 같은 표
CATS = [
    ("spice", "향신료·허브·건재", 200, "향신료 100~200g", 10000,
     ["후추", "후춧가루", "소금후추", "허브솔트", "허브", "계피", "시나몬", "쿠민", "큐민", "커민", "바질",
      "오레가노", "파슬리", "로즈마리", "월계수잎", "정향", "사프란", "강황", "카레가루", "커리가루",
      "커리파우더", "칠리", "파프리카가루", "산초", "스타아니스", "팔각", "와사비", "마늘가루", "생강가루",
      "양파가루", "바닐라", "말차", "녹차가루", "청양고추가루", "고춧가루", "고추가루", "건고추", "베트남고추",
      "페페론치노", "사천고추", "산마늘", "엄나무", "당귀", "오가피", "쑥", "파뿌리", "감초", "천궁", "황기",
      "육계", "넛맥", "메이스", "스리라차", "타르타르", "겨자", "쿠민가루"]),
    ("sugar_salt", "소금·설탕·조미료", 1000, "500g~1kg 단품", 10000,
     ["소금", "꽃소금", "천일염", "맛소금", "구운소금", "핑크솔트", "함초소금", "죽염", "설탕", "백설탕",
      "흑설탕", "황설탕", "갈색설탕", "미원", "다시다", "혼다시", "조미료", "제빵개량제", "베이킹파우더",
      "베이킹소다", "알룰로스", "에리스리톨", "자일리톨", "스테비아", "아가베", "슈가파우더"]),
    ("sauce", "장류·소스·액체양념", 500, "200~500g/ml 단품", 12000,
     ["간장", "고추장", "초고추장", "된장", "쌈장", "청국장", "두반장", "춘장", "굴소스", "피시소스", "액젓",
      "새우젓", "참치액", "쯔유", "미림", "맛술", "청주", "정종", "소주", "매실청", "매실원액", "매실엑기스",
      "매실", "물엿", "올리고당", "아가베시럽", "꿀", "조청", "케첩", "마요네즈", "머스터드", "발사믹",
      "핫소스", "칠리소스", "스위트칠리소스", "피자소스", "토마토소스", "데미글라스", "불닭소스", "핫치킨소스",
      "돈카츠소스", "타코야키소스", "마라소스", "소스", "드레싱", "페스토", "바비큐소스", "스테이크소스",
      "카레페이스트", "커리페이스트", "마사만", "그린커리", "레드커리", "고형카레", "카레", "노두유", "어간장",
      "조림간장", "집간장", "만능간장", "양념간장", "연두", "맛간장", "저염", "식초", "화이트와인식초",
      "현미식초", "사과식초", "흑초", "발사믹식초", "레몬즙", "라임즙", "청", "식혜"]),
    ("oil", "기름·오일", 500, "200~500ml 단품", 15000,
     ["기름", "오일", "들기름", "참기름", "식용유", "카놀라유", "올리브오일", "코코넛오일", "땅콩기름",
      "마늘기름", "산초기름", "트러플오일", "아보카도오일", "해바라기유", "현미유", "포도씨유", "들깨가루"]),
    ("small_veg", "소량 채소·향채", 300, "100~300g", 8000,
     ["생강", "마늘", "다진마늘", "간마늘", "통마늘", "깐마늘", "파", "대파", "쪽파", "실파", "다진쪽파", "잔파",
      "부추", "청양고추", "고추", "풋고추", "홍고추", "꽈리고추", "깻잎", "깻잎순", "쑥갓", "미나리", "셀러리",
      "고수", "민트", "산마늘", "산초", "새싹", "어린잎", "아욱", "근대", "시금치"]),
    ("mushroom", "버섯", 300, "100~300g", 8000,
     ["버섯", "새송이", "느타리", "양송이", "팽이", "만가닥", "표고", "목이", "느타리버섯"]),
    ("veg", "기본 채소", 500, "300~500g", 10000,
     ["양파", "당근", "감자", "무", "배추", "알배기배추", "알배추", "양배추", "적양배추", "애호박", "호박",
      "주키니호박", "가지", "오이", "토마토", "방울토마토", "브로콜리", "콜리플라워", "콜라비", "시래기", "열무", "총각무",
      "알타리", "상추", "로메인", "치커리", "양상추", "샐러드", "케일", "연근", "우엉", "고구마", "무청",
      "숙주", "콩나물", "청경채", "우거지", "도라지", "더덕", "순무", "비트", "옥수수", "완두콩", "강낭콩",
      "고구마줄기", "머위", "취나물", "세발나물", "곤드레", "아스파라거스", "오크라", "공심채",
      "파프리카", "피망", "청피망", "고추잎"]),
    ("fruit_nut", "과일·견과", 1000, "300g~1kg", 15000,
     ["사과", "배", "딸기", "바나나", "레몬", "라임", "오렌지", "귤", "포도", "복숭아", "자두", "체리", "키위",
      "망고", "파인애플", "수박", "멜론", "석류", "아보카도", "블루베리", "라즈베리", "크랜베리", "건포도",
      "대추", "밤", "잣", "호두", "아몬드", "땅콩", "캐슈넛", "견과류", "해바라기씨", "피칸", "피스타치오",
      "코코넛", "유자", "모과", "감", "곶감", "오미자", "건과일", "다진 견과", "아몬드슬라이스"]),
    ("meat_egg", "육류·달걀", 1000, "500g~1kg", 22000,
     ["고기", "목살", "삼겹살", "오겹살", "앞다리살", "뒷다리살", "등갈비", "갈비", "닭", "닭고기", "닭다리",
      "닭다리살", "닭가슴살", "닭봉", "닭날개", "닭발", "통닭", "생닭", "오리", "오리고기", "양고기", "소고기",
      "한우", "돼지", "베이컨", "햄", "소시지", "비엔나", "프랑크", "스팸", "불고기", "차돌박이", "사태",
      "양지", "우둔", "홍두깨", "등심", "안심", "채끝", "부채살", "아롱사태", "족발", "순대", "곱창", "막창",
      "대창", "선지", "소꼬리", "도가니", "닭정육", "계란", "달걀", "메추리알", "반숙란", "삶은계란", "삶은달걀",
      "날계란", "달걀물용 달걀", "흰자", "노른자", "달걀노른자", "난황", "소갈비", "돼지갈비", "돼지뼈",
      "돼지 등뼈", "소내장", "염소고기", "닭기름", "돼지고기", "다진돼지고기",
      "다진소고기", "소갈비찜", "제육", "수육", "닭백숙", "호그롤"]),
    ("seafood", "해산물·건어물", 1000, "500g~1kg(건어물 300g)", 22000,
     ["오징어", "문어", "낙지", "주꾸미", "새우", "대하", "게", "꽃게", "대게", "킹크랩", "홍게", "조개",
      "바지락", "모시조개", "백합", "가리비", "꼬막", "홍합", "굴", "전복", "해삼", "멍게", "성게", "고등어",
      "갈치", "삼치", "조기", "참돔", "농어", "우럭", "광어", "숭어", "명태", "동태", "코다리", "북어", "황태",
      "꽁치", "참치", "연어", "장어", "붕장어", "아귀", "가오리", "민어", "전어", "도미", "멸치", "건새우",
      "건멸치", "다시마", "미역", "톳", "김", "조미김", "김밥용김", "삼각김밥김", "파래", "매생이", "우뭇가사리",
      "한천", "해파리", "생선", "오징어채", "골뱅이", "골뱅이캔", "해물", "해물모둠", "새우살", "관자",
      "조개살", "게맛살", "맛살", "어묵", "대구알", "명란", "명란젓", "창란젓", "오징어젓", "낙지젓", "조개젓",
      "어리굴젓", "반건조오징어", "새우젓", "액젓", "멸치육수", "다시마육수", "육수", "육수팩"]),
    ("grain_noodle", "곡물·면·가루·떡", 1000, "500g~1kg", 12000,
     ["쌀", "밥", "현미", "찹쌀", "흑미", "보리", "귀리", "콩", "녹두", "팥", "병아리콩", "렌틸콩", "퀴노아",
      "밀가루", "강력분", "중력분", "박력분", "부침가루", "튀김가루", "빵가루", "가루", "전분", "녹말",
      "소면", "국수", "중화면", "밀가루면", "라면", "우동면", "칼국수면", "메밀면", "쫄면", "당면", "스파게티면",
      "파스타면", "라이스페이퍼", "떡", "떡볶이떡", "쌀떡", "밀떡", "가래떡", "떡국떡", "찹쌀떡", "인절미",
      "만두피", "엿기름", "빵", "식빵", "바게트", "치아바타", "영어머핀", "또띠아", "토르티야", "피타",
      "크루아상", "통밀빵", "호빵", "핫케이크믹스", "쿠스쿠스"]),
    ("dairy", "유제품", 500, "100~500g(우유 1L)", 12000,
     ["우유", "요거트", "요구르트", "그릭요거트", "플레인요거트", "생크림", "버터", "치즈", "체다치즈",
      "모차렐라", "모짜렐라", "파르미지아노", "페코리노", "고르곤졸라", "리코타", "마스카포네", "스트링치즈",
      "크림치즈", "브리치즈", "블루치즈", "염소치즈", "할루미", "파니르", "분유", "연유", "아이스크림"]),
    ("processed", "가공식품·편의점", 500, "1팩·단품 500g 이하", 12000,
     ["두부", "어묵", "맛살", "햄", "소시지", "만두", "물만두", "김치", "묵은지", "장아찌", "단무지", "참치",
      "스팸", "떡볶이", "컵라면", "도시락", "삼각김밥", "김밥", "핫바", "소시지바", "과자", "케이크", "호빵",
      "젤리", "초콜릿", "사탕", "껌", "통조림", "옥수수통조림", "옥수수콘", "꽁치통조림", "고추참치",
      "참치캔", "청포묵", "도토리묵", "묵", "유부", "낫토", "미트볼", "너구리", "짜파게티", "불닭볶음면",
      "사리곰탕면", "카레라면", "스파게티", "쌀국수", "생생우동", "진짬뽕", "오모리", "신라면", "컵떡볶이",
      "불닭떡볶이", "치즈빵", "샌드위치", "바나나맛우유", "딸기우유", "메론맛 우유", "초코우유",
      "바닐라 라떼", "헤이즐넛 아메리카노", "녹차 티백", "라면스프", "마늘 소시지", "슬라이스햄", "샌드위치햄",
      "날계란", "반숙란", "삶은달걀", "얼음컵", "구슬아이스크림", "꿀호떡", "다이제", "누텔라", "리치맛 젤리",
      "삼각김밥김", "생크림파이", "롤케이크", "참치와크래퍼", "참치와크래커", "초코송이", "캔디라떼",
      "메밀소바장국", "마장면소스", "머스터드소스", "김가루·와사비·참기름", "남은 김밥", "편의점", "시리얼"]),
]
CAT_BY_KEY = {c[0]: c for c in CATS}
DRINK_KW = ["주스", "사이다", "콜라", "탄산수", "생수", "인스턴트커피", "에스프레소", "맥주", "와인", "샴페인",
            "브랜디", "럼", "위스키", "스카치", "리큐르", "막걸리", "박카스", "파워에이드", "밀키스", "두유",
            "차", "커피", "쌍화탕", "배즙", "석류즙"]
DRINK_CAP = ("drink", "음료·주류", 1000, "1병·1L 단품", 12000, DRINK_KW)
TOOL_CAP = ("tool", "도구·주방템", None, "가정용 1개", 60000, [])
PRODUCT_WEIGHT = ("전자레인지", "에어프라이어", "오븐", "밥솥", "믹서기", "블렌더", "커피머신", "에스프레소")
NON_ROCKET_FACTOR = 0.55          # 비로켓은 가격 상한×0.55 초과(또는 기존가×1.5)면 탈락
_ING_CAT = {"v": None}


def category_of(q, kind=None):
    """재료·도구 이름 → CATS 행. (kind: universe 의 ing/tool/kit/conv)"""
    qs = str(q or "")
    if kind in ("tool", "kit") or (kind is None and _is_tool(qs, "")):
        return TOOL_CAP
    if kind == "conv":
        return CAT_BY_KEY["processed"]
    for c in CATS:
        if qs in c[5]:
            return c
    for c in CATS:
        for kw in c[5]:
            if len(kw) >= 2 and kw in qs:
                return c
    for kw in DRINK_KW:
        if qs == kw or (len(kw) >= 2 and kw in qs):
            return DRINK_CAP
    if _ING_CAT["v"] is None:
        ic = _read("ing_cat.json") or {}
        info = {x.get("n"): x.get("cat") for x in (_read("ingredients.json") or []) if isinstance(x, dict)}
        _ING_CAT["v"] = (ic, info)
    ic, info = _ING_CAT["v"]
    c0 = ic.get(qs) or info.get(qs) or ""
    if c0 == "채소":
        return CAT_BY_KEY["veg"]
    if c0 in ("양념·향신", "허브·향신료"):
        return CAT_BY_KEY["spice"]
    if c0 in ("장·소스", "양념·소스"):
        return CAT_BY_KEY["sauce"]
    if c0 == "기름·오일":
        return CAT_BY_KEY["oil"]
    if c0 in ("곡물·면",):
        return CAT_BY_KEY["grain_noodle"]
    if c0 == "육류":
        return CAT_BY_KEY["meat_egg"]
    if c0 in ("유제품·계란",):
        return CAT_BY_KEY["dairy"]
    if c0 == "해산물":
        return CAT_BY_KEY["seafood"]
    if c0 in ("과일·견과", "과일", "콩·견과"):
        return CAT_BY_KEY["fruit_nut"]
    if c0 == "빵·가공":
        return CAT_BY_KEY["grain_noodle"]
    if c0 in ("음료·주류", "주류·기타"):
        return DRINK_CAP
    return CAT_BY_KEY["processed"]


# ── v89.14: 규격 파서(app._pop_spec 과 같은 규칙) ─────────────────────────
_POP_QTY = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)", re.I)
_CNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(개입|개|구|입|매|팩|봉|병|캔|통|묶음|세트|박스|포|줄|장|롤|p|P|ea|EA)")
_X_RE = re.compile(r"[xX×*]\s*(\d+)")


def _spec_one(s):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\s*[*x×]\s*(\d+)", s, re.I)
    if m:
        kind = "ml" if m.group(2).lower() in ("ml", "l") else "g"
        w = float(m.group(1)) * (1000.0 if m.group(2).lower() in ("kg", "l") else 1.0)
        return w * int(m.group(3)), kind
    found = _POP_QTY.findall(s)
    if not found:
        return None
    vals = [float(a) * (1000.0 if b.lower() in ("kg", "l") else 1.0) for a, b in found]
    if len(set(vals)) != 1:          # 용량이 여러 개 적혀 있으면(벌크 옵션 등) 믿지 않는다
        return None
    w = vals[0]
    kind = "ml" if found[0][1].lower() in ("ml", "l") else "g"
    cnts = re.findall(r"(\d+)\s*(개입|개|팩|봉|박스|병|캔|통|묶음|세트|입)", s)
    if cnts:
        n = int(cnts[-1][0])
        if n > 1:
            w *= n
    return w, kind


def spec_amount(prod):
    """상품명 → (총량 g/ml, 'g'|'ml') 또는 None. '중+대' 같은 크기 표기는 묶음 '+'로 오인하지 않는다."""
    s = str(prod or "")
    s = re.sub(r"(?<=[가-힣])\+(?=[가-힣])", " ", s)
    if "+" in s:
        parts = [p for p in s.split("+") if _POP_QTY.search(p)]
        if len(parts) > 1:
            tot = 0.0
            kind = None
            for p in parts:
                sp = _spec_one(p)
                if not sp:
                    return None
                tot += sp[0]
                kind = sp[1]
            return tot, (kind or "g")
    sp = _spec_one(s)
    if sp:
        return sp
    g = product_grams(s)
    if g:
        unit = "ml" if (re.search(r"\d\s*(?:ml|l)\b", s, re.I) and not re.search(r"\d\s*(?:kg|g)\b", s, re.I)) else "g"
        return float(g), unit
    return None


def spec_text(amount, kind="g"):
    """(3000,'g')→'3kg', (1680,'ml')→'1680ml' (app._spec_text 와 같은 표기)."""
    if kind == "ml":
        if amount >= 1000 and amount % 100 == 0:
            return "%gL" % (amount / 1000.0)
        return "%gml" % amount
    if amount >= 1000:
        return "%gkg" % (amount / 1000.0)
    return "%gg" % amount


def parse_counts(prod):
    s = str(prod or "")
    cnts = [(float(a), b) for a, b in _CNT_RE.findall(s)]
    xs = [int(x) for x in _X_RE.findall(s)]
    return cnts, xs


def household_issues(query, prod, price, kind=None, base_price=None, rocket=None):
    """v89.14: 가정용 소분 상품인지 — 문제 코드 목록(빈 목록 = 통과).
    전수감사(audit_products.py, 2026-12-24)와 같은 기준: 금지어·규격 미표기·상한 초과·
    묶음/다중개입·합포장·가격 상한·비로켓 고가·도구 규격 불일치."""
    s = str(prod or "")
    price = int(price or 0)
    issues = []
    if not s.strip():
        return ["PROD_EMPTY"]
    if price <= 0:
        issues.append("PRICE_ZERO")
    cat = category_of(query, kind)
    key, _label, cap, _cap_text, pc, _kw = cat
    is_tool = (key == "tool")
    low = s.lower()
    for w in BAN_WORDS:
        if w.lower() in low:
            issues.append("BULK_WORD")
            break
    if is_tool:
        # 도구: 쿼리 규격 토큰(20cm·3L·500ml·2단·18cm)이 상품명에 있어야 한다
        for tok in re.findall(r"\d+(?:\.\d+)?(?:cm|mm|L|ml|g|kg|인치|단|호)", str(query or "")):
            if _norm(tok) not in _norm(s):
                issues.append("SIZE_MISS")
                break
        # 도구: 쿼리 낱말이 하나도 안 겹치는데 2글자 조각만 우연히 맞은 상품 차단
        #   (예: '국자 거치대 스탠딩' → '…2세대 스텐 바나나걸이'의 '대스')
        if not _one_token_hit(query, s):
            issues.append("TOKEN_MISS")
        limit = 300000 if any(k in str(query or "") for k in APPLIANCE_KW) else pc
        if price > limit:
            issues.append("PRICE_HIGH")
    else:
        for w in FOOD_BULK:
            if w in s:
                issues.append("BULK_WORD")
                break
        amt = spec_amount(s)
        if amt is None:
            issues.append("SPEC_NONE")
        else:
            amount, _unit = amt
            if cap is not None and amount > cap * 1.0001:
                issues.append("OVERSIZE")
            cnts, xs = parse_counts(s)
            if any(x >= 2 for x in xs):
                issues.append("MULTIPACK")
            maxcnt = max([n for n, _ in cnts], default=0)
            if maxcnt >= 3 and not (key == "seafood" and re.search(r"g\b", s) and amount <= cap):
                issues.append("MULTIPACK")
            elif maxcnt == 2 and amount > cap * 0.8:
                issues.append("MULTIPACK")
            if "+" in s and ("세트" in s or "1개" not in s or re.search(r"\d\s*(g|kg|ml|l)\s*\+", s)):
                issues.append("BUNDLE")
        if price > pc:
            issues.append("PRICE_HIGH")
        if rocket is False:
            cap_lo = pc * NON_ROCKET_FACTOR
            if price > cap_lo:
                issues.append("NON_ROCKET_HIGH")
            elif base_price and price >= float(base_price) * 1.5:
                issues.append("NON_ROCKET_HIGH")
    return issues


def _one_token_hit(query, prod):
    """쿼리 낱말(2글자 이상) 중 하나라도 상품명에 있는지 — 도구 오매칭 방지용."""
    return _strict_kw_ok(query, prod, any_token=True)


def _strict_kw_ok(query, prod, any_token=False):
    """v89.14: 재료 오매칭 방지 — 2글자 조각 우연 일치(kw_hit 마지막 규칙)를 허용하지 않는다.
    (예: '생강가루' → '계피가루'(가루), '올리고당' → '올리…쌀조청', '국자 거치대' → '…2세대…')
    any_token=True 면 쿼리 낱말 중 하나만 겹쳐도 통과(도구·키트용). 단, 20cm·3L 같은 수치 규격 토큰은
    낱말 일치로 치지 않는다(예: '원형 케이크틀 18cm' → '…16.5 x 18cm' 18cm만 같은 상품)."""
    s = unicodedata.normalize("NFKC", str(query or ""))
    for ch in "()[]/,·":
        s = s.replace(ch, " ")
    p = unicodedata.normalize("NFKC", str(prod or ""))
    for ch in "()[]/,·":
        p = p.replace(ch, " ")
    qn = "".join(s.split()).lower()
    pn = "".join(p.split()).lower()
    if not qn or not pn:
        return False
    if qn in pn:
        return True
    key = str(query or "").strip()
    for a in KW_ALIAS.get(key, ()):
        if "".join(str(a).split()).lower() in pn:
            return True
    toks = [t.lower() for t in s.split() if len(t) >= 2 and not t.isdigit()]
    if not toks:
        return True
    if any_token:
        core = [t for t in toks if not re.fullmatch(r"\d+(?:\.\d+)?(?:cm|mm|l|ml|g|kg|인치|단|호)", t)]
        return any(t in pn for t in (core or toks))
    if all(t in pn for t in toks):
        return True
    if len(toks) == 1 and toks[0] in pn:
        return True
    return False


def _alt_queries(q):
    """v89.14: 가정용 소분 재검색 키워드 — 카테고리 상한 용량 중심.
    예) 생강 → '생강 100g'·'생강 200g' · 간장 → '간장 500ml' · 설탕 → '설탕 300g'·'설탕 1000g'."""
    if _is_tool(q, ""):
        return [str(q) + " 가정용", str(q) + " 소형", str(q) + " 주방"]
    cat = category_of(q)
    cap = cat[2]
    liquid = cat[0] in ("sauce", "oil", "drink") or str(q).endswith(("간장", "식초", "기름", "오일", "청", "액", "소스", "주스", "시럽"))
    unit = "ml" if liquid else "g"
    step = 100 if cat[0] in ("spice", "small_veg", "mushroom") else (300 if unit == "g" else 500)
    out = []
    if cap:
        for v in (step, cap):
            out.append("%s %d%s" % (q, v, unit))
    out += [str(q) + " 소포장", str(q) + " 가정용"]
    seen, res = set(), []
    for x in out:
        if x not in seen:
            seen.add(x)
            res.append(x)
    return res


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
    "달걀물용 달걀": ("계란", "대란"),
    "정종": ("준마이", "청주"),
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
    "소세지": ("소시지",),   # v89.83: 12-30 오늘의 레시피 소세지계란볶음밥(도나우 케네디소시지) — 소세지=소시지 표기 동의어
    # v89.14 (2026-12-24 전수감사): 동의어 보강
    "국간장": ("조선간장",),
    "생크림": ("휘핑크림",),
    "올리브오일": ("올리브유",),
    "박력분": ("박력밀가루", "박력"),
    "강력분": ("강력밀가루", "강력"),
    "중력분": ("중력밀가루", "중력"),
    "통마늘": ("깐마늘",),
    "고운망 체": ("고운체", "채망"),
    # v89.37 (2026-12-26): 상품 링크 누락 재료 A안 6종 + B안 10종 — 대체 상품 캐시와 이어 준다
    "파뿌리": ("대파",),
    "카놀라유": ("카놀라유",),
    "즉석밥": ("즉석밥", "햇반"),
    "배추잎": ("배추",),
    "주키니호박": ("호박",),
    "북어포": ("북어",),
    "막장": ("막장", "된장"),
    "사천고추": ("고추",),
    "꽁치": ("꽁치",),
    "와인": ("와인", "청주"),
    "잔멸치": ("멸치",),
    "흑간장": ("맛간장",),
    "백만송이버섯": ("새송이버섯", "버섯"),
    "스팸": ("햄",),
    "화이트와인": ("청주",),
    # v89.45 (2026-12-27): 제철 총각무 → 알타리무(같은 무) — 국내산 알타리무 1kg 상품 연결
    "총각무": ("알타리", "알타리무", "초롱무"),
}
# v89.37: 인기 상품 캐시 조회(lookup)에서 재료명이 다른 캐시 키로 이어지는 대체 매핑 (A안 6 + B안 10)
#   예) 파뿌리 → 대파(흙대파) · 카놀라유 → 식용유(청정원 카놀라유) · 즉석밥 → 쌀밥(햇반)
#   KW_ALIAS 와 함께 두어야 _pop_hit(재료명, 대상 상품명) 도 통과한다.
LOOKUP_ALIAS = {
    "파뿌리": "대파",
    "카놀라유": "식용유",
    "즉석밥": "쌀밥",
    "배추잎": "알배기배추",
    "주키니호박": "애호박",
    "북어포": "북어",
    "막장": "된장",
    "사천고추": "베트남고추",
    "정종": "청주",
    "꽁치": "꽁치통조림",
    "와인": "청주",
    "화이트와인": "청주",
    "잔멸치": "멸치",
    "흑간장": "맛간장",
    "백만송이버섯": "새송이버섯",
    "스팸": "햄",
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
    "총각무": ("김치",),          # v89.45: 총각김치(절임)는 총각무(생무)가 아니다
    "석류": ("주스",),
    "오리고기": ("훈제",),
    # v89.14 (2026-12-24 전수감사): 도구·가정용품 오매칭 차단
    "거품기": ("세안", "클렌징", "버블", "폼", "화장품"),
    "시루": ("떡", "시루떡", "미니시루", "절편", "앙꼬", "앙금"),
    "밀대": ("물밀대", "바닥", "청소", "드라이어", "걸레", "크린", "이지", "물기"),
    "야채 다지기": ("슬라이서",),
    "국자 거치대 스탠딩": ("집게", "바나나"),
    "실리콘 냄비 거름망": ("튀는기름", "튀는 기름", "덮개"),
    "소주": ("맛술", "청주"),
    # v89.17 (2026-12-26): 쌀밥 → 햇반 등 즉석 쌀밥 상품 허용(태진님 지시 '쌀밥 → 햇반 210g'). 볶음밥·컵밥 등 가공밥만 제외
    "쌀밥": ("볶음밥", "컵밥", "오므라이스"),
    "설탕": ("알룰로스", "에리스리톨", "스테비아", "자일리톨"),
    "올리고당": ("조청",),
    # v89.14 (2026-12-24 API 재검색 결과 점검 후 보강)
    "시루": ("떡", "시루떡", "미니시루", "절편", "앙꼬", "앙금", "설기"),
    "밀대": ("물밀대", "바닥", "청소", "드라이어", "걸레", "크린", "이지", "물기", "극세사", "걸래", "트위스트", "매직", "코메드"),
    "매실": ("음료", "주스", "차", "초록매실"),
    "아보카도": ("추출", "원액", "오일"),
    "무말랭이": ("볶은", "차"),
    "사워크림": ("시즈닝",),
    "우럭": ("낚시", "봉돌"),
    "토란": ("토란대",),
    "검은콩": ("가루",),
    "곤약": ("쫀드기", "젤리"),
    "꼴뚜기": ("볶음", "반찬", "무침", "조림", "튀김"),
    "대합": ("꼬막",),
    "도가니": ("탕", "석영", "주조", "세라믹"),
    "명태": ("튀각", "튀김", "껍질"),
    "유자청": ("병", "쨈"),
    "케일": ("파우더", "가루"),
    "화이트와인": ("식초",),
    "그물 보관망": ("욕실",),
    "감자": ("감자채", "채썬"),
    "홍고추": ("다진",),
    "적양배추": ("마이크로그린", "새싹"),
    "막걸리": ("식초",),
    "토종닭": ("내장",),
    "달걀물용 달걀": ("찜기", "냄비", "실리콘"),
    "비트": ("건조", "비트차"),
    "곱창": ("전골",),
    "돼지고기": ("묵은지", "찜", "밀키트"),
    "라임": ("씨그램", "탄산", "에이드", "아령", "논슬립"),
    "피스타치오": ("스프레드", "와퍼", "아이스크림", "젤라또"),
    "초록매실": ("음료",),
    "홍고추": ("건홍고추", "다진", "말린"),
    "원형 케이크틀 18cm": ("노루지", "유산지"),
}
TOOL_WRONG = ("세안", "클렌징", "화장품", "스킨케어", "반려", "강아지", "고양이")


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


def pick_product(query, products, kind=None, base_price=None):
    """인기 상품 고르기 — v89.14 (2026-12-24 전수감사 강화).
    1차 필터: kw_hit · 금지어·업소용/대용량 · 규격 미표기 · 카테고리 상한 초과 ·
             개수/묶음 위반 · 가격 상한 초과 · 비로켓 고가 · 도구 규격 불일치.
    2차 정렬: (hit, rocket, price, rank) — 로켓 우선 → 낮은 총액 우선 → 판매순.
    통과 상품이 없으면 None(호출부가 소분 키워드로 재검색, 그래도 없으면 기존 링크 유지)."""
    if not products:
        return None
    qn = _norm(query)
    toks = [t for t in _tokens(query) if len(t) >= 2 and not t.isdigit()]
    if kind is None:
        kind = "tool" if _is_tool(query, "") else None
    best = None
    for p in products:
        prod = p.get("prod") or ""
        url = p.get("url") or ""
        price = int(p.get("price") or 0)
        if not url.startswith("http") or price <= 0:
            continue
        if not kw_hit(query, prod):
            continue
        if category_of(query, kind)[0] != "tool" and not _strict_kw_ok(query, prod):
            continue
        low = prod.lower()
        if any(w.lower() in low for w in TOOL_WRONG):
            continue
        if household_issues(query, prod, price, kind=kind, base_price=base_price, rocket=bool(p.get("rocket"))):
            continue
        pn = _norm(prod)
        hit = bool(qn and qn in pn)
        if not hit and toks:
            hit = all(_norm(t) in pn for t in toks)
        score = (0 if hit else 1, 0 if p.get("rocket") else 1, price, int(p.get("rank") or 99))
        if best is None or score < best[0]:
            best = (score, p)
    if best is None:
        return None
    p = best[1]
    out = {"q": query, "prod": p["prod"], "price": p["price"], "url": p["url"], "id": p.get("id"),
           "rocket": p.get("rocket"), "img": p.get("img"), "rank": p.get("rank"),
           "checked": datetime.now(KST).strftime("%Y-%m-%d"), "src": "coupang-partners-api"}
    cat = category_of(query, kind)
    if cat[0] != "tool":
        amt = spec_amount(p.get("prod"))
        if amt:
            out["pack"] = spec_text(amt[0], amt[1])
            out["pack_g"] = int(round(amt[0]))
    return out


_BP = {"live": None, "prices": None}


def base_price_of(q):
    """기존 단가(live_prices 우선, 없으면 prices.json) — 비로켓 고가 판정에 쓴다."""
    if _BP["live"] is None:
        lv = _read("live_prices.json") or {}
        _BP["live"] = lv.get("items") if isinstance(lv.get("items"), dict) else (lv or {})
        _BP["prices"] = _read("prices.json") or {}
    v = _BP["live"].get(q) or _BP["prices"].get(q) or {}
    try:
        return float(v.get("price") or 0) or None
    except Exception:
        return None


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
        "식기건조대", "진공 밀폐용기", "채소 보관 용기", "스텐 바트", "미니 블렌더",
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
                picked = pick_product(q, prods, kind=u.get("kind"), base_price=base_price_of(q))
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
                        picked = pick_product(q, aprods, kind=u.get("kind"), base_price=base_price_of(q))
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
        # v89.15 (2026-12-25): 공용 메인 링크(jz0sMaaSBg)는 상품 링크가 아니다 — 조회에서도 뺀다
        if isinstance(it, dict) and it.get("url") and "jz0sMaaSBg" not in str(it.get("url")):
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
    keys = [n]
    al = LOOKUP_ALIAS.get(n)          # v89.37: 대체 상품 캐시 키 (예: 파뿌리 → 대파)
    if al and al not in keys:
        keys.append(al)
    keys.append(tool_query(n))
    for k in keys:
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
