import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, request, send_from_directory

try:
    import data_mod
except Exception:
    data_mod = None





app = Flask(__name__)

DATA_DIR = os.environ.get("DATA_DIR", ".")
CACHE = os.path.join(DATA_DIR, "live.json")
KST = timezone(timedelta(hours=9))

UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"

FOOD = [
    "치킨", "떡볶이", "마라탕", "마라", "족발", "보쌈", "보쌈", "김치찌개", "된장찌개", "제육",
    "국밥", "탕", "찌개", "라면", "쫄면", "냉면", "피자", "버거", "햄버거", "샌드위치",
    "회", "초밥", "스시", "덮밥", "돈까스", "돈가스", "커리", "파스타", "스파게티",
    "짜장", "짬뽕", "탕수육", "중국집", "만두", "순대", "김밥", "분식", "우동", "국수",
    "칼국수", "부대찌개", "곱창", "막창", "삼겹살", "고기", "샐러드", "브런치", "토스트",
    "디저트", "케이크", "빵", "커피", "아메리카노", "카페", "야식", "숙주", "찜닭",
    "닭발", "쌀뽕", "양꼬치", "케밥", "포케", "떡볶", "핫도그", "타코", "샤브",
]


def get(url, timeout=7):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def trends():
    xml = get("https://trends.google.com/trending/rss?geo=KR")
    items = re.findall(r"<item>(.*?)</item>", xml, re.S)
    out = []
    for it in items:
        t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S)
        v = re.search(r'<ht:approx_traffic>(.*?)</ht:approx_traffic>', it)
        if not t:
            continue
        name = t.group(1).strip()
        out.append({"k": name, "v": (v.group(1).strip() if v else "")})
    food = [x for x in out if any(f in x["k"] for f in FOOD)]
    return (food or out)[:6], bool(food)


def news():
    url = ("https://news.google.com/rss/search?q="
           "%EB%B0%B0%EB%8B%AC+%EC%9D%B8%EA%B8%B0+%EB%A9%94%EB%89%B4"
           "&hl=ko&gl=KR&ceid=KR:ko")
    xml = get(url)
    items = re.findall(r"<item>(.*?)</item>", xml, re.S)
    out = []
    for it in items[:14]:
        t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        s = re.search(r"<source[^>]*>(.*?)</source>", it, re.S)
        if not t:
            continue
        title = re.sub(r"&amp;", "&", t.group(1)).strip()
        title = re.sub(r"\s+-\s+[^-]+$", "", title)
        if len(title) < 8:
            continue
        out.append({
            "t": title,
            "src": (s.group(1).strip() if s else ""),
            "d": (d.group(1)[5:16] if d else ""),
        })
        if len(out) == 3:
            break
    return out


def fresh_data():
    if os.path.exists(CACHE):
        try:
            with open(CACHE, encoding="utf-8") as f:
                c = json.load(f)
            when = datetime.fromisoformat(c["at"])
            if datetime.now(KST) - when < timedelta(minutes=20):
                return c
        except Exception:
            pass

    data = {"at": datetime.now(KST).isoformat(), "date": "", "trends": [], "food": False, "news": []}
    try:
        data["trends"], data["food"] = trends()
    except Exception:
        pass
    try:
        data["news"] = news()
    except Exception:
        pass
    data["date"] = datetime.now(KST).strftime("%m/%d %H:%M")
    try:
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass
    return data


@app.get("/api/load")
def load():
    d = fresh_data()
    return jsonify(live={
        "date": d.get("date", ""),
        "food": d.get("food", False),
        "trends": d.get("trends", []),
        "news": d.get("news", []),
    })


@app.get("/api/live")
def live():
    d = fresh_data()
    return jsonify(live={
        "date": d.get("date", ""),
        "food": d.get("food", False),
        "trends": d.get("trends", []),
        "news": d.get("news", []),
    })


# ---- 요리·재료 데이터셋 (recipes/data/) ----
_DCACHE = {"at": 0.0, "menu": None, "ing": None}


def _read_json(name):
    path = os.path.join(DATA_DIR, "data", name)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# <<EMBEDDED_DATA>>
import importlib


_PART_ERR = {}


def _parts(prefix):
    """embed.py가 쪼개 둔 모듈을 모두 읽어 하나의 목록으로 만든다."""
    out = []
    try:
        names = importlib.import_module(f"data_{prefix}").PARTS
    except Exception as e:
        _PART_ERR[prefix] = f"PARTS {e!r}"
        return out
    for n in names:
        try:
            out += getattr(importlib.import_module(n), "ITEMS", [])
        except Exception as e:
            _PART_ERR[n] = repr(e)
    return out


EMBEDDED_MENU = _parts("menu")
EMBEDDED_ING = _parts("ing")
_EMBED_TOOLS = _parts("tools")
_EMBED_TOP = _parts("top")
_EMBED_CUTS = {x.get("k"): x for x in _parts("cuts") if x.get("k")}
_EMBED_SHOWS = _parts("shows")
# <</EMBEDDED_DATA>>


def dataset():
    now = datetime.now(KST).timestamp()
    if _DCACHE["menu"] is not None and now - _DCACHE["at"] < 60:
        return _DCACHE["menu"], _DCACHE["ing"]
    menu = _read_json("menu.json") or EMBEDDED_MENU
    ing = _read_json("ingredients.json") or EMBEDDED_ING
    _DCACHE.update({"at": now, "menu": menu, "ing": ing})
    return menu, ing


def _num(text):
    """'300g' -> (300, 'g'), '3kg' -> (3000, 'g'), '1큰술' -> (1, '큰술')"""
    m = re.search(r"([\d.]+)\s*(kg|g|ml|l|L|개|구|모|큰술|작은술|스쿱|단|회|장|팩|봉)", str(text or ""))
    if not m:
        return None
    v = float(m.group(1))
    u = m.group(2)
    if u in ("kg", "l", "L"):
        return v * 1000, ("g" if u == "kg" else "ml")
    return v, u


def item_cost(it):
    if it.get("cost") is not None:
        return it["cost"]
    u, p = _num(it.get("use")), _num(it.get("pack"))
    price = it.get("price") or 0
    if u and p and u[1] == p[1] and p[0] > 0 and price:
        return int(round(price * u[0] / p[0] / 10.0) * 10)
    return price


def dish_summary(d):
    items = d.get("items") or []
    total = sum(item_cost(i) for i in items)
    serv = d.get("servings") or 2
    return {
        "k": d.get("k"),
        "name": d.get("name"),
        "cuisine": d.get("cuisine", ""),
        "main": d.get("main", []),
        "servings": serv,
        "has_items": bool(items),
        "total": total,
        "per": int(round(total / serv / 10.0) * 10) if total else 0,
        "steps": len(d.get("steps") or []),
    }


SYNONYM = {
    "뼈다귀탕": ["감자탕", "뼈다귀해장국"], "뼈다귀탕": ["감자탕", "뼈다귀해장국"],
    "뼈해장국": ["감자탕", "뼈다귀해장국"], "돼지국밥": ["돼지국밥", "국밥"],
    "닭볶음탕": ["닭볶음탕", "닭도리탕"], "닭도리탕": ["닭볶음탕"],
    "라면": ["라면", "라멘"], "떡볶기": ["떡볶이"], "짜장면": ["짜장면", "자장면"],
    "칼국수": ["칼국수"], "순두부": ["순두부찌개", "순두부"], "김치찌게": ["김치찌개"],
    "된장찌게": ["된장찌개"], "제육": ["제육볶음"], "탕수육": ["탕수육"],
}


def _norm(x):
    return str(x or "").strip().lower().replace(" ", "")


@app.get("/api/search")
def api_search():
    q_raw = (request.args.get("q") or "").strip()
    if not q_raw:
        return jsonify(results=[], total=0)
    q = _norm(q_raw)
    menu, ing = dataset()
    alias = {}
    for g in ing:
        name = g.get("n", "")
        for a in [name] + (g.get("alias") or []):
            if a:
                alias[_norm(a)] = _norm(name)
    targets = {q, alias.get(q, q)}
    for t in list(targets):
        for k2, v2 in SYNONYM.items():
            if _norm(k2) in t or t in _norm(k2):
                targets.add(_norm(k2))
                targets.update(_norm(x) for x in v2)
    scored = []
    for d in menu:
        name = _norm(d.get("name"))
        main = [_norm(m) for m in (d.get("main") or [])]
        ings = [_norm(x) for x in (d.get("ing") or [])]
        steps = _norm(" ".join(str(x) for x in (d.get("steps") or [])))
        best = None
        for t in targets:
            if not t:
                continue
            if t == name or t in name or name in t:
                best = 0 if best is None else min(best, 0)
            elif any(t in m for m in main):
                best = 1 if best is None else min(best, 1)
            elif any(t in m for m in ings):
                best = 2 if best is None else min(best, 2)
            elif t in steps:
                best = 3 if best is None else min(best, 3)
        if best is not None:
            scored.append((best, d))
    scored.sort(key=lambda x: (x[0], not (x[1].get("items") or []), x[1].get("name", "")))
    keep = scored
    if scored:
        lo = scored[0][0]
        keep = [x for x in scored if x[0] <= lo + 1][:40]
    out = []
    for sc, d in keep:
        row = dish_summary(d)
        row["match"] = sc
        out.append(row)
    return jsonify(results=out, total=len(keep), q=q_raw)




_INGCACHE = {"at": 0.0, "list": None}


def _ing_index():
    """재료 이름·별칭을 긴 것부터 정렬한 목록 (부분일치 오인 방지)."""
    now = datetime.now(KST).timestamp()
    if _INGCACHE["list"] is not None and now - _INGCACHE["at"] < 60:
        return _INGCACHE["list"]
    _, ing = dataset()
    pairs = []
    for g in ing:
        n = str(g.get("n") or "").strip()
        if not n:
            continue
        for a in [n] + [str(x).strip() for x in (g.get("alias") or []) if str(x).strip()]:
            pairs.append((a, n))
    pairs.sort(key=lambda x: -len(x[0]))
    _INGCACHE.update({"at": now, "list": pairs})
    return pairs


def infer_ing(d, limit=12):
    """조리 순서·주재료 글에서 실제로 언급된 재료를 뽑는다 (재료 태깅이 없을 때)."""
    text = " ".join(str(x) for x in (d.get("steps") or []))
    text += " " + " ".join(str(x) for x in (d.get("main") or []))
    text += " " + str(d.get("name") or "")
    got, seen = [], set()
    for alias, name in _ing_index():   # 긴 이름부터
        if name in seen:
            continue
        if len(alias) < 2 or alias not in text:
            continue
        seen.add(name)
        got.append(name)
        # 이미 잡은 이름의 글자는 지워, '돼지 등뼈'가 있으면 '돼지고기'가 또 잡히지 않게
        text = text.replace(alias, " " * len(alias))
        if len(got) >= limit:
            break
    generic = {"돼지고기", "쇠고기", "소고기", "닭고기", "생선", "해물", "야채", "채소"}
    if any(g in seen and g not in generic for g in list(seen)):
        got = [g for g in got if g not in generic]
    return got


@app.get("/api/dish")
def api_dish():
    k = (request.args.get("k") or "").strip()
    menu, _ = dataset()
    for d in menu:
        if str(d.get("k")) == k:
            s = dish_summary(d)
            s.update({
                "servings": d.get("servings") or 2,
                "deliv": d.get("deliv") or [8000, 12000],
                "fee": d.get("fee", 3000),
                "items": d.get("items") or _ing_items(d),
                "ing": d.get("ing") or infer_ing(d),
                "steps": d.get("steps") or [],
                "tip": d.get("tip", ""),
                "est": d.get("est", 0),
            })
            s.pop("has_items", None)
            return jsonify(dish=s)
    return jsonify(dish=None), 404


PANTRY = {"소금", "설탕", "후추", "식용유", "올리브오일", "간장", "물", "참기름", "다진마늘",
          "마늘", "대파", "고춧가루", "고추장", "된장", "맛술", "전분", "버터", "우유"}


_BRAND = re.compile(r"\[[^\]]*\]|\([^\)]*\)")


def _key(n):
    """상품명에서 브랜드·규격을 걷어낸 재료 키."""
    t = str(n or "")
    t = _BRAND.sub(" ", t)
    t = re.sub(r"\d+(\.\d+)?\s*(kg|g|ml|l|L|개|입|구|팩|봉|매|장|미)", " ", t)
    t = re.sub(r"[^0-9A-Za-z가-힣\s]", " ", t)
    return " ".join(t.split()).lower()


def _names(d):
    out = []
    for i in (d.get("items") or []):
        out.append(_key(i.get("n")))
    for n in (d.get("ing") or []):
        out.append(_key(n))
    return [x for x in out if x]


def _price_book():
    """재료 단가표(prices.json). 배포본에서는 임베딩 모듈을 쓴다."""
    if _DCACHE.get("prices") is not None:
        return _DCACHE["prices"]
    data = _read_json("prices.json")
    if not data:
        try:
            data = {x.get("n"): x for x in _parts("prices") if x.get("n")}
        except Exception:
            data = {}
    data = data or {}
    _DCACHE["prices"] = data
    return data


def _use_grams(d, name):
    """조리 순서·재료표에서 그 재료의 사용량을 g(또는 단위값)로 찾는다."""
    key = _key(name)
    for it in (d.get("items") or []):
        if _key(it.get("n")) == key and it.get("use"):
            v = _num(it["use"])
            if v:
                return v
    text = " ".join(str(x) for x in (d.get("steps") or []))
    m = re.search(re.escape(name) + r"\s*([\d.]+)\s*(kg|g|ml|L|개|대|큰술|작은술|쪽|알|장|모|컵)", text)
    if m:
        v, u = float(m.group(1)), m.group(2)
        return (v * 1000 if u in ("kg", "L") else v, u)
    return None


def _ing_items(d):
    """가격표(items)가 없는 요리도 감자탕과 같은 모양으로 보여 준다.
    재료 사전(고르기·손질·보관) + 단가표(규격·가격) + 조리 순서의 사용량을 합쳐
    재료마다 사용량·숟가락 계량·예상 금액·쿠팡 링크를 만든다."""
    menu, ing = dataset()
    idx = {str(g.get("n") or "").strip().lower(): g for g in ing if g.get("n")}
    book = _price_book()
    out = []
    for nm in (d.get("ing") or []):
        g = idx.get(str(nm).strip().lower(), {})
        row = {
            "n": nm,
            "use": _amount_text(d, nm),
            "est": True,
            "url": g.get("cp") or "",
            "pick": g.get("pick", ""),
            "prep": g.get("prep", ""),
            "keep": g.get("keep", ""),
            "sub": g.get("sub", []),
        }
        p = book.get(nm) or book.get(str(nm).strip())
        if p:
            row.update({
                "pack": p.get("pack") or "",
                "price": p.get("price"),
                "prod": p.get("prod") or nm,
                "url": p.get("url") or row["url"],
            })
            use = _use_grams(d, nm)
            pack_g = p.get("pack_g") or 0
            if use and isinstance(use, tuple) and p.get("price") and pack_g:
                v, u = use
                gg = v * 1000 if u in ("kg", "L") else v
                if u in ("g", "kg", "ml", "L"):
                    row["cost"] = int(round(p["price"] * min(gg, pack_g) / pack_g / 10) * 10)
                    row["ratio"] = round(min(gg, pack_g) / pack_g, 3)
        out.append(row)
    return out


def _amount_text(d, name):
    """그 요리에서 그 재료의 사용량을 찾아 숟가락 병기까지 붙여 돌려준다."""
    key = _key(name)
    for it in (d.get("items") or []):
        if _key(it.get("n")) == key and it.get("use"):
            u = str(it["use"])
            try:
                import spoons
                if "큰술" not in u and "작은술" not in u:
                    return spoons.add_spoons(f"{name} {u}").replace(name + " ", "", 1)
            except Exception:
                pass
            return u
    text = " ".join(str(x) for x in (d.get("steps") or []))
    m = re.search(re.escape(name) + r"\s*(\d+(?:\.\d+)?\s*(?:g|그램|ml|개|대|큰술|작은술|쪽|알|장|모|컵))", text)
    if m:
        amt = m.group(1)
        try:
            import spoons
            if "g" in amt and "큰술" not in amt and "작은술" not in amt:
                sp = spoons.grams_to_spoon(name, float(re.match(r"[\d.]+", amt).group(0)))
                return amt + "(" + sp + ")" if sp else amt
        except Exception:
            pass
        return amt
    return ""


@app.get("/api/reuse")
def api_reuse():
    """이 요리를 하고 남은 재료로, 하나만 더 사서 만들 수 있는 요리를 찾는다.

    기준: 재료가 실제로 겹칠 것(3개 이상, 필요 재료의 60% 이상),
    새로 사야 할 것이 1~2개, 주재료(main)를 공유할 것.
    """
    k = (request.args.get("k") or "").strip()
    menu, _ = dataset()
    base = next((d for d in menu if str(d.get("k")) == k), None)
    if not base:
        return jsonify(suggestions=[])
    have = set(_names(base))
    if not have:
        return jsonify(suggestions=[])
    base_main = {_key(x) for x in (base.get("main") or [])}
    out = []
    for d in menu:
        if d is base:
            continue
        need_list = _names(d)
        need = set(need_list)
        if len(need) < 3:
            continue
        shared, matched = set(), {}
        for x in need:
            for y in have:
                if x == y or (len(x) > 1 and len(y) > 1 and (x in y or y in x)):
                    shared.add(x)
                    matched[x] = y
                    break
        extra = {x for x in need - shared if x not in PANTRY}
        if not (1 <= len(extra) <= 2):
            continue
        if len(shared) < 3 or len(shared) / len(need) < 0.4:
            continue
        d_main = {_key(x) for x in (d.get("main") or [])}
        overlap_main = any(a == b or (a and b and (a in b or b in a))
                           for a in base_main for b in d_main)
        nonpantry = [x for x in shared if x not in PANTRY]
        if not overlap_main and len(nonpantry) < 3:
            continue
        prices = []
        for it in (d.get("items") or []):
            nm = str(it.get("n") or "").strip().lower()
            if nm in extra:
                prices.append({
                    "name": it.get("n"),
                    "price": it.get("price"),
                    "src": it.get("src") or "coupang",
                    "url": it.get("url") or (
                        "https://www.coupang.com/np/search?q=" +
                        __import__("urllib.parse", fromlist=["quote"]).quote(it.get("prod") or it.get("n") or "")),
                    "search": "https://www.coupang.com/np/search?q=" +
                              __import__("urllib.parse", fromlist=["quote"]).quote(it.get("prod") or it.get("n") or ""),
                })
        for nm in extra:
            if nm not in {str(p["name"]).strip().lower() for p in prices}:
                q = __import__("urllib.parse", fromlist=["quote"]).quote(nm)
                prices.append({"name": nm, "price": None, "src": "coupang",
                               "use": _amount_text(d, nm),
                               "url": "https://www.coupang.com/np/search?q=" + q,
                               "search": "https://www.coupang.com/np/search?q=" + q})
        summ = dish_summary(d)
        out.append({"k": d.get("k"), "name": d.get("name"), "cuisine": d.get("cuisine", ""),
                    "per": summ["per"], "extra": prices, "shared": len(shared),
                    "shared_names": [n for n in need_list if n in shared],
                    "shared_pantry": [n for n in need_list if n in shared and n in PANTRY]})
    out.sort(key=lambda x: (len(x["extra"]), -x["shared"], x["per"] or 999999))
    return jsonify(suggestions=out[:8])


@app.get("/api/shows")
def api_shows():
    """방송·유튜브 100만+ 조회 요리 (recipes/data/shows.json), 높은 조회수 순."""
    q = _norm(request.args.get("q") or "")
    dish = _norm(request.args.get("dish") or "")
    rows = _read_json("shows.json") or _EMBED_SHOWS
    if not isinstance(rows, list):
        return jsonify(shows=[])
    out = []
    for r in rows:
        rn = _norm(r.get("dish") or r.get("name") or "")
        hay = _norm(" ".join([
            str(r.get("name") or ""), str(r.get("dish") or ""),
            str(r.get("show") or ""), str(r.get("chef") or ""),
            " ".join(r.get("keywords") or [])
        ]))
        if dish:
            if dish == rn or dish in rn or rn in dish:
                out.append(r)
        elif q:
            if q in hay:
                out.append(r)
        else:
            out.append(r)
    out.sort(key=lambda x: -((x.get("video") or {}).get("views") or 0))
    return jsonify(shows=out[:12])


@app.get("/api/cuts")
def api_cuts():
    """요리별 고기 부위 추천 (recipes/data/cuts.json)."""
    k = (request.args.get("k") or "").strip()
    rows = _read_json("cuts.json") or _EMBED_CUTS
    if isinstance(rows, dict):
        return jsonify(cut=rows.get(k))
    if isinstance(rows, list):
        for r in rows:
            if str(r.get("k")) == k:
                return jsonify(cut=r)
    return jsonify(cut=None)


@app.get("/api/_parts")
def api_parts():
    return jsonify(menu=len(EMBEDDED_MENU), ing=len(EMBEDDED_ING),
                   tools=len(_EMBED_TOOLS), top=len(_EMBED_TOP), err=_PART_ERR)


@app.get("/api/tools_top")
def api_tools_top():
    """효율·범용 추천 조리도구 순위(recipes/data/tools_top.json)."""
    rows = _read_json("tools_top.json") or _EMBED_TOP
    return jsonify(tools=rows if isinstance(rows, list) else [])


@app.get("/api/tools")
def api_tools():
    """요리별 조리도구 (recipes/data/tools.json)."""
    k = (request.args.get("k") or "").strip()
    rows = _read_json("tools.json") or _EMBED_TOOLS
    if not isinstance(rows, list):
        return jsonify(tools=[])
    for r in rows:
        if str(r.get("k")) == k:
            return jsonify(tools=r.get("tools") or [])
    return jsonify(tools=[])


@app.get("/manifest.webmanifest")
def web_manifest():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "manifest.webmanifest", mimetype="application/manifest+json")

@app.get("/icon.svg")
def web_icon():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "icon.svg", mimetype="image/svg+xml")


@app.get("/")
def web_index():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "index.html")
