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
# 2026-12-16 전수 교정: 예전 값(마리 600, 개 100, 단 1000) 하나로 뭉뚱그려서
# 디포리 10마리=6kg, 꽈리고추 40개=4kg, 달걀 15개=750g 처럼 금액이 폭등했다.
# 이제 재료 이름별 실제 무게(UNIT_GRAMS)를 먼저 보고, 이름으로 못 잡는 것만 이 기본값을 쓴다.
COUNT_GRAMS = {"마리": 200, "대": 20, "쪽": 5, "개": 80, "모": 300, "장": 5, "알": 50,
               "봉": 150, "팩": 150, "캔": 200, "근": 600, "줌": 20, "컵": 200,
               "공기": 210, "인분": 210, "조각": 30, "톨": 3, "방울": 5, "줄": 30,
               "미": 2, "단": 500, "꼬집": 1, "스푼": 15, "수저": 15, "개입": 100,
               "국자": 20}
# 단위별 '하나가 이보다 무거울 수 없다' 상한 — 크롤링이 엉뚱한 수량을 물어 와도
# 금액이 튀지 않게 막는다(비엔나소시지 18단 = 18kg 같은 값).
MAX_UNIT_GRAMS = {"개": 2000, "마리": 3000, "대": 300, "쪽": 30, "모": 1000, "장": 300,
                  "알": 100, "봉": 2000, "팩": 3000, "캔": 1000, "단": 5000, "줄": 500,
                  "컵": 1000, "공기": 500, "인분": 500, "조각": 300, "근": 600}

# 재료별 실제 무게(단위 1개당 g) — 2026-12-16 태진님 지시로 10,561개 요리 전수 교정.
# 계량표(qty.py)에 그 단위가 없는 재료가 여기서 먼저 잡힌다. 이름은 ingredients.json 표준 이름.
NAME_UNITS = {
    # ── 작은 채소·고추류 ──
    "당근": {"개": 150}, "무": {"개": 1000}, "양배추": {"개": 1000}, "적양배추": {"개": 800},
    "알배추": {"개": 600, "장": 30}, "알배기배추": {"개": 600, "장": 30},
    "배추": {"개": 2000, "장": 50}, "배추잎": {"장": 30}, "봄동": {"장": 30, "개": 20},
    "브로콜리": {"개": 300}, "콜리플라워": {"개": 500},
    "애호박": {"개": 200}, "주키니호박": {"개": 300}, "호박": {"개": 300},
    "단호박": {"개": 500}, "미니단호박": {"개": 250}, "밤호박": {"개": 800},
    "늙은호박": {"개": 1000},
    "오이": {"개": 150}, "백오이": {"개": 150}, "가시오이": {"개": 150},
    "가지": {"개": 200}, "토마토": {"개": 150}, "대저토마토": {"개": 30},
    "찰토마토": {"개": 20}, "방울토마토": {"개": 12, "알": 12},
    "양파": {"개": 200}, "적양파": {"개": 200}, "샬롯": {"개": 30},
    "대파": {"개": 30, "대": 30, "줄": 30}, "쪽파": {"대": 15, "줄": 15, "개": 15},
    "실파": {"대": 15, "줄": 15, "개": 15}, "파": {"개": 30, "대": 30, "줄": 30},
    "파뿌리": {"개": 20, "줄": 20},
    "마늘": {"쪽": 5, "개": 40}, "통마늘": {"개": 40, "알": 5, "쪽": 5},
    "다진마늘": {"쪽": 5}, "생강": {"쪽": 10, "개": 40},
    "마늘종": {"개": 30, "줄": 30}, "마늘쫑": {"개": 30, "줄": 30}, "풋마늘": {"개": 40, "단": 500},
    "풋고추": {"개": 10}, "꽈리고추": {"개": 6, "봉": 100}, "오이고추": {"개": 25},
    "건고추": {"개": 4}, "말린고추": {"개": 3}, "베트남고추": {"개": 2}, "쥐똥고추": {"개": 1.5},
    "피망": {"개": 80}, "빨강파프리카": {"개": 130}, "노랑파프리카": {"개": 130},
    "주황파프리카": {"개": 130}, "청피망": {"개": 80}, "홍피망": {"개": 80},
    "미니파프리카": {"개": 15},
    "양상추": {"개": 500, "장": 10}, "상추": {"장": 8, "단": 300}, "청상추": {"장": 8},
    "로메인": {"개": 300, "장": 20}, "치커리": {"개": 100, "장": 10, "줄": 10},
    "케일": {"장": 10, "단": 300}, "루꼴라": {"개": 50}, "어린잎채소": {"팩": 50},
    "무순": {"팩": 30}, "새싹": {"팩": 30}, "청경채": {"개": 60, "대": 60},
    "콜라비": {"개": 400}, "비트": {"개": 100}, "연근": {"개": 400}, "우엉": {"개": 200, "줄": 150},
    "도라지": {"개": 50}, "더덕": {"개": 30},
    "시금치": {"단": 500, "줄": 20, "봉": 300}, "콩나물": {"봉": 300}, "숙주": {"봉": 300},
    "부추": {"줄": 20, "단": 300, "봉": 300}, "미나리": {"줄": 20, "단": 300},
    "쑥갓": {"줄": 15, "단": 300}, "달래": {"줄": 10, "단": 300, "팩": 50},
    "냉이": {"단": 300}, "참나물": {"줄": 15, "봉": 100}, "머위": {"줄": 15, "단": 500, "봉": 100},
    "아욱": {"단": 300}, "열무": {"단": 800, "개": 100}, "총각무": {"단": 700, "개": 40},
    "얼갈이배추": {"단": 1000, "개": 100}, "단배추": {"단": 1000, "개": 100},
    "무청": {"단": 800}, "곰취": {"단": 300}, "포항초": {"단": 500}, "근대": {"단": 500},
    "샐러리": {"대": 40, "줄": 40, "단": 500}, "아스파라거스": {"대": 20, "줄": 20, "개": 20},
    "옥수수": {"개": 300}, "초당옥수수": {"개": 250}, "방울양배추": {"개": 15},
    "여주": {"개": 200}, "야콘": {"개": 300}, "노각": {"개": 300},
    "죽순": {"개": 100}, "감초": {"개": 1}, "대추": {"개": 5, "알": 5},
    # ── 버섯 ──
    "표고버섯": {"개": 25, "장": 15}, "새송이버섯": {"개": 80, "봉": 300},
    "양송이버섯": {"개": 18, "팩": 200}, "송이버섯": {"개": 30},
    "팽이버섯": {"봉": 150, "개": 150, "팩": 150}, "느타리버섯": {"팩": 150, "봉": 150},
    "만가닥버섯": {"팩": 150, "봉": 150}, "버섯": {"개": 50, "팩": 150, "봉": 150},
    "목이버섯": {"개": 2},
    # ── 과일 ──
    "사과": {"개": 250}, "배": {"개": 400}, "복숭아": {"개": 250}, "천도복숭아": {"개": 150},
    "황도": {"개": 150}, "바나나": {"개": 120}, "귤": {"개": 80}, "한라봉": {"개": 200},
    "레드향": {"개": 200}, "오렌지": {"개": 180}, "자몽": {"개": 250}, "레몬": {"개": 100},
    "라임": {"개": 50}, "아보카도": {"개": 200}, "망고": {"개": 200}, "키위": {"개": 100},
    "골드키위": {"개": 100}, "딸기": {"개": 15, "알": 15, "팩": 300},
    "체리": {"개": 8}, "무화과": {"개": 50}, "참외": {"개": 300}, "멜론": {"개": 1500},
    "수박": {"개": 5000}, "포도": {"개": 300, "알": 5}, "청포도": {"개": 300, "알": 5},
    "샤인머스켓": {"알": 8, "개": 500, "송이": 500}, "블루베리": {"개": 100, "팩": 100}, "살구": {"개": 40},
    "자두": {"개": 40}, "파인애플": {"개": 100}, "파파야": {"개": 500}, "석류": {"개": 300},
    "단감": {"개": 200}, "홍시": {"개": 150}, "감": {"개": 200},
    "바질잎": {"개": 1, "장": 1}, "바질": {"장": 1, "줄": 5},
    # ── 유제품·치즈 ──
    "슬라이스치즈": {"장": 20, "개": 20}, "체다치즈": {"장": 20, "개": 20},
    "치즈": {"장": 20, "개": 20}, "고다치즈": {"장": 20}, "스트링치즈": {"개": 20},
    "모차렐라": {"개": 100, "봉": 200, "팩": 200}, "크림치즈": {"개": 200},
    "부라타치즈": {"개": 100}, "피자치즈": {"팩": 200, "봉": 200}, "리코타치즈": {"개": 200},
    "파르미지아노": {"개": 100}, "브리치즈": {"개": 125}, "사워크림": {"개": 200},
    "생크림": {"개": 200}, "두유": {"팩": 190, "개": 190}, "플레인요거트": {"개": 100},
    "그릭요거트": {"개": 100}, "요거트": {"개": 100}, "요구르트": {"개": 65},
    # ── 고기·햄·소시지 ──
    "삼겹살": {"줄": 200}, "소갈비": {"개": 100, "팩": 500, "대": 500},
    "등갈비": {"팩": 500, "대": 500}, "양갈비": {"개": 100, "대": 100},
    "닭가슴살": {"개": 100, "팩": 500, "봉": 500}, "닭다리": {"개": 100},
    "닭봉": {"개": 50}, "닭윙": {"개": 50}, "닭날개": {"개": 50},
    "닭고기": {"마리": 700, "개": 100}, "닭볶음탕용": {"마리": 700},
    "닭볶음탕용닭": {"마리": 700}, "삼계탕용닭": {"마리": 700}, "토종닭": {"마리": 1000},
    "영계": {"마리": 700}, "오리": {"마리": 1000, "개": 300}, "오리고기": {"마리": 1000},
    "소고기": {"개": 100, "봉": 100, "팩": 300}, "돼지고기": {"개": 100, "팩": 300},
    "다진돼지고기": {"개": 100}, "햄": {"장": 20, "줄": 20, "개": 100, "팩": 200},
    "스팸": {"개": 200}, "통조림햄": {"개": 200}, "비엔나소시지": {"개": 15, "단": 15},
    "프랑크소시지": {"개": 25}, "베이컨": {"장": 15, "줄": 30, "팩": 100},
    "프로슈토": {"장": 10}, "살라미": {"장": 5}, "순대": {"팩": 200, "개": 150},
    "족발": {"개": 300},
    # ── 해산물 ──
    "멸치": {"마리": 5, "개": 3}, "디포리": {"마리": 5, "개": 3}, "국물멸치": {"마리": 5, "개": 3},
    "건새우": {"마리": 3, "개": 2, "봉": 100}, "뱅어": {"마리": 2, "개": 2, "장": 2},
    "새우": {"마리": 12, "개": 12}, "새우살": {"마리": 8, "개": 8}, "대하": {"마리": 30, "개": 30},
    "중하": {"마리": 15, "개": 15}, "흰다리새우": {"마리": 20, "개": 20},
    "왕새우": {"마리": 40, "개": 40}, "자숙새우": {"마리": 12, "개": 12},
    "냉동새우": {"마리": 12, "개": 12}, "보리새우": {"마리": 10, "개": 10},
    "딱새우": {"마리": 15}, "꽃새우": {"마리": 10}, "칵테일새우": {"마리": 8, "개": 8},
    "모시조개": {"마리": 10, "개": 10}, "바지락": {"마리": 8, "개": 8, "봉": 300, "팩": 300},
    "홍합": {"마리": 10, "개": 10, "봉": 300}, "꼬막": {"마리": 10, "개": 10, "팩": 300},
    "백합": {"마리": 20, "개": 20}, "동죽": {"마리": 15}, "가리비": {"마리": 30, "개": 30},
    "키조개": {"개": 50}, "키조개관자": {"개": 20}, "소라": {"개": 80}, "대합": {"개": 80},
    "전복": {"개": 80}, "관자": {"개": 20, "마리": 20, "팩": 200},
    "오징어": {"마리": 120, "개": 120}, "갑오징어": {"마리": 150, "개": 150},
    "물오징어": {"마리": 120}, "한치": {"마리": 60}, "건오징어": {"마리": 40},
    "마른오징어": {"마리": 40}, "반건조오징어": {"마리": 60}, "오징어몸통": {"마리": 100},
    "오징어다리": {"마리": 60}, "오징어링": {"팩": 200}, "낙지": {"마리": 300, "개": 300},
    "주꾸미": {"마리": 60}, "문어": {"마리": 600}, "쥐포": {"마리": 30, "장": 10},
    "학꽁치": {"마리": 30}, "양미리": {"마리": 15, "팩": 300}, "꽃게": {"마리": 250},
    "홍게": {"마리": 300}, "킹크랩": {"마리": 1500}, "대게": {"마리": 800, "봉": 500},
    "멍게": {"마리": 100, "개": 100}, "해삼": {"마리": 100, "개": 100},
    "고등어": {"마리": 275, "개": 275, "팩": 300}, "갈치": {"마리": 300}, "조기": {"마리": 80},
    "참조기": {"마리": 60}, "굴비": {"마리": 100}, "부세": {"마리": 100},
    "가자미": {"마리": 120}, "기름가자미": {"마리": 100}, "참가자미": {"마리": 100},
    "도다리": {"마리": 100}, "동태": {"마리": 400}, "코다리": {"마리": 250},
    "명태": {"마리": 400}, "황태": {"마리": 200}, "북어": {"마리": 200},
    "대구": {"마리": 500}, "삼치": {"마리": 300}, "전어": {"마리": 150}, "준치": {"마리": 120},
    "서대": {"마리": 80}, "민어": {"마리": 400}, "농어": {"마리": 400}, "우럭": {"마리": 400},
    "볼락": {"마리": 100}, "아귀": {"마리": 600}, "메기": {"마리": 600},
    "장어": {"마리": 300}, "임연수어": {"마리": 200}, "메로": {"마리": 200, "팩": 200},
    "방어": {"마리": 500}, "참치": {"마리": 300, "개": 100}, "연어": {"마리": 300, "개": 100},
    "도미": {"마리": 400}, "감성돔": {"마리": 300},
    "명란젓": {"개": 50, "줄": 100}, "명란": {"개": 50},
    # ── 가공·면·떡·밥 ──
    "어묵": {"개": 40, "장": 20, "봉": 300}, "사각어묵": {"장": 15, "개": 15},
    "막대어묵": {"개": 30}, "꼬치어묵": {"개": 50}, "게맛살": {"개": 15, "줄": 15, "팩": 200},
    "맛살": {"개": 15, "줄": 15, "팩": 200}, "크래미": {"개": 15, "줄": 15},
    "김밥용김": {"장": 2.5}, "조미김": {"장": 3, "봉": 5, "팩": 20},
    "김가루": {"봉": 20, "개": 20}, "후리카게": {"봉": 10}, "다시마": {"장": 3, "쪽": 1},
    "다시마육수": {"개": 4, "알": 4}, "육수": {"개": 4, "알": 4, "봉": 500},
    "코인육수": {"개": 4, "알": 4}, "육수코인": {"개": 4, "알": 4}, "치킨스톡": {"개": 4},
    "사골": {"봉": 500, "개": 500}, "사골육수": {"봉": 500},
    "라면": {"봉": 120, "개": 115}, "우동면": {"봉": 200, "개": 200, "팩": 200},
    "우동사리": {"개": 200, "봉": 200}, "칼국수면": {"개": 150, "봉": 500},
    "스파게티면": {"팩": 500, "봉": 500}, "라자냐면": {"장": 20}, "춘권피": {"장": 10},
    "만두": {"개": 25, "봉": 600}, "냉동만두": {"개": 20}, "만두피": {"팩": 300},
    "떡볶이떡": {"개": 10, "봉": 400}, "가래떡": {"개": 80, "줄": 200},
    "쌀밥": {"개": 210, "인분": 210, "공기": 210}, "즉석밥": {"개": 210},
    "식빵": {"개": 45, "쪽": 30, "장": 45, "봉": 400}, "베이글": {"개": 100},
    "호밀빵": {"장": 40, "개": 40}, "바게트빵": {"개": 200}, "피타브레드": {"개": 80, "장": 80},
    "단무지": {"줄": 50, "개": 50, "팩": 200}, "쌈무": {"장": 5}, "피클": {"개": 15},
    "얼음": {"개": 10}, "젤라틴": {"장": 2.5}, "잣": {"개": 0.5},
    "카레가루": {"봉": 100}, "호떡믹스": {"봉": 500},
    "김치": {"줄": 150, "개": 100, "팩": 500}, "묵은지": {"줄": 300, "팩": 500},
    "백김치": {"줄": 300}, "총각김치": {"개": 100, "줄": 300},
    "순두부": {"봉": 350, "팩": 350, "개": 350, "모": 350},
    "두부": {"모": 300, "개": 300, "팩": 300},
    "연두부": {"개": 150, "팩": 150, "모": 150}, "도토리묵": {"모": 300},
    "청포묵": {"모": 300}, "우무": {"모": 300, "봉": 300},
}

# 이름 꼴로 잡는 묶음 (UNIT_GRAMS 에 없는 이름의 긴 꼬리) — 앞에서부터 검사한다.
FAMILY_UNITS = [
    (r"멸치|디포리|뱅어|실치|자리|잔멸치", {"마리": 5, "개": 3, "봉": 100, "팩": 60, "줌": 10, "장": 2}),
    (r"새우", {"마리": 12, "개": 12, "봉": 200, "팩": 200}),
    (r"조개|바지락|홍합|꼬막|백합|동죽|가리비", {"개": 10, "마리": 10, "봉": 300, "팩": 300}),
    (r"오징어|낙지|주꾸미|한치|문어", {"마리": 120, "개": 120, "팩": 300}),
    (r"고추", {"개": 8, "봉": 100, "팩": 100}),
    (r"버섯", {"개": 30, "봉": 150, "팩": 150}),
    (r"치즈", {"장": 20, "개": 20, "봉": 200, "팩": 200}),
    (r"소시지", {"개": 20, "봉": 500, "팩": 500}),
    (r"햄", {"개": 100, "장": 20, "줄": 20, "팩": 200}),
    (r"김치|묵은지", {"줄": 150, "개": 100, "팩": 500}),
    (r"묵$", {"모": 300}),
    (r"시금치|부추|미나리|쑥갓|열무|얼갈이|단배추|무청|냉이|달래|아욱|근대|케일",
     {"단": 500, "줄": 20, "봉": 300}),
    (r"상추|로메인|치커리|케일|깻잎", {"장": 8, "개": 300, "단": 300}),
    (r"대파|쪽파|실파|파$", {"대": 30, "줄": 30, "개": 30, "단": 500}),
    (r"사과|배|복숭아|자두|살구|감|귤|오렌지|자몽|레몬|라임|키위|망고|참외|무화과",
     {"개": 200, "알": 200}),
    (r"밥|공기", {"개": 210, "인분": 210, "공기": 210}),
    (r"떡", {"개": 30, "봉": 400, "줄": 200}),
    (r"어묵", {"개": 30, "장": 15, "봉": 300}),
    (r"면|국수", {"개": 150, "봉": 500, "팩": 500, "인분": 200}),
    (r"빵|베이글|바게트", {"개": 100, "장": 45, "쪽": 30}),
    (r"생선|회$", {"마리": 300, "개": 100, "팩": 300}),
]

# 계량표(qty.py)에 그 단위가 없을 때 쓰는 '하나당 그램' — 단위가 안 맞는데 1을 곱해
# 1g 으로 만드는 일을 막는다(마늘 2쪽=2g, 다시마 1장=1g 같은 오류).
NAME_UNIT_GRAMS = {(n, u): g for n, us in NAME_UNITS.items() for u, g in us.items()}
_FAMILY_RE = [(re.compile(p), us) for p, us in FAMILY_UNITS]


def _unit_grams(name, unit):
    """계량표 단위가 안 맞을 때 쓸 '그 단위 1개당 그램'. 없으면 None."""
    g = NAME_UNIT_GRAMS.get((name, unit))
    if g:
        return g
    for rx, us in _FAMILY_RE:
        if rx.search(name or ""):
            return us.get(unit)
    return None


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
    if unit in COUNT_GRAMS:            # 개·마리·쪽·장 … 단위가 계량표와 다르면 재료별 실제 무게
        per = _unit_grams(name, unit)
        if per is None:
            per = COUNT_GRAMS[unit]
        per = min(per, MAX_UNIT_GRAMS.get(unit, per))
        return value * per
    per = _unit_grams(name, unit)
    if per:
        return value * per
    if gu:
        return value * gu
    return value * 20
