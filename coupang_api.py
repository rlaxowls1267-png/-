# -*- coding: utf-8 -*-
"""쿠팡파트너스 오픈API 연동 (키가 있을 때만 동작).

키 발급 조건(누적 판매 15만 원)이 채워져 COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 가
환경변수에 들어오면 이 모듈이 식비세이버 수집값보다 먼저 쓰인다. 키가 없거나 호출이
실패하면 조용히 None 을 돌려주고 앱은 기존 경로(식비세이버 → 참고 단가 → 링크)로 내려간다.

서명 규칙(공식 문서):
    message = datetime + method + path + query
    datetime = yyMMdd'T'HHmmss'Z' (UTC)
    Authorization: CEA algorithm=HmacSHA256, access-key=..., signed-date=..., signature=...

호출 한도가 시간당 10회 수준으로 매우 작으므로 요청마다 부르지 않고
data/coupang_prices.json 캐시를 갱신하는 방식만 쓴다(refresh_prices.py 가 하루 1회 호출).
"""
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "data", "coupang_prices.json")
HOST = "https://api-gateway.coupang.com"
SEARCH_PATH = "/v2/providers/affiliate_open_api/apis/openapi/v1/products/search"
DEEPLINK_PATH = "/v2/providers/affiliate_open_api/apis/openapi/v1/deeplink"
LPTAG = "AF0945470"
OFFICIAL_LINK = "https://link.coupang.com/a/jz0sMaaSBg"   # 모든 쿠팡 상품 클릭 링크(공식 추적 링크)
CALLS_PER_HOUR = int(os.environ.get("COUPANG_CALLS_PER_HOUR", "8"))


def _env_keys():
    """v89: 금고 이름 COUPANG_PARTNERS_* 우선, 예전 이름도 받는다."""
    a = os.environ.get("COUPANG_PARTNERS_ACCESS_KEY") or os.environ.get("COUPANG_ACCESS_KEY") or ""
    s = os.environ.get("COUPANG_PARTNERS_SECRET_KEY") or os.environ.get("COUPANG_SECRET_KEY") or ""
    return a, s


def enabled():
    a, s = _env_keys()
    return bool(a and s)


def _authorization(method, path, query):
    access, secret = _env_keys()
    dt = datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
    message = dt + method + path + query
    sig = hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()
    return ("CEA algorithm=HmacSHA256, access-key=%s, signed-date=%s, signature=%s"
            % (access, dt, sig))


def _call(method, path, query="", body=None, timeout=10):
    url = HOST + path + (("?" + query) if query else "")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", _authorization(method, path, query))
    req.add_header("Content-Type", "application/json;charset=UTF-8")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def _out_of_stock(it):
    """검색 결과 한 건이 품절·판매중지인지.

    오픈API 응답에 재고 표시가 있는 경우에만 판단하고, 없으면 False(모름)로 둔다.
    앱은 모름을 품절로 표시하지 않는다.
    """
    for k in ("isOutOfStock", "outOfStock", "isSoldOut", "soldOut", "isOutOfStockItem"):
        v = it.get(k)
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() in ("true", "y", "1", "soldout", "sold_out", "out_of_stock")
    st = str(it.get("productStatus") or it.get("status") or "").strip().upper()
    return st in ("SOLD_OUT", "SOLDOUT", "OUT_OF_STOCK", "DISCONTINUED")


def search(keyword, limit=10):
    """상품 검색 → [{prod, price, url, ...}] (실패하면 예외)."""
    q = urllib.parse.urlencode({"keyword": keyword, "limit": min(10, int(limit))})
    out = _call("GET", SEARCH_PATH, q)
    items = ((out.get("data") or {}).get("productData")) or []
    res = []
    for it in items:
        res.append({
            "prod": it.get("productName") or "",
            "price": int(it.get("productPrice") or 0),
            "url": it.get("productUrl") or "",
            "id": it.get("productId"),
            "rocket": bool(it.get("isRocket")),
            "out_of_stock": _out_of_stock(it),
        })
    return res


def deeplink(urls):
    """일반 쿠팡 URL → 파트너스 링크(가능할 때만)."""
    out = _call("POST", DEEPLINK_PATH, "", body={"coupangUrls": list(urls)})
    data = (out.get("data") or [])
    return [x.get("shortenUrl") or x.get("landingUrl") for x in data]


def load():
    try:
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"at": None, "items": {}, "calls": []}


def save(data):
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0)
    os.replace(tmp, CACHE)


def pick(name, products):
    """상품명이 재료와 맞고 규격이 파싱되는 것 중 소분(결제 금액 작은 것) 우선.

    규격 해석과 단가 정규화는 `price_rotator.normalize_pack` 한 곳에서 한다
    (g·kg·ml·L 뿐 아니라 개·구·입 단위도 같은 기준으로 — 달걀 30구, 우유 1L 등).
    """
    try:
        from price_rotator import normalize_pack
    except Exception:                                # noqa: BLE001 — 순환 임포트 등
        normalize_pack = None
    best = None
    for p in products:
        if p.get("out_of_stock"):
            continue
        prod = p.get("prod") or ""
        if name not in prod or not p.get("price"):
            continue
        pack = normalize_pack(name, prod, p["price"]) if normalize_pack else None
        if not pack or not pack.get("unit_price"):
            continue
        score = (p["price"], pack.get("pack_g") or 0)
        if best is None or score < best[0]:
            best = (score, p, pack)
    if not best:
        return None
    _, p, pack = best
    return {"n": name, "pack": pack["pack"], "pack_g": pack.get("pack_g"),
            "pack_n": pack.get("pack_n"), "unit": pack.get("unit"),
            "price": p["price"], "prod": p["prod"],
            "id": p.get("id"), "out_of_stock": False,
            "unit_price": pack["unit_price"],
            "url": OFFICIAL_LINK,
            "checked": time.strftime("%m. %d.", time.localtime()),
            "src": "coupang-api", "via": "쿠팡파트너스 오픈API"}


def refresh(names):
    """이름 목록을 시간당 한도 안에서 갱신. 반환 (성공수, 실패목록)."""
    if not enabled():
        return 0, [("(키 없음)", "COUPANG_ACCESS_KEY/SECRET_KEY 없음")]
    data = load()
    now = time.time()
    calls = [c for c in data.get("calls", []) if now - c < 3600]
    ok, fail = 0, []
    _wf = {"물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "끓는물", "뜨거운물",
           "따뜻한물", "미지근한물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물"}   # v89.5 물값 0원
    for n in names:
        if "".join(str(n or "").split()) in _wf:
            continue
        if len(calls) >= CALLS_PER_HOUR:
            fail.append((n, "시간당 호출 한도"))
            break
        try:
            got = pick(n, search(n))
            calls.append(time.time())
            if got:
                data.setdefault("items", {})[n] = got
                ok += 1
            else:
                fail.append((n, "맞는 상품 없음"))
        except Exception as e:                       # noqa: BLE001
            fail.append((n, repr(e)))
    data["calls"] = calls
    data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save(data)
    return ok, fail
