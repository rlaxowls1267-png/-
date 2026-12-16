# -*- coding: utf-8 -*-
"""식비세이버 검색 페이지 파서 (2026-12-16 마크업 기준).

사이트 카드에서 <b class="spec"> 이 사라지고 <div class="unit">100g당 …원</div> 만 남았다.
그래서 상품명에서 규격을 뽑고, 100g당 단가로 교차 확인해 '팩 무게'를 정한다.
"""
import html as html_mod
import re
import urllib.parse
import urllib.request

import price_source as ps

SITE = "https://sikbisaver.kr/search?q="
MASS = {"kg": 1000.0, "g": 1.0, "ml": 1.0, "l": 1000.0}
MASS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\b", re.I)
CNT_RE = re.compile(r"(\d+)\s*(개입|개|입|봉|팩|묶음|구|매|장|캔|병)(?![가-힣])")


def _clean(s):
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    return html_mod.unescape(s).strip()


def fetch(q, extra="&n=80", timeout=25):
    url = SITE + urllib.parse.quote(q) + extra
    req = urllib.request.Request(url, headers={
        "User-Agent": ps.UA,
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def per100_of(unit_txt):
    """'100g당 2,275원' → 2275.0 (100g 또는 100ml 기준)."""
    m = re.search(r"100\s*(?:g|ml)\s*당\s*([\d,]+)\s*원", str(unit_txt or ""))
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


def size_of(title, price=None, unit100=None):
    """상품명 → (팩 무게 g, 규격 표기). 100g당 단가가 있으면 그걸로 검증한다."""
    t = re.sub(r"[\\(\\[][^\\)\\]]*[\\)\\]]", " ", str(title or ""))
    masses = [(m.start(), m.end(), float(m.group(1)) * MASS[m.group(2).lower()], m.group(0))
              for m in MASS_RE.finditer(t)]
    if not masses:
        return None, ""
    cands = []
    masses = [m for m in masses if m[2] > 1]
    if not masses:
        return None, ""
    for s, e, g, txt in masses:
        mult = 1
        tail = t[e:e + 14]
        mm = re.match(r"\s*[×xX*]\s*(\d+)", tail) or re.match(r"\s*,?\s*(\d+)\s*(?:개입|개|입|봉|팩|묶음|구)", tail)
        if mm:
            mult = int(mm.group(1))
        # 상품명 앞쪽에 '×N' 이 있는 경우(예: '500g 3개입')
        cands.append((g * mult, (txt + ("×%d" % mult if mult > 1 else "")).strip()))
    if price and unit100 and all(c[0] > 1 for c in cands):
        best = min(cands, key=lambda c: abs(price * 100.0 / c[0] - unit100))
        return best
    # 단가 정보가 없으면 마지막(=보통 총량) 규격
    return cands[-1]


def parse(page):
    out = []
    for chunk in page.split('<article class="card"')[1:]:
        pid = re.search(r'data-pid="([^"]+)"', chunk)
        plat = re.search(r'class="badge platform">(.*?)</span>', chunk, re.S)
        title = re.search(r"<h3>(.*?)</h3>", chunk, re.S)
        price = re.search(r'<div class="price"><strong>(.*?)</strong>', chunk, re.S)
        unit = re.search(r'<div class="unit">(.*?)</div>', chunk, re.S)
        spec = re.search(r'<b class="spec">(.*?)</b>', chunk, re.S)
        meta = re.search(r'<div class="meta">(.*?)</div>', chunk, re.S)
        img = re.search(r'<img src="([^"]+)"', chunk)
        if not (title and price):
            continue
        m = re.search(r"([\d,]+)\s*원", _clean(price.group(1)))
        if not m:
            continue
        price_v = int(m.group(1).replace(",", ""))
        title_v = _clean(title.group(1))
        unit100 = per100_of(_clean(unit.group(1)) if unit else "")
        if spec:
            spec_v = _clean(spec.group(1))
            g = ps.pack_grams(spec_v) if spec_v else None
            if not g:
                g, spec_v = size_of(title_v, price_v, unit100)
        else:
            g, spec_v = size_of(title_v, price_v, unit100)
        if spec_v and g:
            spec_v = "%s" % spec_v
        text = _clean(chunk[:1200])
        out.append({
            "pid": pid.group(1) if pid else "",
            "platform": _clean(plat.group(1)) if plat else "",
            "title": title_v,
            "price": price_v,
            "spec": spec_v or "",
            "pack_g": int(round(g)) if g else None,
            "unit100": unit100,
            "checked": _clean(meta.group(1)) if meta else "",
            "img": html_mod.unescape(img.group(1)) if img else "",
            "available": not any(w in text for w in ps.UNAVAILABLE),
        })
    return out
