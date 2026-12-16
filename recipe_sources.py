# -*- coding: utf-8 -*-
"""실제 레시피 출처에서 재료·양을 수집한다.

1차: 만개의레시피(10000recipe.com) — 검색 → 레시피 상세의 JSON-LD(recipeIngredient,
     recipeInstructions, recipeYield, aggregateRating)를 읽는다. 구조가 고정돼 있어 가장 정확하다.
2차: 유튜브 — 만개의레시피에서 근거를 못 채운 요리에 한해 검색 → 상위 영상 설명에서
     '재료' 줄을 뽑는다.

요청은 순차 1.5초 간격. 결과는 data/recipe_src.json 에 요리별로 쌓는다.
"""
import gzip
import html as html_mod
import json
import os
import re
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
R10000 = "https://www.10000recipe.com"
LPTAG = "AF0945470"


def fetch(url, timeout=25, tries=2):
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9",
                "Accept-Encoding": "gzip", "Accept": "text/html,application/xhtml+xml"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                enc = r.headers.get("Content-Encoding")
            if enc == "gzip":
                raw = gzip.decompress(raw)
            return raw.decode("utf-8", "ignore")
        except Exception as e:                     # noqa: BLE001
            last = e
            time.sleep(2.0)
    raise last


def _clean(s):
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html_mod.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


# ── 만개의레시피 ──────────────────────────────────────────────────
def search_10000(keyword):
    page = fetch(R10000 + "/recipe/list.html?q=" + urllib.parse.quote(keyword))
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]*href="(/recipe/(\d+))"[^>]*>(.*?)</a>', page, re.S):
        seq, title = m.group(2), _clean(m.group(3))
        if seq in seen or len(title) < 2:
            continue
        seen.add(seq)
        out.append({"seq": seq, "title": title,
                    "url": R10000 + "/recipe/" + seq})
    return out


def _ld_recipe(page):
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            d = json.loads(block)
        except Exception:                          # noqa: BLE001
            continue
        for cand in (d if isinstance(d, list) else [d]):
            if isinstance(cand, dict) and cand.get("@type") == "Recipe":
                return cand
    return None


def _image_of(page, d):
    """레시피 대표(완성 요리) 사진 URL. JSON-LD image → og:image → 트위터 카드 순."""
    if isinstance(d, dict):
        img = d.get("image")
        urls = []
        for cand in (img if isinstance(img, list) else [img]):
            if isinstance(cand, str) and cand.startswith("http"):
                urls.append(cand)
            elif isinstance(cand, dict) and str(cand.get("url") or "").startswith("http"):
                urls.append(cand["url"])
        # _f/_m/_s 가 붙지 않은 원본 사진을 먼저 쓴다(가로가 넓다)
        plain = [u for u in urls if not re.search(r"_[fms]\.(jpg|jpeg|png)$", u)]
        if plain or urls:
            return (plain or urls)[0]
    for pat in (r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"',
                r'<meta[^>]+content="([^"]+)"[^>]+property="og:image"',
                r'<meta[^>]+name="twitter:image"[^>]+content="([^"]+)"'):
        m = re.search(pat, page)
        if m and m.group(1).startswith("http"):
            return html_mod.unescape(m.group(1))
    return None


def detail_10000(seq):
    page = fetch(R10000 + "/recipe/" + str(seq))
    d = _ld_recipe(page)
    if not d:
        return None
    ing = d.get("recipeIngredient") or []
    if isinstance(ing, str):
        ing = [x for x in re.split(r"[,·\n]", ing) if x.strip()]
    steps = []
    ins = d.get("recipeInstructions")
    if isinstance(ins, str):
        steps = [x for x in re.split(r"(?<=[.다요])\s+", ins) if x.strip()]
    elif isinstance(ins, list):
        for x in ins:
            if isinstance(x, dict):
                t = x.get("text") or x.get("name") or ""
            else:
                t = str(x)
            t = _clean(t)
            if t:
                steps.append(t)
    y = str(d.get("recipeYield") or "")
    m = re.search(r"(\d+)", y)
    rating = d.get("aggregateRating") or {}
    return {
        "site": "만개의레시피",
        "seq": str(seq),
        "url": R10000 + "/recipe/" + str(seq),
        "title": _clean(d.get("name") or ""),
        "author": _clean((d.get("author") or {}).get("name") or ""),
        "servings": int(m.group(1)) if m else None,
        "reviews": int(str(rating.get("reviewCount") or 0).replace(",", "") or 0),
        "rating": rating.get("ratingValue"),
        "ing": [x.strip() for x in ing if str(x).strip()],
        "steps": steps,
        "image": _image_of(page, d),
    }


# ── 유튜브 (설명에서 재료 줄 뽑기) ────────────────────────────────
def search_youtube(keyword):
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(keyword + " 레시피")
    page = fetch(url, timeout=25, tries=1)
    out, seen = [], set()
    for m in re.finditer(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,4000}?"title":\{"runs":\[\{"text":"(.*?)"\}', page, re.S):
        vid, title = m.group(1), m.group(2)
        if vid in seen:
            continue
        seen.add(vid)
        out.append({"videoId": vid, "title": title.encode().decode("unicode_escape", "ignore")
                    if "\\u" in title else title})
    return out


def youtube_description(video_id):
    page = fetch("https://www.youtube.com/watch?v=" + video_id, timeout=25, tries=1)
    m = re.search(r'"shortDescription":"(.*?)","isCrawlable"', page, re.S)
    if not m:
        return ""
    txt = m.group(1)
    try:
        txt = json.loads('"' + txt + '"')
    except Exception:                              # noqa: BLE001
        txt = txt.replace("\\n", "\n").replace('\\"', '"')
    return txt


def parse_ing_lines(text):
    """설명 글에서 '재료' 블록의 줄만 뽑는다."""
    lines, on = [], False
    for raw in text.splitlines():
        line = raw.strip(" -•·\t")
        if not line:
            continue
        if re.match(r"^\[?\(?(재료|주재료|재료준비|양념|양념장|부재료|준비물|재료 및 양념)", line):
            on = True
            line = re.sub(r"^\[?\(?(재료|주재료|재료준비|양념장|양념|부재료|준비물)[^\]]*\]?\s*[:：]?", "", line)
            if line:
                lines.extend([x.strip() for x in re.split(r"[,/]", line) if x.strip()])
            continue
        if on:
            if re.match(r"^(만드는|조리|순서|레시피|Tip|tip|TIP|영상|구독|좋아요)", line):
                on = False
                continue
            for x in re.split(r"[,/]", line):
                x = x.strip()
                if x:
                    lines.append(x)
    return lines[:30]


def source_youtube(query, dish_name):
    """유튜브 검색 → 상위 영상 설명에서 재료를 뽑는다."""
    try:
        hits = search_youtube(query)
    except Exception:                              # noqa: BLE001
        return None
    for h in hits[:3]:
        try:
            desc = youtube_description(h["videoId"])
        except Exception:                          # noqa: BLE001
            continue
        ings = parse_ing_lines(desc)
        if len(ings) >= 3:
            views = None
            return {
                "site": "유튜브", "seq": h["videoId"],
                "url": "https://www.youtube.com/watch?v=" + h["videoId"],
                "title": h["title"], "author": "", "servings": None, "reviews": 0,
                "ing": ings, "steps": [], "views": views,
            }
        time.sleep(1.0)
    return None


# ── 이름 정규화 ───────────────────────────────────────────────────
_UNIT_ALIAS = [
    ("큰술", ["큰술", "큰술반", "스푼", "수저", "숟가락", "큰스푼", "tbsp", "T"]),
    ("작은술", ["작은술", "티스푼", "작은스푼", "tsp", "t"]),
    ("ml", ["ml", "mL", "리터", "l", "L"]),
    ("g", ["g", "그램", "kg", "킬로그램", "킬로"]),
    ("개", ["개"]), ("대", ["대"]), ("쪽", ["쪽"]), ("장", ["장"]), ("모", ["모"]),
    ("마리", ["마리"]), ("봉", ["봉", "봉지"]), ("팩", ["팩"]), ("캔", ["캔"]),
    ("알", ["알"]), ("구", ["구"]), ("미", ["미"]), ("단", ["단"]), ("줌", ["줌"]),
    ("컵", ["종이컵", "컵"]), ("근", ["근"]), ("줄", ["줄"]),
]
_FRAC = r"(?:\d+\s*/\s*\d+|\d+(?:\.\d+)?)"
NUMRE = re.compile(r"(" + _FRAC + r")\s*([A-Za-z가-힣]+)?")

NONE_WORDS = ["약간", "적당", "적량", "조금", "기호", "취향", "톡톡", "듬뿍", "넉넉", "선택", "생략",
              "있으면", "없으면", "약"]


def _num(s):
    s = s.replace(" ", "")
    if "/" in s:
        a, b = s.split("/")
        try:
            return float(a) / float(b)
        except Exception:                          # noqa: BLE001
            return None
    try:
        return float(s)
    except Exception:                              # noqa: BLE001
        return None


def parse_amount(text):
    """'180g', '1/2T', '1줌 (20g)', '2스푼' → (값, 단위). 단위는 표시 단위."""
    if not text:
        return None
    t = str(text)
    # 괄호 안에 g/ml 로 정확히 적힌 경우를 우선
    for par in re.findall(r"[\(（]([^)）]*)[\)）]", t):
        m = re.search(r"(" + _FRAC + r")\s*(kg|g|ml|mL|L)\b", par)
        if m:
            v = _num(m.group(1))
            u = m.group(2).lower()
            if v:
                return (v * 1000, "ml") if u == "l" else ((v * 1000, "g") if u == "kg" else (v, u))
    body = re.sub(r"[\(（][^)）]*[\)）]", " ", t)
    # '한스푼', '반스푼' 같은 우리말 계량
    m2 = re.search(r"(반|한|두|세|네)\s*(스푼|큰술|수저)", body)
    if m2:
        n = {"반": 0.5, "한": 1, "두": 2, "세": 3, "네": 4}[m2.group(1)]
        return (n, "큰술")
    for m in NUMRE.finditer(body):
        v = _num(m.group(1))
        unit = (m.group(2) or "").strip()
        if v is None:
            continue
        if not unit:
            continue
        for canon, aliases in _UNIT_ALIAS:
            if unit in aliases or unit.startswith(canon):
                if canon in ("g", "ml"):
                    u2 = unit.lower()
                    if u2 in ("kg", "킬로그램", "킬로"):
                        return (v * 1000, "g")
                    if u2 in ("l", "리터"):
                        return (v * 1000, "ml")
                    return (v, canon)
                if canon == "근":
                    return (v * 600, "g")
                if canon == "줌":
                    return (v * 20, "g")
                if canon == "컵":
                    return (v * (180 if unit == "종이컵" else 200), "ml")
                return (v, canon)
    return None


# 낱말로 따로 떨어진 계량 단위·수량 말만 지운다('간장'의 '장', '대파'의 '대'는 건드리지 않는다)
_STANDALONE_QTY = re.compile(
    r"(?<![가-힣])(?:한|두|세|네|다섯|여섯|반|약간|정도|가량|분량|개만|"
    r"큰술|작은술|스푼|수저|컵|종이컵|알|쪽|대|장|모|마리|뿌리|줄기|봉지|봉|팩|캔|줌|근|"
    r"공기|인분|조각|톨|방울|개)(?![가-힣])")


def strip_name(text):
    """'미역 1줌 (20g)' → '미역', '간장 2큰술' → '간장'"""
    t = re.sub(r"[\(（][^)）]*[\)）]", " ", str(text or ""))
    t = NUMRE.sub(" ", t)
    for w in NONE_WORDS:
        t = t.replace(w, " ")
    t = _STANDALONE_QTY.sub(" ", t)
    t = re.sub(r"[^0-9A-Za-z가-힣\s]", " ", t)
    return re.sub(r"\s+", "", t)


class Names:
    """재료 이름 → 표준 이름(ingredients.json) 매칭기."""

    def __init__(self, ingredients):
        self.canon = [g["n"] for g in ingredients if g.get("n")]
        self.alias = {}
        # 표준 이름을 먼저 등록(별칭이 표준 이름을 덮어쓰지 않게)
        for g in ingredients:
            n = g.get("n")
            if n:
                self.alias.setdefault(n, n)
        for g in ingredients:
            n = g.get("n")
            if not n:
                continue
            for a in (g.get("alias") or []):
                a = str(a).strip()
                if len(a) >= 1:                    # '닭'·'파'·'무' 같은 한 글자도 살린다
                    self.alias.setdefault(a, n)
        # 긴 이름부터 검사
        self.keys = sorted(self.alias, key=len, reverse=True)

    def match(self, raw, dish_ings=()):
        raw = strip_name(raw)
        if not raw:
            return None
        for d in dish_ings:                        # 요리 재료 목록에 있는 이름을 우선
            if not d:
                continue
            # 한 글자 원문('닭'·'파')이 긴 이름('닭가슴살소시지'·'파프리카')으로 둔갑하지 않게
            if d in raw or raw == d or (len(raw) >= 2 and raw in d):
                return d
        if raw in self.alias:                      # 정확히 같은 이름이 먼저
            return self.alias[raw]
        for k in self.keys:                        # 긴 이름부터 '원문 안에 들어 있는' 것만
            if len(k) >= 2 and k in raw:
                return self.alias[k]
        return None


# 계량표(qty.py)에 그 단위가 없을 때 쓰는 '하나당 그램' — 단위가 안 맞는데 1을 곱해
# 1g 으로 만드는 일을 막는다(마늘 2쪽=2g, 다시마 1장=1g 같은 오류).
COUNT_GRAMS = {"마리": 600, "대": 30, "쪽": 5, "개": 100, "모": 300, "장": 3, "알": 50,
               "봉": 100, "팩": 100, "캔": 150, "근": 600, "줌": 20, "컵": 200,
               "공기": 210, "인분": 300, "조각": 30, "톨": 3, "방울": 5, "줄": 30,
               "미": 2, "단": 1000, "꼬집": 1, "스푼": 15, "수저": 15, "개입": 100}
# 계량표 기본값으로는 실제와 너무 달라지는 재료 — (재료, 단위) → 그램.
# 순두부 한 봉은 100g이 아니라 300~350g이다(2026-12-16 태진님 지적 — 1봉이 100g로 계산되어
# 순두부찌개 순두부 값이 280원이 되었다).
NAME_UNIT_GRAMS = {("순두부", "봉"): 350, ("순두부", "팩"): 350, ("순두부", "개"): 350,
                   ("순두부", "모"): 350}


def grams_of(name, value, unit, qty):
    """표시 단위 → 그램(대략). qty 값의 4번째는 '표시 단위 1개당 그램'."""
    q = qty.get(name)
    gu = q[3] if q else None
    if unit in ("kg", "L"):
        return value * 1000
    if unit in ("g", "ml"):
        return value
    if q and q[0] == unit and gu:
        return value * gu
    if unit == "큰술":
        if q and q[0] == "큰술" and gu:
            return value * gu
        if q and q[0] == "작은술" and gu:
            return value * gu * 3
        return value * 15
    if unit == "작은술":
        if q and q[0] == "작은술" and gu:
            return value * gu
        if q and q[0] == "큰술" and gu:
            return value * gu / 3.0
        return value * 5
    if unit in COUNT_GRAMS:            # 개·마리·쪽·장 … 단위가 계량표와 다르면 기본값
        return value * NAME_UNIT_GRAMS.get((name, unit), COUNT_GRAMS[unit])
    if gu:
        return value * gu
    return value * 20
