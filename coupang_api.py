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
CALLS_PER_HOUR = int(os.environ.get("COUPANG_CALLS_PER_HOUR", "8"))


def enabled():
    return bool(os.environ.get("COUPANG_ACCESS_KEY") and os.environ.get("COUPANG_SECRET_KEY"))


def _authorization(method, path, query):
    access = os.environ["COUPANG_ACCESS_KEY"]
    secret = os.environ["COUPANG_SECRET_KEY"]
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
    """상품명이 재료와 맞고 규격이 파싱되는 것 중 소분(결제 금액 작은 것) 우선."""
    import re
    best = None
    for p in products:
        if name not in p["prod"] or not p["price"]:
            continue
        m = re.findall(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|L)\b", p["prod"])
        if not m:
            continue
        grams = 0.0
        for num, unit in m:
            grams += float(num) * {"kg": 1000, "g": 1, "ml": 1, "L": 1000}[unit]
        if not (5 <= grams <= 40000):
            continue
        score = (p["price"], grams)
        if best is None or score < best[0]:
            best = (score, p, grams)
    if not best:
        return None
    _, p, grams = best
    return {"n": name, "pack": "%d%s" % (round(grams), "g"), "pack_g": int(round(grams)),
            "price": p["price"], "prod": p["prod"],
            "url": p["url"] or ("https://www.coupang.com/np/search?q="
                                + urllib.parse.quote(name) + "&lptag=" + LPTAG),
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
    for n in names:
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
