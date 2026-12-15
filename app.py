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
HOMELIFE_CACHE = os.path.join(DATA_DIR, "homelife.json")
LIVE_PRICES = os.path.join(DATA_DIR, "data", "live_prices.json")
KST = timezone(timedelta(hours=9))

LPTAG = "AF0945470"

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


# ── 오늘 가격(식비세이버 수집분) ────────────────────────────────
_LIVE = {"at": 0.0, "data": None}


def live_prices():
    now = datetime.now(KST).timestamp()
    if _LIVE["data"] is not None and now - _LIVE["at"] < 300:
        return _LIVE["data"]
    data = _read_json("live_prices.json") or {}
    items = dict(data.get("items") or {})
    # 쿠팡파트너스 오픈API 키가 있으면 그 값이 우선(키 없으면 파일이 비어 있어 그대로)
    try:
        import coupang_api
        if coupang_api.enabled():
            api = coupang_api.load().get("items") or {}
            items.update({k: v for k, v in api.items() if v.get("price")})
    except Exception:
        pass
    _LIVE["data"] = items
    _LIVE["at"] = now
    return items


def apply_live(items):
    """재료별 오늘 가격이 있으면 갈아 끼우고 금액을 다시 계산한다."""
    live = live_prices()
    out = []
    for it in items or []:
        row = dict(it)
        v = live.get(row.get("n"))
        if v and v.get("price") and v.get("pack_g"):
            g = row.get("gu") or 0
            try:
                g = float(g)
            except Exception:
                g = 0
            price, pg = v["price"], v["pack_g"]
            row.update({"price": price, "pack": v.get("pack"), "pack_g": pg,
                        "prod": v.get("prod") or row.get("prod"),
                        "url": v.get("url") or row.get("url"),
                        "checked": v.get("checked"), "leftover_uses": v.get("leftover_uses"),
                        "img": v.get("img") or row.get("img") or "",
                        "cands": v.get("cands") or row.get("cands") or [],
                        "src": "live", "live": True})
            if g:
                cost = int(round(price * g / pg / 10.0) * 10)
                row["cost"] = max(10, min(cost, price))
        elif row.get("price"):
            row.setdefault("src", "ref")
        out.append(row)
    return out


# ── 없는 요리는 그 자리에서 만든다 (온디맨드) ──────────────────
GEN_PATH = os.path.join(DATA_DIR, "data", "generated.json")
_GEN = {"at": 0.0, "data": None}


def generated():
    now = datetime.now(KST).timestamp()
    if _GEN["data"] is not None and now - _GEN["at"] < 60:
        return _GEN["data"]
    data = _read_json("generated.json") or {}
    _GEN["data"] = data.get("dishes", data if isinstance(data, dict) else {})
    _GEN["at"] = now
    return _GEN["data"]


def save_generated(k, dish):
    data = _read_json("generated.json") or {"dishes": {}}
    data.setdefault("dishes", {})[k] = dish
    data["at"] = datetime.now(KST).isoformat()
    try:
        with open(GEN_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        _GEN["data"] = data["dishes"]
        _GEN["at"] = datetime.now(KST).timestamp()
        _DCACHE["menu"] = None
        try:
            _MAINIDX["idx"] = None
        except Exception:
            pass
    except Exception:
        pass


def build_from_recipe(name, q=None):
    """만개의레시피에서 그 요리를 찾아 items/steps 를 만든다. 못 찾으면 None."""
    try:
        import build_items as bi
        import recipe_sources as rs
        import collect_recipes as cr
    except Exception:
        return None
    try:
        menu = [{"name": name, "k": _slug(name), "main": [], "ing": [],
                 "cuisine": "", "servings": 2, "steps": [], "tip": ""}]
        srcs = cr.collect_dish(menu[0], delay=0.6, want=2)
        if not srcs:
            return None
        qq = re.sub(r"\s+", "", name)
        strong = [x for x in srcs if qq and qq in re.sub(r"\s+", "", x.get("title") or "")]
        if strong:
            srcs = strong
        else:
            return None
        ing_rows = _read_json("ingredients.json") or []
        cat = {g["n"]: g.get("cat") for g in ing_rows}
        names = rs.Names(ing_rows)
        book = _read_json("prices.json") or {}
        items, seen = [], set()
        for s in srcs:
            for line in s["ing"]:
                cn = names.match(line, [])
                if not cn or cn in seen:
                    continue
                amt = rs.parse_amount(line)
                if not amt:
                    q0 = bi.Q.get(cn)
                    if not q0:
                        continue
                    amt = (q0[2] or q0[1], q0[0])
                seen.add(cn)
                v, u = bi.nice(amt[0], amt[1]), amt[1]
                g = rs.grams_of(cn, v, u, bi.Q)
                pr = bi.price_of(cn, g, book)
                row = {"n": cn, "use": bi.fmt_use(v, u), "gu": round(g, 1),
                       "cost": pr["cost"], "price": pr["price"], "pack": pr["pack"],
                       "pack_g": pr["pack_g"], "prod": pr["prod"], "url": pr["url"],
                       "src": "ref" if pr["price"] else None}
                if row["cost"] is None:
                    row.pop("cost")
                items.append(row)
        if not items:
            return None
        dish = {
            "k": _slug(name), "name": name, "cuisine": "", "servings": 2,
            "main": [i["n"] for i in items[:2]], "ing": [i["n"] for i in items],
            "items": items, "steps": bi.clean_steps(srcs[0].get("steps") or [], 8) or [name + " 조리법을 정리 중입니다."],
            "tip": "", "deliv": [8000, 12000], "fee": 3000, "est": 1,
            "ref": [{"s": x.get("site"), "t": (x.get("title") or "")[:60], "u": x.get("url"),
                     "r": x.get("reviews") or 0} for x in srcs[:2]],
            "tools": [], "generated": True,
        }
        _img = srcs[0].get("image") or ""
        if _img:
            dish["image"] = _img
            dish["image_t"] = _thumb(_img)
            dish["image_from"] = {"site": srcs[0].get("site") or "만개의레시피",
                                  "title": srcs[0].get("title") or "",
                                  "url": srcs[0].get("url") or ""}
        dish["items"] = apply_live(dish["items"])
        return dish
    except Exception:
        return None


def _slug(text):
    t = re.sub(r"[^0-9A-Za-z가-힣]+", "", str(text or ""))
    return ("gen_" + (t[:20] or "dish"))


# ── 집밥 소식 (집에서 해 먹으며 아낀·즐긴 이야기) ────────────────
HOME_QUERIES = [
    "집밥 식비 절약", "자취 요리 시작", "집에서 해먹기 절약", "요리 초보 도전",
    "레시피 유행", "1인 가구 식비 절약", "엄마 집밥 이야기", "요리학원 수강생",
]
BAD_WORDS = ["배달앱", "할인", "쿠폰", "프로모션", "출시", "연예", "열애", "결혼", "이혼", "경기",
             "골프", "야구", "축구", "배구", "올림픽", "아이돌", "드라마", "시청률", "주가", "상장",
             "부동산", "정치", "선거", "사고", "화재", "사망", "구속", "광고", "협찬"]
GOOD_WORDS = ["집밥", "해먹", "요리", "레시피", "식비", "장보기", "반찬", "자취", "살림", "주부",
              "엄마", "아빠", "부부", "가족", "보람", "행복", "아꼈", "절약", "도전", "배우"]


def homelife(force=False):
    path = HOMELIFE_CACHE
    try:
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
        when = datetime.fromisoformat(c["at"])
        if not force and datetime.now(KST) - when < timedelta(hours=6):
            return c
    except Exception:
        pass
    items, seen = [], set()
    for q in HOME_QUERIES:
        try:
            url = ("https://news.google.com/rss/search?q="
                   + __import__("urllib.parse", fromlist=["quote"]).quote(q)
                   + "&hl=ko&gl=KR&ceid=KR:ko")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                xml = r.read().decode("utf-8", "ignore")
        except Exception:
            continue
        for it in re.findall(r"<item>(.*?)</item>", xml, re.S)[:12]:
            t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S)
            lk = re.search(r"<link>(.*?)</link>", it, re.S)
            d = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
            src = re.search(r'<source[^>]*>(.*?)</source>', it, re.S)
            if not (t and lk):
                continue
            title = re.sub(r"&amp;", "&", t.group(1)).strip()
            title = re.sub(r"\s+-\s+[^-]+$", "", title)
            if len(title) < 10 or title in seen:
                continue
            if any(w in title for w in BAD_WORDS):
                continue
            if not any(w in title for w in GOOD_WORDS):
                continue
            seen.add(title)
            items.append({"t": title, "u": lk.group(1).strip(),
                          "s": (src.group(1).strip() if src else ""),
                          "d": (d.group(1)[5:16] if d else "")})
    items.sort(key=lambda x: x.get("d") or "", reverse=True)
    data = {"at": datetime.now(KST).isoformat(), "items": items[:6]}
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass
    return data


@app.get("/api/homelife")
def api_homelife():
    return jsonify(homelife())


def dataset():
    now = datetime.now(KST).timestamp()
    if _DCACHE["menu"] is not None and now - _DCACHE["at"] < 60:
        return _DCACHE["menu"], _DCACHE["ing"]
    menu = _read_json("menu.json") or EMBEDDED_MENU
    gen = generated()
    if gen:
        have = {str(d.get("k")) for d in menu}
        menu = list(menu) + [d for k, d in gen.items() if k not in have]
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


def _thumb(url, size="m"):
    """만개의레시피 사진 주소의 작은 판(_m 300x300). 없으면 원본."""
    u = str(url or "")
    if not re.search(r"/cache/recipe/", u):
        return u
    return re.sub(r"(_[fms])?\.(jpg|jpeg|png)$", "_" + size + r".\2", u)


_SHOWROWS = {"at": 0.0, "rows": None}


def show_rows():
    """유튜브 100만+ 영상 목록. 확장본(shows_expanded.json, 705건)을 먼저 읽고,
    없으면 기존 shows.json(201건) → 임베딩 순으로 내려간다."""
    now = datetime.now(KST).timestamp()
    if _SHOWROWS["rows"] is not None and now - _SHOWROWS["at"] < 3600:
        return _SHOWROWS["rows"]
    rows = _read_json("shows_expanded.json")
    if not isinstance(rows, list) or len(rows) < 100:
        rows = _read_json("shows.json")
    if not isinstance(rows, list) or not rows:
        rows = _EMBED_SHOWS
    rows = rows if isinstance(rows, list) else []
    _SHOWROWS.update({"rows": rows, "at": now})
    return rows


_SHOWIDX = {"at": 0.0, "map": None}


def show_index():
    """요리 이름 → 가장 많이 본 유튜브 영상(조회수·채널·주소). 없으면 비운다."""
    now = datetime.now(KST).timestamp()
    if _SHOWIDX["map"] is not None and now - _SHOWIDX["at"] < 3600:
        return _SHOWIDX["map"]
    rows = show_rows()
    m = {}
    for r in rows if isinstance(rows, list) else []:
        v = r.get("video") or {}
        views = v.get("views") or 0
        for key in {_norm(r.get("dish") or ""), _norm(r.get("name") or "")}:
            if not key:
                continue
            cur = m.get(key)
            if not cur or (cur.get("views") or 0) < views:
                m[key] = {"views": views, "channel": v.get("channel") or "",
                          "title": v.get("title") or "", "url": v.get("url") or ""}
    _SHOWIDX.update({"map": m, "at": now})
    return m


def show_of(d):
    m = show_index()
    for key in (_norm(d.get("name") or ""),):
        if key and key in m:
            return m[key]
    return None


def show_stats():
    """화면에 그대로 쓰는 숫자 — 실제로 영상이 붙은 요리 수까지 세어서 내려 준다.

    요리 수는 검색 때 그 자리에서 만든 요리(generated)를 빼고, 미리 정리해 둔
    요리 목록만 센다(홈 안내문과 같은 기준).
    """
    rows = show_rows()
    idx = show_index()
    menu, _ = dataset()
    book = [d for d in menu if not d.get("generated")]
    covered = sum(1 for d in book if _norm(d.get("name") or "") in idx)
    views = 0
    for r in rows:
        v = (r.get("video") or {}).get("views") or 0
        try:
            views += int(v)
        except Exception:
            pass
    return {"videos": len(rows), "dishes": covered, "menu": len(book), "views": views}


# ── 실시간 음식 검색 순위 ──────────────────────────────────────
TREND_SEED = ["김치찌개", "제육볶음", "된장찌개", "미역국", "닭갈비",
              "계란말이", "알리오올리오", "떡볶이", "순두부찌개", "볶음밥"]
TREND_WINDOW = 6 * 3600          # 6시간마다 집계를 새로 시작한다
_TREND = {"at": 0.0, "hits": {}}


def _trend_ready():
    now = datetime.now(KST).timestamp()
    if now - _TREND["at"] > TREND_WINDOW:
        _TREND["hits"] = {}
        _TREND["at"] = now
    return _TREND["hits"]


def trend_hit(name, weight=1):
    """검색·상세 열람을 그 자리에서 세어 둔다(서버 메모리, 6시간 창)."""
    key = _squash(name)
    if not key:
        return
    hits = _trend_ready()
    hits[key] = hits.get(key, 0) + weight


def trending(limit=10):
    """기본 인기 10개 + 실시간 검색·열람 집계 → 상위 10개."""
    hits = _trend_ready()
    menu, _ = dataset()
    by_name = {}
    for d in menu:
        by_name.setdefault(_squash(d.get("name") or ""), d)
    base = {}
    for i, nm in enumerate(TREND_SEED):
        base[_squash(nm)] = (len(TREND_SEED) - i) * 5      # 50 ~ 5
    keys = list(base)
    for key in hits:
        if key not in base:
            keys.append(key)
    rows, seen = [], set()
    for key in keys:
        d = by_name.get(key)
        if not d or d.get("k") in seen:
            continue
        seen.add(d.get("k"))
        n = hits.get(key, 0)
        items = apply_live(d.get("items") or [])
        total = sum(item_cost(x) for x in items)
        serv = d.get("servings") or 2
        rows.append({
            "k": d.get("k"), "name": d.get("name"),
            "per": int(round(total / serv / 10.0) * 10) if total else 0,
            "image_t": d.get("image_t") or _thumb(d.get("image") or ""),
            "hits": n, "score": n * 100 + base.get(key, 0),
            "live": n > 0,
        })
    rows.sort(key=lambda r: (-r["score"], r["name"] or ""))
    out = rows[:limit]
    for i, r in enumerate(out):
        r["rank"] = i + 1
    return out


def dish_summary(d):
    items = apply_live(d.get("items") or [])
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
        "tools": len(d.get("tools") or []),
        "ref": (d.get("ref") or [{}])[0].get("s") if d.get("ref") else "",
        "image": d.get("image") or "",
        "image_t": d.get("image_t") or _thumb(d.get("image") or ""),
        "video": show_of(d),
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


_MAINIDX = {"at": 0.0, "idx": None}


def _squash(t):
    return re.sub(r"[\s·,\.\-_\(\)\[\]\'\"!?~]+", "", str(t or "")).lower()


def main_index():
    """재료 → 그 재료가 주재료(main[])인 요리 목록 역인덱스."""
    now = datetime.now(KST).timestamp()
    if _MAINIDX["idx"] is not None and now - _MAINIDX["at"] < 120:
        return _MAINIDX["idx"]
    menu, _ = dataset()
    idx = {}
    for d in menu:
        for m in (d.get("main") or []):
            key = _squash(m)
            if key:
                idx.setdefault(key, []).append(d)
    _MAINIDX.update({"idx": idx, "at": now})
    return idx


@app.get("/api/search")
def api_search():
    q_raw = (request.args.get("q") or "").strip()
    if not q_raw:
        return jsonify(results=[], total=0, suggestions=[])
    q = _squash(q_raw)
    menu, ing = dataset()

    # 재료 이름으로 들어온 질의인가?
    ing_names = set()
    for g in ing:
        for a in [g.get("n")] + list(g.get("alias") or []):
            if a:
                ing_names.add(_squash(a))
    is_ing = q in ing_names

    # 1) 이름·별칭 매칭 (재료 질의일 때는 주재료 매칭을 먼저 본다)
    hits = []
    for d in menu:
        names = [d.get("name")] + list(d.get("alias") or [])
        for nm in names:
            sn = _squash(nm)
            if not sn:
                continue
            if sn == q:
                hits.append((0, d))
                break
            if q in sn or sn in q:
                hits.append((1, d))
                break
    if hits and not is_ing:
        hits.sort(key=lambda x: (x[0], not (x[1].get("items") or []), len(x[1].get("name") or "")))
        out = []
        for sc, d in hits[:40]:
            row = dish_summary(d)
            row["match"] = "이름"
            out.append(row)
        if out:
            trend_hit(out[0]["name"])
        return jsonify(results=out, total=len(out), q=q_raw, mode="name")

    # 2) 주재료 매칭 (그 재료가 main 인 요리)
    idx = main_index()
    keys = [k for k in idx if k == q]
    if not keys and is_ing and len(q) <= 6:
        keys = [k for k in idx if q in k or k in q]
    if keys:
        matched = []
        for k in keys:
            matched += [(k, d) for d in idx[k]]

        def _rank(x):
            """조회수 높은 영상이 붙은 요리 → 재료 값이 있는 요리 → 이름 순."""
            d = x[1]
            v = (show_of(d) or {}).get("views") or 0
            return (-v, not (d.get("items") or []), len(x[0]), d.get("name") or "")

        matched.sort(key=_rank)
        out, seen = [], set()
        for k, d in matched:
            if d.get("k") in seen:
                continue
            seen.add(d.get("k"))
            row = dish_summary(d)
            row["match"] = "주재료"
            row["why"] = k
            out.append(row)
        main_total = len(out)
        # 이름만 비슷한 요리는 뒤에 붙인다
        hits.sort(key=lambda x: (x[0], len(x[1].get("name") or "")))
        for sc, d in hits:
            if d.get("k") in seen:
                continue
            seen.add(d.get("k"))
            row = dish_summary(d)
            row["match"] = "이름"
            out.append(row)
        return jsonify(results=out[:40], total=len(out), main_total=main_total,
                       q=q_raw, mode="main")

    # 2-2) 재료인데 주재료 요리가 없으면, 그 재료가 들어가는 요리를 보여 준다(빈 화면 방지)
    if is_ing:
        out = []
        for d in menu:
            if any(q in _squash(x) or _squash(x) in q for x in (d.get("ing") or [])):
                row = dish_summary(d)
                row["match"] = "부재료"
                out.append(row)
        out.sort(key=lambda r: r.get("per") or 99999)
        if out:
            return jsonify(results=out[:40], total=len(out), q=q_raw, mode="sub",
                           note="이 재료가 주재료인 요리는 없고, 이런 요리에 들어갑니다.")

    # 3) 비슷한 이름 제안
    def sim(a, b):
        if not a or not b:
            return 0.0
        sa, sb = set(a), set(b)
        return len(sa & sb) / float(len(sa | sb))
    cand = sorted(menu, key=lambda d: -sim(q, _squash(d.get("name"))))[:8]
    sugg = [{"k": d.get("k"), "name": d.get("name"), "score": round(sim(q, _squash(d.get("name"))), 2)}
            for d in cand[:6]]

    # 4) 온디맨드 생성: 실제 레시피 출처로 그 자리에서 만든다 (타이핑 중 gen=0 요청은 제외)
    allow_gen = request.args.get("gen", "1") != "0"
    if allow_gen and len(q) >= 2:
        dish = build_from_recipe(q_raw)
        if dish:
            save_generated(dish["k"], dish)
            _MAINIDX["idx"] = None
            trend_hit(dish["name"])
            row = dish_summary(dish)
            row["match"] = "새로 만듦"
            return jsonify(results=[row], total=1, q=q_raw, mode="generated",
                           suggestions=sugg, generated=dish["name"])
    return jsonify(results=[], total=0, q=q_raw, mode="none", suggestions=sugg)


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
            trend_hit(d.get("name"), 2)
            s = dish_summary(d)
            s.update({
                "ref": d.get("ref") or [],
                "tools": _tools_out(d.get("tools") or []),
                "generated": bool(d.get("generated")),
                "servings": d.get("servings") or 2,
                "deliv": d.get("deliv") or [8000, 12000],
                "fee": d.get("fee", 3000),
                "items": apply_live(d.get("items") or _ing_items(d)),
                "ing": d.get("ing") or infer_ing(d),
                "steps": d.get("steps") or [],
                "tip": d.get("tip", ""),
                "image": d.get("image") or "",
                "image_t": d.get("image_t") or _thumb(d.get("image") or ""),
                "image_from": d.get("image_from") or {},
                "video": show_of(d),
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
                "img": p.get("img") or "",
                "cands": p.get("cands") or [],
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
                    "shared_names": list(dict.fromkeys([n for n in need_list if n in shared])),
                    "shared_pantry": [n for n in need_list if n in shared and n in PANTRY]})
    out.sort(key=lambda x: (len(x["extra"]), -x["shared"], x["per"] or 999999))
    return jsonify(suggestions=out[:8])


@app.get("/api/shows")
def api_shows():
    """방송·유튜브 100만+ 조회 요리 (recipes/data/shows.json), 높은 조회수 순."""
    q = _norm(request.args.get("q") or "")
    dish = _norm(request.args.get("dish") or "")
    rows = show_rows()
    if not isinstance(rows, list):
        return jsonify(shows=[])
    out, loose = [], []
    for r in rows:
        rn = _norm(r.get("dish") or r.get("name") or "")
        hay = _norm(" ".join([
            str(r.get("name") or ""), str(r.get("dish") or ""),
            str(r.get("show") or ""), str(r.get("chef") or ""),
            " ".join(r.get("keywords") or [])
        ]))
        if dish:
            # 요리 이름이 똑같은 영상만 먼저. 없을 때만 비슷한 이름까지 보여 준다
            # (김치찌개 화면에 '김치' 영상이 섞이지 않게)
            if dish == rn:
                out.append(r)
            elif dish in rn or rn in dish:
                loose.append(r)
        elif q:
            if q in hay:
                out.append(r)
        else:
            out.append(r)
    if not out and loose:
        out = loose
    out.sort(key=lambda x: -((x.get("video") or {}).get("views") or 0))
    return jsonify(shows=out[:12])


@app.get("/api/trending")
def api_trending():
    """첫 화면 실시간 음식 검색 순위 1~10위 + 실제 반영된 레시피 수치."""
    return jsonify(trending=trending(10), stats=show_stats(),
                   at=datetime.now(KST).isoformat())


@app.get("/api/stats")
def api_stats():
    return jsonify(show_stats())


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


def _tools_out(rows):
    """도구 목록의 이름 키를 name 과 n 둘 다로 내려 준다(화면이 어느 쪽을 읽어도 되게)."""
    out = []
    for t in rows or []:
        if not isinstance(t, dict):
            continue
        name = t.get("name") or t.get("n") or ""
        row = dict(t)
        row["name"] = name
        row["n"] = name
        out.append(row)
    return out


@app.get("/api/tools")
def api_tools():
    """요리별 조리도구 — menu.json 의 tools[] 우선, 없으면 data/tools.json."""
    k = (request.args.get("k") or "").strip()
    menu, _ = dataset()
    for d in menu:
        if str(d.get("k")) == k and d.get("tools"):
            return jsonify(tools=_tools_out(d["tools"]))
    rows = _read_json("tools.json") or _EMBED_TOOLS
    if not isinstance(rows, list):
        return jsonify(tools=[])
    for r in rows:
        if str(r.get("k")) == k:
            return jsonify(tools=_tools_out(r.get("tools") or []))
    return jsonify(tools=[])


@app.get("/manifest.webmanifest")
def web_manifest():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "manifest.webmanifest", mimetype="application/manifest+json")

@app.get("/sw.js")
def web_sw():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "sw.js",
                               mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/icon-192.png")
def web_icon192():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "icon-192.png",
                               mimetype="image/png")


@app.get("/icon-512.png")
def web_icon512():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "icon-512.png",
                               mimetype="image/png")


@app.get("/apple-touch-icon.png")
def web_apple_icon():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "apple-touch-icon.png",
                               mimetype="image/png")


@app.get("/icon.svg")
def web_icon():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "icon.svg", mimetype="image/svg+xml")


@app.get("/")
def web_index():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "index.html")
