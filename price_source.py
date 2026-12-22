# -*- coding: utf-8 -*-
"""식비세이버(sikbisaver.kr) 검색 결과에서 쿠팡 최저가를 수집한다.

쿠팡은 서버 IP에서 403으로 막혀 있고, 쿠팡파트너스 오픈API 키는 실적 조건 때문에
아직 발급되지 않는다. 대신 식비세이버 검색 페이지가 서버 렌더링한 상품 카드를
읽어 '쿠팡' 배지가 붙은 상품만 골라 100g당 단가가 가장 싼 것을 고른다.

- 동시 요청 없음, 1.5초 간격 순차 요청.
- 결과는 data/live_prices.json 에 기존 prices.json 과 같은 스키마로 저장한다.
    {재료명: {n, pack, pack_g, price, prod, url, checked, src, via, unit_price}}
- 링크는 공식 추적 링크 https://link.coupang.com/a/jz0sMaaSBg 하나로 통일한다(상품명을 함께 보여 주어 값과 링크가 어긋나지 않게 한다).

사용법:
    python3 price_source.py --all                    # 재료 484개 전부
    python3 price_source.py --names 대파,마늘,소고기
    python3 price_source.py --all --limit 60         # 앞에서 60개만
"""
import argparse
import html as html_mod
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

BASE = "https://sikbisaver.kr/search?q="
LPTAG = "AF0945470"
OFFICIAL_LINK = "https://link.coupang.com/a/jz0sMaaSBg"   # 모든 쿠팡 상품 클릭 링크(공식 추적 링크)
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "live_prices.json")

# 완성품·가공식품을 걸러 내는 낱말 (재료 이름 자체에 들어 있으면 그 낱말은 빼고 본다)
PROCESSED = [
    "볶음밥", "김치찌개", "된장찌개", "부대찌개", "짜장", "짬뽕", "라면", "우동", "만두", "튀김",
    "돈가스", "돈까스", "핫도그", "피자", "버거", "샌드위치", "토스트", "떡볶이", "순대", "족발",
    "보쌈", "수육", "불고기", "갈비탕", "곰탕", "설렁탕", "해장국", "육개장", "삼계탕", "찌개",
    "조림", "무침", "장아찌", "젓갈", "양념", "소스", "드레싱", "스프", "수프", "카레", "리조또",
    "파스타", "스파게티", "마카로니", "도시락", "반찬", "밀키트", "간편", "즉석", "전골", "샐러드",
    "샌드", "세트", "선물", "기획", "증정", "쿠폰", "스낵", "과자", "쿠키", "케이크", "빵", "떡",
    "음료", "주스", "스무디", "차", "커피", "아이스크림", "푸딩", "젤리", "초콜릿", "시리얼",
    "그래놀라", "단백질바", "프로틴바", "통조림", "캔", "냉동만두", "육수", "분말", "액상",
    "소분", "박스", "벌크", "대용량", "혼합", "믹스", "양념장", "고추장", "된장", "간장",
    # 완성식품·대용품 걸러 내기 (2026-12-15 추가)
    "죽", "밥", "햄", "소시지", "비엔나", "런천", "후랑크", "너겟", "미트볼", "스팸", "사카린",
    "대용", "감자칩", "칩", "스낵", "쿠키", "과자", "젤리", "초콜릿", "아이스크림", "빙수",
    "통조림", "캔", "레토르트", "밀키트", "도시락", "반찬", "즉석", "간편", "컵밥", "김밥",
    "어묵", "맛살", "게맛살", "만두", "떡갈비", "함박", "스테이크", "피자", "버거", "샌드",
    "토스트", "샐러드", "드레싱", "소스", "양념", "절임", "장아찌", "피클", "시럽", "잼",
    "분말", "가루", "파우더", "농축", "엑기스", "즙", "청", "환", "정", "스틱", "바",
    "선물", "세트", "기획", "증정", "쿠폰", "무료배송", "행사",
    # 사진·상품이 그 재료가 아닌 것을 걸러 내기 (2026-12-15 사진 붙이기)
    "볶음면", "불닭", "컵면", "사발면", "즉석밥", "난백", "난황", "에이드", "요구르트", "요거트",
    "퓨레", "조미김", "맛김", "김부각", "컵누들", "떡국", "누들", "사리면", "스프링클", "토핑",
    "국수", "칼국수", "잔치국수", "닭가슴살", "닭다리살", "닭볶음탕", "닭갈비", "순두부",
    # 생재료 자리에 끼어든 가공·간식·업소용 (2026-12-15 태진님 지적)
    "말랑", "옹심이", "업소용", "급식", "단체", "벌크", "캔디", "파우치", "믹스", "모둠",
    # 횟감·회·뱃살은 요리 재료가 아니다 (2026-12-16 태진님 지적)
    "횟감", "생선회", "사시미", "뱃살", "스테이크용", "구이용",
    # 완성 요리 이름이 붙은 상품 (생재료 자리에 오면 안 됨)
    "동그랑땡", "군고구마", "아이스", "시래기", "순살", "감자탕", "간식", "핫도그", "돈까스", "돈가스",
    "큐브", "이유식", "스테비아", "2단계", "3단계", "아기", "유아",
]
# 수량 단위
MASS = {"kg": 1000.0, "g": 1.0, "l": 1000.0, "ml": 1.0}

# 품절·판매중지 표시 (카드에 이 낱말이 보이면 살 수 없는 상품으로 본다)
UNAVAILABLE = ("품절", "판매중지", "구매불가", "판매종료", "일시품절")

# 쿠팡 상품 사진 썸네일 크기 (핫링크 시 200x200) 
COUPANG_THUMB = "200x200ex"


def _clean(s):
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    return html_mod.unescape(s).strip()


def fetch(keyword, timeout=20):
    url = BASE + urllib.parse.quote(keyword)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def parse_cards(page):
    """검색 결과 HTML → 상품 카드 목록.

    2026-12-18: 식비세이버가 상품 카드를 두 가지로 내려보낸다.
      · 새 카드: <h3 class="pack-title">상품명</h3> … <b class="spec">460g×2</b> · 100g당 805원
      · 옛 카드: <h3>상품명</h3> … 100ml당 1,414원          (규격 칸이 없다)
    예전 정규식은 `<h3>`만 찾아 새 카드(규격이 붙은 쪽)를 통째로 놓쳤다.
    규격 칸이 없는 카드는 사이트가 적어 준 '100g당 ○원'으로 팩 용량을 되돌려 계산한다.
    """
    out = []
    for chunk in page.split('<article class="card"')[1:]:
        pid = re.search(r'data-pid="([^"]+)"', chunk)
        plat = re.search(r'class="badge platform"[^>]*>(.*?)</span>', chunk, re.S)
        title = re.search(r"<h3[^>]*>(.*?)</h3>", chunk, re.S)
        price = re.search(r'<div class="price"><strong>(.*?)</strong>', chunk, re.S)
        spec = re.search(r'<b class="spec">(.*?)</b>', chunk, re.S)
        unit = re.search(r'<div class="unit">(.*?)</div>', chunk, re.S)
        meta = re.search(r'<div class="meta[^"]*">(.*?)</div>', chunk, re.S)
        img = re.search(r'<img src="([^"]+)"', chunk)
        if not (title and price):
            continue
        price_txt = _clean(price.group(1))
        m = re.search(r"([\d,]+)\s*원", price_txt)
        if not m:
            continue
        text = _clean(chunk[:1200])
        unit_txt = _clean(unit.group(1)) if unit else ""
        u100 = re.search(r"100\s*(g|ml)\s*당\s*([\d,]+)\s*원", unit_txt, re.I)
        out.append({
            "pid": pid.group(1) if pid else "",
            "platform": _clean(plat.group(1)) if plat else "",
            "title": _clean(title.group(1)),
            "price": int(m.group(1).replace(",", "")),
            "spec": _clean(spec.group(1)) if spec else "",
            "unit": unit_txt,
            # 사이트가 적어 준 100g(ml)당 단가 — 규격 칸이 없는 카드의 팩 용량 역산에 쓴다
            "unit100": [float(u100.group(2).replace(",", "")), u100.group(1).lower()] if u100 else None,
            "checked": _clean(meta.group(1)) if meta else "",
            "img": html_mod.unescape(img.group(1)) if img else "",
            # 품절·판매중지·구매불가 표시가 있으면 후보에서 뺐다
            "available": not any(w in text for w in UNAVAILABLE),
        })
    return out


def pack_grams(spec, name=None):
    """'500g', '1.2kg', '500g×2', '1kg (2개)' → 그램(또는 ml). 없으면 None."""
    if not spec:
        return None
    s = spec.replace(",", "").lower().replace(" ", "")
    mult = 1
    mm = re.search(r"[×x*](\d+)", s)
    if mm:
        mult = int(mm.group(1))
        s = s[:mm.start()]
    total = 0.0
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)(kg|g|ml|l)\b", s):
        total += float(num) * MASS[unit]
    if total <= 0:
        try:
            sys.path.insert(0, os.path.join(HERE, "data"))
            from qty import Q
            q = Q.get(name or "")
            cm = re.search(r"(\d+(?:\.\d+)?)(개|구|입|봉|팩|미|장|마리|단)", s)
            if cm and q and q[0] in ("개", "구", "봉", "팩", "장", "마리", "단", "미"):
                total = float(cm.group(1)) * mult * (q[3] or 100)
        except Exception:
            return None
    if total <= 0:
        return None
    total *= mult
    if not (5 <= total <= 40000):
        return None
    return total


def pack_from_unit(card):
    """규격 칸이 없는 카드 → 사이트가 적어 준 '100g(ml)당 ○원'으로 팩 용량을 역산.

    100g당 805원 · 7,410원 → 920g. 사이트가 실제 판매 단위로 계산해 둔 값이라
    (예: '참기름 각 350ml 총 700ml' 카드 → 100ml당 1,414원 · 9,900원 → 700ml) 규격 칸과 같은 값을 준다.
    """
    u = card.get("unit100")
    price = card.get("price") or 0
    if not u or not price:
        return None
    per, _unit = u
    if per <= 0:
        return None
    g = price * 100.0 / per
    if g >= 1000:
        g = round(g / 10.0) * 10
    elif g >= 100:
        g = round(g / 5.0) * 5
    else:
        g = round(g)
    if 5 <= g <= 40000:
        return round(g, 1)
    return None


def title_grams(title, name=None):
    """상품명에 적힌 규격 → 총 용량(g/ml).

    '곰곰 국산콩 두부 300g, 1개' → 300 · '500ml×3' → 1500 · '참기름 들기름 각 350ml 총 700ml' → 700
    여러 규격이 적히면 가장 큰 값(총량을 밝힌 쪽)을 쓰고, ×N·N개 표기가 있으면 곱한다.
    """
    t = str(title or "").replace(",", " ")
    vals = []
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\b", t, re.I):
        v = float(num) * MASS[unit.lower()]
        if 5 <= v <= 40000:
            vals.append(v)
    if not vals:
        return None
    total = max(vals)
    mul = re.search(r"[×xX*]\s*(\d+)", t)
    if mul and 2 <= int(mul.group(1)) <= 12:
        total *= int(mul.group(1))
    if 5 <= total <= 40000:
        return round(total, 1)
    return None


def card_pack_g(card, name=None):
    """상품 카드 → 총 용량(g/ml). 규격 칸 → 단가 역산 → 상품명 규격 → 개수×1개 무게(qty)."""
    spec = str(card.get("spec") or "")
    g = pack_grams(spec, name) if spec else None
    if g:
        return g
    g = pack_from_unit(card)
    if g:
        return g
    g = title_grams(card.get("title"), name)
    if g:
        return g
    return None


def _bad_words(name):
    return [w for w in PROCESSED if w not in name]


def coupang_img(url):
    """쿠팡 CDN 사진인가.

    식비세이버 카드에는 '쿠팡' 배지가 붙어 있어도 사진만 CJ더마켓·컬리·현대몰 같은
    다른 쇼핑몰 CDN 을 가리키는 상품이 섞여 있다(2026-12-16 첫 자동 갱신에서 19건).
    그런 사진은 앱이 그대로 핫링크하므로 깨지고, 검사(validate.py)도 막는다.
    그래서 후보는 쿠팡 CDN 사진이 있는 것만 쓴다.
    """
    u = str(url or "")
    return "coupangcdn.com" in u


def thumb(img, size=COUPANG_THUMB):
    """상품 사진을 작게(200x200) 받는 주소로 바꿔다. 쿠팡 CDN 은 크기별 주소를 준다."""
    if not img:
        return ""
    if "coupangcdn.com" in img and "/thumbnails/" in img:
        return re.sub(r"/thumbnails/(?:remote|image)/[^/]+/", "/thumbnails/remote/%s/" % size, img)
    return img


def img_ok(url, timeout=12):
    """사진이 실제로 열리는지(404·깨짐) 확인. 핫링크는 Referer 없이도 열린다."""
    if not url:
        return False
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200 and str(r.headers.get("Content-Type") or "").startswith("image")
    except Exception:                                  # noqa: BLE001
        return False


def pick(name, cards):
    """쿠팡 배지 + 이름 일치 + 용량 파싱 + 가공식품 제외 → 100g당 최저가."""
    bad = _bad_words(name)
    cands = []
    for c in cards:
        if "쿠팡" not in c["platform"]:
            continue
        title = c["title"]
        if name not in title:
            continue
        if any(w in title for w in bad):
            continue
        pg = pack_grams(c["spec"], name)
        if not pg:
            continue
        per100 = c["price"] * 100.0 / pg
        cands.append((per100, pg, c))
    if not cands:
        return None
    cands.sort(key=lambda x: (x[0], len(x[2]["title"])))
    per100, pg, c = cands[0]
    return {
        "n": name,
        "pack": c["spec"],
        "pack_g": int(round(pg)),
        "price": c["price"],
        "prod": c["title"],
        "url": OFFICIAL_LINK,
        "unit_price": int(round(per100)),
        "checked": c["checked"],
        "src": "sikbisaver",
        "via": "식비세이버 " + c["pid"],
    }


ALIAS_QUERY = {
    "국거리소고기": "소고기 국거리", "다진소고기": "다진 소고기", "다진돼지고기": "다진 돼지고기",
    "깨소금": "참깨", "계피가루": "계피", "마늘가루": "마늘분말", "마늘종": "마늘쫑",
    "녹말": "전분", "감자전분": "감자전분", "꽃소금": "천일염", "황설탕": "설탕",
    "진간장": "간장", "양조간장": "간장", "국간장": "국간장", "미역국간장": "국간장",
    "김가루": "김가루", "가다랑어": "가쓰오부시", "노랑파프리카": "파프리카", "빨강파프리카": "파프리카",
    "꽈리고추": "꽈리고추", "건새우": "건새우", "닭안심": "닭안심", "대구살": "대구",
    "동태살": "동태", "라임주스": "라임", "라자냐면": "라자냐", "미니양배추": "방울양배추",
    "멍게": "멍게", "로즈마리": "로즈마리", "오레가노": "오레가노", "올리브오일": "올리브오일",
    "바닐라익스트랙": "바닐라", "밀가루강력분": "강력분", "만가닥버섯": "만가닥버섯",
    "레토르트된장국": "된장국", "그뤼에르치즈": "그뤼에르 치즈", "고추장불고기양념": "고추장",
}


def load(path=OUT):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and "items" in d:
            return d
    except Exception:
        pass
    return {"at": None, "items": {}}


def save(data, path=OUT):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0)
    os.replace(tmp, path)


def collect(names, delay=1.5, path=OUT, verbose=True):
    data = load(path)
    items = data.setdefault("items", {})
    ok, fail = [], []
    for i, name in enumerate(names, 1):
        try:
            page = fetch(name)
            got = pick(name, parse_cards(page))
            if not got and ALIAS_QUERY.get(name):
                q2 = ALIAS_QUERY[name]
                page = fetch(q2)
                got = pick(name, parse_cards(page)) or pick(q2, parse_cards(page))
                if got:
                    got["n"] = name
        except Exception as e:                      # 네트워크·차단·구조 변경
            got = None
            err = repr(e)
        else:
            err = "쿠팡 카드에서 조건에 맞는 상품 없음"
        if got:
            got["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            items[name] = got
            ok.append(name)
            if verbose:
                print(f"[{i}/{len(names)}] {name}: {got['price']}원 {got['pack']} "
                      f"({got['unit_price']}원/100g) {got['prod'][:40]}", flush=True)
        else:
            fail.append((name, err))
            if verbose:
                print(f"[{i}/{len(names)}] {name}: 실패 - {err}", flush=True)
        data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        data["src"] = "sikbisaver"
        if i % 10 == 0 or i == len(names):
            save(data, path)
        if i < len(names):
            time.sleep(delay)
    save(data, path)
    return ok, fail


def all_names():
    with open(os.path.join(HERE, "data", "ingredients.json"), encoding="utf-8") as f:
        ing = json.load(f)
    return [g["n"] for g in ing if g.get("n")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--names")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--delay", type=float, default=1.5)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    if a.names:
        names = [x.strip() for x in a.names.split(",") if x.strip()]
    elif a.all:
        names = all_names()
    else:
        ap.error("--all 또는 --names 가 필요합니다")
    if a.limit:
        names = names[:a.limit]
    ok, fail = collect(names, delay=a.delay, path=a.out)
    print(f"\n성공 {len(ok)} · 실패 {len(fail)}")
    for n, why in fail:
        print("  실패:", n, "-", why)


if __name__ == "__main__":
    main()
