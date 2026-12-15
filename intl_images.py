# -*- coding: utf-8 -*-
"""해외 음식(등) 요리 완성 사진을 위키백과/위키미디어 공용·TheMealDB 에서 찾아
data/dish_images.json 에 채운다.

원칙
 - 사진은 '그 요리'의 사진이어야 한다. 위키백과 문서 대표 사진은 문서 제목이 요리 이름과
   맞을 때만, 공용 자료 검색은 파일 이름에 검색어가 들어 있을 때만 쓴다.
 - 라이선스가 자유 이용(퍼블릭 도메인·CC0·CC BY·CC BY-SA)인 파일만 쓴다.
   NC/ND/비자유(fair use) 파일은 쓰지 않는다.
 - 이미지·썸네일 URL 은 실제로 HTTP 200 + image/* 로 응답하는지 확인한 뒤 기록한다.

사용
    python3 intl_images.py --status
    python3 intl_images.py --run [--limit N]
    python3 intl_images.py --apply      # menu.json 에 반영
"""
import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
MENU = os.path.join(DATA, "menu.json")
OUT = os.path.join(DATA, "dish_images.json")
CACHE = os.path.join(DATA, "intl_cache.json")
UA = ("BabgapRecipeApp/1.0 (https://babgap.onrender.com; rlaxowls1267@gmail.com) "
      "python-urllib")

WIKI_LANGS = ("en", "ko", "ja", "zh", "th", "vi", "id", "ms", "tl", "hi", "bn", "ur",
              "ar", "fa", "tr", "he", "el", "it", "fr", "es", "pt", "de", "ru", "my", "km")

OK_LIC = re.compile(r"(public domain|pd |cc0|cc by|cc-by|attribution)", re.I)
BAD_LIC = re.compile(r"(fair use|non-free|nonfree|nc-|nc |nd-|nd |no derivative|"
                     r"copyright|all rights reserved)", re.I)
BAD_WORDS = re.compile(
    r"(logo|map\b|maps\b|diagram|chart|graph|sign\b|signs\b|seal\b|emblem|icon|"
    r"drawing|sketch|painting|illustration|cartoon|stamp|coin|banknote|banner|"
    r"book|menu|poster|advert|packaging|package|bottle|label|infobox|flag|"
    r"coat of arms|screenshot|infographic|nutrition|price|shop|store|market|"
    r"restaurant|interior|monument|statue|portrait|portrait of|person|people|"
    r"cookbook|cover|page|title|text|document|pdf|svg|map of)", re.I)


def nz(s):
    s = unicodedata.normalize("NFC", str(s or "")).lower()
    return re.sub(r"[^0-9a-z\u00c0-\uffff]+", "", s)


_GATE = {"t": 0.0, "lock": None}
import threading as _th
_GATE["lock"] = _th.Lock()


def _gate(gap=1.0):
    """여러 스레드가 한꺼번에 요청하지 않도록 최소 간격을 둔다."""
    with _GATE["lock"]:
        now = time.time()
        wait = _GATE["t"] + gap - now
        if wait > 0:
            time.sleep(wait)
        _GATE["t"] = time.time()


def get_json(url, tries=3):
    for i in range(tries):
        try:
            _gate()
            req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                       "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:                 # noqa: BLE001
            time.sleep(6.0 if e.code == 429 else 1.5 * (i + 1))
        except Exception:                                  # noqa: BLE001
            time.sleep(1.5 * (i + 1))
    return None


def head_image(url, timeout=20):
    _gate(0.3)
    try:
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": UA,
                                                                 "Range": "bytes=0-2047"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ct = str(r.headers.get("Content-Type") or "")
            return (r.status in (200, 206)) and ct.startswith("image/"), ct
    except Exception:                                      # noqa: BLE001
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                ct = str(r.headers.get("Content-Type") or "")
                return r.status == 200 and ct.startswith("image/"), ct
        except Exception:                                  # noqa: BLE001
            return False, ""


def thumb_url(orig, width):
    """위키미디어 원본 URL → 지정 폭 썸네일 URL (표준 폭만 허용됨)."""
    orig = str(orig or "").split("?")[0]
    m = re.match(r"https://upload\.wikimedia\.org(/wikipedia/[^/]+)/([0-9a-f])/([0-9a-f]{2})/(.+)$", orig)
    if not m:
        return None
    base, a, b, name = m.groups()
    qname = urllib.parse.quote(urllib.parse.unquote(name))
    return f"https://upload.wikimedia.org{base}/thumb/{a}/{b}/{qname}/{width}px-{qname}"


def pick_image(orig, w0=0):
    """원본 → (큰 사진 960, 카드용 500). 실제로 열리는 URL 만 돌려준다."""
    orig = str(orig or "").split("?")[0]
    for w in [w for w in (960, 500, 250) if not w0 or w <= (w0 or 0)]:
        u = thumb_url(orig, w)
        if not u or not head_image(u)[0]:
            continue
        small = u
        if w > 500:
            s2 = thumb_url(orig, 500)
            if s2 and head_image(s2)[0]:
                small = s2
        return u, small
    if head_image(orig)[0]:
        return orig, orig
    return None, None


# ── 출처별 후보 찾기 ────────────────────────────────────────────
def wiki_pageimage(lang, title):
    """그 언어 위키백과 문서의 대표 사진 파일 이름."""
    q = urllib.parse.urlencode({"action": "query", "format": "json", "prop": "pageimages",
                                "piprop": "name", "redirects": 1, "titles": title})
    d = get_json(f"https://{lang}.wikipedia.org/w/api.php?{q}")
    for p in ((d or {}).get("query") or {}).get("pages", {}).values():
        if p.get("pageimage"):
            return p["pageimage"], p.get("title") or title
    return None, None


def commons_info(files, cache):
    """File: 이름 목록 → {name: imageinfo dict} (한 번에 20개까지)."""
    need = [f for f in files if f not in cache]
    for i in range(0, len(need), 20):
        chunk = need[i:i + 20]
        q = urllib.parse.urlencode({"action": "query", "format": "json", "prop": "imageinfo",
                                    "iiprop": "url|size|mime|extmetadata", "titles":
                                    "|".join("File:" + c for c in chunk)})
        d = get_json(f"https://commons.wikimedia.org/w/api.php?{q}")
        pages = ((d or {}).get("query") or {}).get("pages", {})
        got = {}
        for p in pages.values():
            name = str(p.get("title") or "")[5:]
            info = (p.get("imageinfo") or [{}])[0]
            if info:
                got[name] = info
            else:
                cache[name] = None
        for c in chunk:
            cache.setdefault(c, got.get(c))
        time.sleep(0.4)
    return {f: cache.get(f) for f in files}


def commons_search(term, limit=8, _cache=None):
    q = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search",
                                "gsrsearch": f"filetype:bitmap {term}", "gsrnamespace": 6,
                                "gsrlimit": limit, "prop": "imageinfo",
                                "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 960})
    d = get_json(f"https://commons.wikimedia.org/w/api.php?{q}")
    if d is None:
        time.sleep(4.0)
        d = get_json(f"https://commons.wikimedia.org/w/api.php?{q}")
    if d is None:
        return []
    out = []
    for p in (((d or {}).get("query") or {}).get("pages") or {}).values():
        info = (p.get("imageinfo") or [{}])[0]
        if info:
            out.append((str(p.get("title") or "")[5:], info))
    return out


def mealdb(term):
    d = get_json("https://www.themealdb.com/api/json/v1/1/search.php?s=" +
                 urllib.parse.quote(term))
    return (d or {}).get("meals") or []


def lic_ok(info):
    md = ((info.get("extmetadata") or {}))
    lic = str(((md.get("LicenseShortName") or {}).get("value")) or "")
    if BAD_LIC.search(lic) or not lic:
        return False, lic
    if not OK_LIC.search(lic) and "commons" not in lic.lower():
        return False, lic
    return True, lic


def usable(name, info):
    if not info:
        return None
    if str(info.get("mime") or "") not in ("image/jpeg", "image/png", "image/webp"):
        return None
    if (info.get("width") or 0) < 640 or (info.get("height") or 0) < 400:
        return None
    if BAD_WORDS.search(name):
        return None
    if re.search(r"\b(18|19)\d{2}\b", name):          # 옛 사진·인물 사진 걸러내기
        return None
    ok, lic = lic_ok(info)
    if not ok:
        return None
    return lic


def title_match(name, terms):
    n = nz(name)
    for t in terms:
        if nz(t) and nz(t) in n:
            return t
    for t in terms:
        words = [w for w in re.split(r"[^0-9A-Za-z\u00c0-\uffff]+", t) if len(w) >= 4]
        if len(words) >= 2 and all(nz(w) in n for w in words):
            return t
        if len(words) == 1 and len(nz(words[0])) >= 6 and nz(words[0]) in n:
            return t
    return None


def find(dish, terms, wterms, cache, used, _retry=()):
    """(image, thumb, from, how) 또는 None. 공용 파일 이름이 맞는 것을 먼저, 그다음 위키백과 대표 사진."""
    # 1) 위키미디어 공용 파일 검색 (파일 이름에 검색어가 들어 있는 것만)
    for term in terms:
        for name, info in commons_search(term):
            if name in used or not title_match(name, [term]):
                continue
            lic = usable(name, info)
            if not lic:
                continue
            big, small = pick_image(info["url"], info.get("width") or 0)
            if not big:
                continue
            page = ("https://commons.wikimedia.org/wiki/File:" +
                    urllib.parse.quote(name.replace(" ", "_")))
            return (big, small,
                    {"site": "위키미디어 공용", "title": name, "url": page,
                     "license": lic}, "commons:" + term)
    # 2) 위키백과 문서 대표 사진 (문서 제목을 지정한 것만)
    for lang, title in wterms:
        fname, real = wiki_pageimage(lang, title)
        if not fname:
            continue
        if real and title_match(real, [title]) is None and \
                len(nz(real)) < 4:
            continue
        if real and nz(real) and nz(title) not in nz(real) and nz(real) not in nz(title):
            continue                                   # 다른 문서로 넘어간 경우
        name = fname[5:] if fname.startswith("File:") else fname
        info = commons_info([name], cache["files"]).get(name)
        lic = usable(name, info)
        if not lic:
            continue
        big, small = pick_image(info["url"], info.get("width") or 0)
        if not big:
            continue
        return (big, small,
                {"site": "위키백과", "title": (real or title),
                 "url": f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote((real or title).replace(" ", "_")),
                 "license": lic}, "wiki:" + lang)
    # 3) TheMealDB
    for term in terms:
        for m in mealdb(term):
            tn = nz(m.get("strMeal") or "")
            if not any(nz(t) in tn for t in terms if len(nz(t)) >= 5):
                continue
            img = m.get("strMealThumb") or ""
            if not img or img in used:
                continue
            ok, _ = head_image(img)
            if not ok:
                continue
            return (img, img,
                    {"site": "TheMealDB", "title": m.get("strMeal") or term,
                     "url": "https://www.themealdb.com/meal/" + str(m.get("idMeal")),
                     "license": "TheMealDB 공개 이미지(무료 이용)"}, "mealdb:" + term)
    return None


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                      # noqa: BLE001
        return default


def save(data, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def apply_to_menu(data, menu, path=MENU):
    got = data.get("dishes", {})
    n = 0
    for d in menu:
        v = got.get(d["k"]) or {}
        img = v.get("image")
        if img:
            d["image"] = img
            if v.get("thumb"):
                d["image_t"] = v["thumb"]
            if v.get("from"):
                d["image_from"] = v["from"]
            n += 1
    save(menu, path)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--only", default="", help="쉼표로 구분한 요리 key")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--clear", action="store_true", help="--only 로 준 요리의 기존 사진 기록을 지우고 다시 찾는다")
    a = ap.parse_args()

    menu = json.load(open(MENU, encoding="utf-8"))
    byk = {d["k"]: d for d in menu}
    data = load(OUT, {"at": None, "dishes": {}, "pages": {}})
    data.setdefault("dishes", {})
    cache = load(CACHE, {"files": {}})
    cache.setdefault("files", {})
    todo_keys = [k for k, v in data["dishes"].items() if not v.get("image")]

    if a.status:
        print(f"사진 있음 {sum(1 for v in data['dishes'].values() if v.get('image'))} / {len(data['dishes'])}")
        print(f"비어 있음 {len(todo_keys)}")
        return
    if a.apply:
        n = apply_to_menu(data, menu)
        print(f"menu.json 반영 {n}개")
        return

    if a.clear and a.only:
        cleared = []
        for k in (x.strip() for x in a.only.split(",")):
            if k:
                cleared.append(k)
                data["dishes"].pop(k, None)
        save(data, OUT)
        todo_keys = [k for k, v in data["dishes"].items() if not v.get("image")] + cleared
    targets = [k for k in todo_keys if k in TERMS]
    missing = [k for k in todo_keys if k not in TERMS]
    if a.only:
        only = set(x.strip() for x in a.only.split(",") if x.strip())
        targets = [k for k in targets if k in only]
    if a.limit:
        targets = targets[:a.limit]
    if missing:
        print("검색어 미지정:", ", ".join(f"{k}({byk.get(k, {}).get('name')})" for k in missing))
    print(f"대상 {len(targets)}개")

    used = {v.get("image") for v in data["dishes"].values() if v.get("image")}
    t0 = time.time()
    done = 0

    def work(k):
        dish = byk.get(k) or {}
        name = dish.get("name") or k
        t = TERMS[k]
        got = find(dish, t.get("q") or [], t.get("w") or [], cache, used)
        if not got:                                    # 한 번은 더 (일시적 차단·시간초과 대비)
            time.sleep(2.5)
            got = find(dish, t.get("q") or [], t.get("w") or [], cache, used, used)
        return k, name, got

    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as ex:
        futs = {ex.submit(work, k): k for k in targets}
        for fu in as_completed(futs):
            k, name, got = fu.result()
            done += 1
            if got:
                img, thumb, frm, how = got
                data["dishes"][k] = {"image": img, "thumb": thumb, "from": frm, "how": how}
                used.add(img)
                print(f"[{done}/{len(targets)}] {name}: {frm['site']} · {frm['title'][:48]} ({frm['license']})", flush=True)
            else:
                data["dishes"].setdefault(k, {})
                data["dishes"][k]["tried_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                print(f"[{done}/{len(targets)}] {name}: 못 찾음", flush=True)
            if done % 5 == 0:
                save(data, OUT)
                save(cache, CACHE)
    data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save(data, OUT)
    save(cache, CACHE)
    ok = sum(1 for v in data["dishes"].values() if v.get("image"))
    print(f"완료 {done}개 · 사진 있는 요리 {ok}/{len(data['dishes'])} · {time.time() - t0:.0f}s")


# ── 요리별 검색어 (q: 공용 파일 검색, w: (언어, 위키백과 문서)) ──────────────
TERMS = {
    # 일식
    "chyankonabe": dict(q=["Chankonabe", "ちゃんこ鍋"], w=[("ja", "ちゃんこ鍋"), ("en", "Chankonabe")]),
    "daihuku": dict(q=["Daifuku"], w=[("en", "Daifuku"), ("ja", "大福")]),
    "ikageso": dict(q=["Ikageso", "いかげそ", "Grilled squid tentacles"]),
    "sekihan": dict(q=["Sekihan"], w=[("en", "Sekihan"), ("ja", "赤飯")]),
    "ementalchijeupongdwi": dict(q=["Emmental fondue", "Cheese fondue"], w=[("en", "Fondue"), ("fr", "Fondue au fromage")]),
    "jjeuranyangggochi": dict(q=["Yang rou chuan", "Lamb skewer", "양꼬치"], w=[("zh", "羊肉串")]),
    "syoyuramen": dict(q=["Shoyu ramen", "醤油ラーメン"], w=[("ja", "醤油ラーメン"), ("en", "Ramen")]),
    "hakataramen": dict(q=["Hakata ramen", "豚骨ラーメン", "Tonkotsu ramen"], w=[("ja", "豚骨ラーメン"), ("en", "Tonkotsu ramen")]),
    "gakeudong": dict(q=["Kake udon", "かけうどん"], w=[("ja", "かけうどん")]),
    "kicheuneudong": dict(q=["Kitsune udon", "きつねうどん"], w=[("ja", "きつねうどん")]),
    "tenpura": dict(q=["Tempura"], w=[("en", "Tempura"), ("ja", "天ぷら")]),
    "ebihurai": dict(q=["Ebi furai", "エビフライ", "Fried shrimp"], w=[("ja", "エビフライ")]),
    "sabasio": dict(q=["Saba shioyaki", "鯖の塩焼き", "Shioyaki"], w=[("ja", "塩焼き")]),
    "misokacheu": dict(q=["Miso katsu", "味噌カツ"], w=[("ja", "味噌カツ")]),
    "ebimayo": dict(q=["Ebi mayo", "エビマヨ"]),
    "unaju": dict(q=["Unaju", "うな重"], w=[("ja", "うな重")]),
    "seukiyakiudong": dict(q=["Sukiyaki udon", "すき焼きうどん"]),
    "dasimaki": dict(q=["Dashimaki tamago", "だし巻き卵", "Tamagoyaki"], w=[("ja", "だし巻き玉子")]),
    "inarichobap": dict(q=["Inarizushi"], w=[("en", "Inarizushi"), ("ja", "稲荷寿司")]),
    "nabeyakiudong": dict(q=["Nabeyaki udon"], w=[("ja", "鍋焼きうどん")]),
    "harumaki": dict(q=["Harumaki", "春巻き"], w=[("ja", "春巻き"), ("en", "Spring roll")]),
    "gyutan": dict(q=["Gyutan", "牛タン"], w=[("ja", "牛タン"), ("en", "Gyūtan")]),
    "okowa": dict(q=["Okowa", "おこわ"], w=[("ja", "おこわ")]),
    "tenjaru": dict(q=["Tenzaru soba", "てんざる", "Zaru soba"], w=[("ja", "ざるそば")]),
    "tororosoba": dict(q=["Tororo soba", "とろろそば"]),
    "monjayaki": dict(q=["Monjayaki"], w=[("en", "Monjayaki"), ("ja", "もんじゃ焼き")]),
    "taiyaki": dict(q=["Taiyaki"], w=[("en", "Taiyaki"), ("ja", "たい焼き")]),
    "ikuragunham": dict(q=["Ikura gunkan", "いくら軍艦"], w=[("ja", "軍艦巻")]),
    "ebitenpura": dict(q=["Ebi tempura", "エビ天ぷら"]),
    "chirasichobap": dict(q=["Chirashizushi"], w=[("en", "Chirashizushi"), ("ja", "ちらし寿司")]),
    # 양식
    "kwateuroporeumaji": dict(q=["Quattro formaggi", "Pizza quattro formaggi"], w=[("en", "Quattro formaggi")]),
    "kasulre": dict(q=["Cassoulet"], w=[("en", "Cassoulet"), ("fr", "Cassoulet")]),
    "mineseuteuronesupeu": dict(q=["Minestrone"], w=[("en", "Minestrone"), ("it", "Minestrone")]),
    "etupe": dict(q=["Étouffée", "Etouffee"], w=[("en", "Étouffée")]),
    "pisibeogeo": dict(q=["Fish burger", "Fish sandwich"], w=[("en", "Fish sandwich")]),
    "tareuteupeulrang": dict(q=["Tarte flambée", "Flammkuchen"], w=[("en", "Tarte flambée")]),
    "pokeusyop": dict(q=["Pork chop"], w=[("en", "Pork chop")]),
    "pennearabiata": dict(q=["Penne all'arrabbiata", "Penne arrabbiata", "Arrabbiata"], w=[("en", "Arrabbiata sauce"), ("it", "Penne all'arrabbiata")]),
    "keoribureuseuteu": dict(q=["Currywurst"], w=[("en", "Currywurst"), ("de", "Currywurst")]),
    "keijunsaeu": dict(q=["Cajun shrimp", "Shrimp etouffee"]),
    "pongdwi": dict(q=["Fondue"], w=[("en", "Fondue")]),
    "beuriseukit": dict(q=["Brisket"], w=[("en", "Brisket")]),
    "pisiseutyu": dict(q=["Fish stew"], w=[("en", "Fish stew")]),
    "syeorimpeuseukapi": dict(q=["Shrimp scampi", "Scampi"], w=[("en", "Scampi")]),
    "chilridok": dict(q=["Chili dog"], w=[("en", "Chili dog")]),
    # 중식
    "huigworeou": dict(q=["Twice cooked pork", "回锅肉", "Huiguorou"], w=[("zh", "回锅肉"), ("en", "Twice-cooked pork")]),
    "hwogwosogogi": dict(q=["Hot pot", "Sichuan hot pot", "火锅"], w=[("en", "Hot pot"), ("zh", "火锅")]),
    # 동남아
    "masamankeori": dict(q=["Massaman curry", "Kaeng matsaman", "แกงมัสมั่น"], w=[("en", "Massaman curry"), ("th", "แกงมัสมั่น")]),
    "kaijjyao": dict(q=["Kai jiao", "ไข่เจียว", "Thai omelette"], w=[("th", "ไข่เจียว")]),
    "patssiyu": dict(q=["Pad see ew", "ผัดซีอิ๊ว"], w=[("en", "Pad see ew"), ("th", "ผัดซีอิ๊ว")]),
    "kaoniao": dict(q=["Khao niao", "Sticky rice", "ข้าวเหนียว"], w=[("en", "Glutinous rice"), ("th", "ข้าวเหนียว")]),
    "bunbohue": dict(q=["Bún bò Huế", "Bun bo Hue"], w=[("en", "Bún bò Huế"), ("vi", "Bún bò Huế")]),
    "miggwang": dict(q=["Mì Quảng"], w=[("en", "Mì Quảng"), ("vi", "Mì Quảng")]),
    "bamigoreng": dict(q=["Bakmi goreng", "Mie goreng"], w=[("en", "Mie goreng"), ("id", "Mie goreng")]),
    "kangkung": dict(q=["Kangkung tumis", "Stir-fried water spinach", "Kangkung"], w=[("en", "Ipomoea aquatica"), ("id", "Kangkung")]),
    "migorengjawa": dict(q=["Mie goreng jawa", "Mie jawa"], w=[("id", "Mie jawa")]),
    "rotijai": dict(q=["Roti jala"], w=[("en", "Roti jala")]),
    "pansit": dict(q=["Pancit"], w=[("en", "Pancit")]),
    "amok": dict(q=["Fish amok", "Amok trey"], w=[("en", "Amok (dish)")]),
    "kaomukeugai": dict(q=["Khao mok gai", "ข้าวหมกไก่"], w=[("th", "ข้าวหมกไก่")]),
    "kaomangai": dict(q=["Khao man gai", "ข้าวมันไก่"], w=[("en", "Khao man gai"), ("th", "ข้าวมันไก่")]),
    "kaosoi": dict(q=["Khao soi", "ข้าวซอย"], w=[("en", "Khao soi"), ("th", "ข้าวซอย")]),
    "ggaorau": dict(q=["Cao lầu"], w=[("en", "Cao lầu"), ("vi", "Cao lầu")]),
    "bunuk": dict(q=["Num banh chok", "នំបញ្ចុក"], w=[("en", "Num banh chok")]),
    "rakeusa": dict(q=["Laksa"], w=[("en", "Laksa")]),
    "kaldereta": dict(q=["Kaldereta"], w=[("en", "Kaldereta")]),
    "mohinga": dict(q=["Mohinga"], w=[("en", "Mohinga"), ("my", "မုန့်ဟင်းခါး")]),
    "ggwaijjap": dict(q=["Kuai chap", "ก๋วยจั๊บ", "Kway chap"], w=[("th", "ก๋วยจั๊บ")]),
    "nasiuduk": dict(q=["Nasi uduk"], w=[("en", "Nasi uduk"), ("id", "Nasi uduk")]),
    "sambalsaeu": dict(q=["Sambal goreng udang", "Sambal shrimp"], w=[("id", "Sambal goreng")]),
    "ggwe": dict(q=["Kway teow", "ก๋วยเตี๋ยว"]),
    "saiua": dict(q=["Sai ua", "ไส้อั่ว"], w=[("en", "Sai ua"), ("th", "ไส้อั่ว")]),
    "boteunudeul": dict(q=["Boat noodles", "ก๋วยเตี๋ยวเรือ"], w=[("en", "Boat noodles"), ("th", "ก๋วยเตี๋ยวเรือ")]),
    "mubbi": dict(q=["Moo ping", "หมูปิ้ง"], w=[("th", "หมูปิ้ง")]),
    "sinigang": dict(q=["Sinigang"], w=[("en", "Sinigang")]),
    "rapetok": dict(q=["Lahpet thoke", "Lahpet", "Tea leaf salad"], w=[("en", "Lahpet")]),
    "banmichikin": dict(q=["Bánh mì", "Banh mi"], w=[("en", "Bánh mì"), ("vi", "Bánh mì")]),
    "reondang": dict(q=["Rendang"], w=[("en", "Rendang"), ("id", "Rendang")]),
    "ddomyamhaemul": dict(q=["Tom yum", "ต้มยำ"], w=[("en", "Tom yum"), ("th", "ต้มยำ")]),
    "mien": dict(q=["Miến", "Glass noodle soup"], w=[("vi", "Miến")]),
    "jjajogoi": dict(q=["Chả giò", "Nem rán"], w=[("en", "Chả giò"), ("vi", "Nem rán")]),
    "nasipadang": dict(q=["Nasi padang"], w=[("en", "Nasi padang"), ("id", "Nasi padang")]),
    "gaiyang": dict(q=["Gai yang", "ไก่ย่าง"], w=[("en", "Gai yang"), ("th", "ไก่ย่าง")]),
    # 인도
    "tikamasalra": dict(q=["Chicken tikka masala"], w=[("en", "Chicken tikka masala")]),
    "sikeukebap": dict(q=["Seekh kebab"], w=[("en", "Seekh kebab")]),
    "syahipanireu": dict(q=["Shahi paneer"], w=[("en", "Shahi paneer")]),
    "sambareu": dict(q=["Sambar (dish)", "Sambar rice", "Sambar vada"], w=[("en", "Sambar (dish)")]),
    "chanamasalra": dict(q=["Chana masala", "Chole masala"], w=[("en", "Chana masala")]),
    "masalradosa": dict(q=["Masala dosa"], w=[("en", "Masala dosa")]),
    "ideulri": dict(q=["Idli"], w=[("en", "Idli")]),
    "pakora": dict(q=["Pakora"], w=[("en", "Pakora")]),
    "malraikopeuta": dict(q=["Malai kofta"], w=[("en", "Malai kofta")]),
    "dalbateu": dict(q=["Dal bhat"], w=[("en", "Dal bhat")]),
    "kichuri": dict(q=["Khichdi", "Khichuri", "Khichdi served"], w=[("en", "Khichdi")]),
    "jailrebi": dict(q=["Jalebi"], w=[("en", "Jalebi")]),
    "goankeori": dict(q=["Goan fish curry", "Goan curry"]),
    "mireuchikasalra": dict(q=["Mirchi ka salan", "Mirchi salan"], w=[("en", "Mirchi ka salan")]),
    "jalpeureji": dict(q=["Jalfrezi"], w=[("en", "Jalfrezi")]),
    "panireubeoteomasalra": dict(q=["Paneer butter masala"], w=[("en", "Paneer butter masala")]),
    "rajeuma": dict(q=["Rajma"], w=[("en", "Rajma")]),
    "batinda": dict(q=["Baati", "Bati (food)"]),
    "daltadeuka": dict(q=["Dal tadka"], w=[("en", "Dal")]),
    "alrugobi": dict(q=["Aloo gobi"], w=[("en", "Aloo gobi")]),
    "alrumatareu": dict(q=["Aloo matar"], w=[("en", "Aloo matar")]),
    "biriyani": dict(q=["Biryani"], w=[("en", "Biryani")]),
    "batura": dict(q=["Bhatura", "Batura"], w=[("en", "Bhatura")]),
    "achari": dict(q=["Achari chicken", "Achari curry"]),
    "poha": dict(q=["Poha", "Flattened rice"], w=[("en", "Poha (food)")]),
    "utapnam": dict(q=["Uttapam"], w=[("en", "Uttapam")]),
    "choulre": dict(q=["Chole bhature", "Chole"], w=[("en", "Chole bhature")]),
    "palrakchikin": dict(q=["Palak chicken", "Saag chicken"]),
    "gulrapjamun": dict(q=["Gulab jamun"], w=[("en", "Gulab jamun")]),
    "keralrapisikeori": dict(q=["Kerala fish curry"]),
    "benggalpisikeori": dict(q=["Bengali fish curry", "Macher jhol"], w=[("en", "Macher jhol")]),
    "panireutika": dict(q=["Paneer tikka"], w=[("en", "Paneer tikka")]),
    "chikin65": dict(q=["Chicken 65"], w=[("en", "Chicken 65")]),
    "dalmakeuni": dict(q=["Dal makhani"], w=[("en", "Dal makhani")]),
    "chapati": dict(q=["Chapati"], w=[("en", "Chapati")]),
    "roganjosi": dict(q=["Rogan josh"], w=[("en", "Rogan josh")]),
    "kadaichikin": dict(q=["Kadai chicken"], w=[("en", "Kadai chicken")]),
    "sambareuraiseu": dict(q=["Sambar rice", "Sambar sadam"], w=[("en", "Sambar (dish)")]),
    # 중동
    "adanakebap": dict(q=["Adana kebab", "Adana kebap"], w=[("en", "Adana kebabı")]),
    "kopeuta": dict(q=["Kofta (food)", "Kofta"], w=[("en", "Kofta")]),
    "patusisaelreodeu": dict(q=["Fattoush"], w=[("en", "Fattoush")]),
    "beurikeu": dict(q=["Brik (food)", "Tunisian brik", "Brik"], w=[("en", "Brik")]),
    "mereugejeu": dict(q=["Merguez"], w=[("en", "Merguez")]),
    "musakan": dict(q=["Musakhan"], w=[("en", "Musakhan")]),
    "pesenjan": dict(q=["Fesenjan", "Fesenjān"], w=[("en", "Fesenjān")]),
    "goreumesabeuji": dict(q=["Ghormeh sabzi"], w=[("en", "Ghormeh sabzi")]),
    "asyuresyute": dict(q=["Ashure", "Aşure", "Noah's pudding"], w=[("en", "Ashure")]),
    "bamia": dict(q=["Bamia", "Bamya"], w=[("en", "Bamia")]),
    "jatareumandu": dict(q=["Jatareum mandu", "Manti"]),
    "kupeuta": dict(q=["Kufta", "Kufteh"]),
    "halba": dict(q=["Halva (food)", "Halva"], w=[("en", "Halva")]),
    "kuaji": dict(q=["Quzi"], w=[("en", "Quzi")]),
    "japaranraiseu": dict(q=["Saffron rice", "Zafrani pulao"]),
    "kosyari": dict(q=["Kushari"], w=[("en", "Kushari")]),
    "maendi": dict(q=["Mandi (food)", "Mandi rice"], w=[("en", "Mandi (food)")]),
    "muhamara": dict(q=["Muhammara"], w=[("en", "Muhammara")]),
    "makeulrube": dict(q=["Maqluba"], w=[("en", "Maqluba")]),
    "mireujagasemmi": dict(q=["Mirza ghasemi"], w=[("en", "Mirza ghasemi")]),
    "iseukendereu": dict(q=["İskender kebap", "Iskender kebab"], w=[("en", "İskender kebap")]),
    "kubeuba": dict(q=["Kibbeh", "Kubba"], w=[("en", "Kibbeh")]),
    "syakeusyukagaji": dict(q=["Shakshouka"], w=[("en", "Shakshouka")]),
    "kebapkobide": dict(q=["Kabab koobideh", "Koobideh"], w=[("en", "Kabab koobideh")]),
    "taheudik": dict(q=["Tahdig"], w=[("en", "Tahdig")]),
    "molrokia": dict(q=["Molokhia"], w=[("en", "Molokhia")]),
    "harisachikin": dict(q=["Harissa chicken", "Harissa"]),
    "syawareuma": dict(q=["Shawarma"], w=[("en", "Shawarma")]),
    "sabichi": dict(q=["Sabich"], w=[("en", "Sabich")]),
    "kabeusa": dict(q=["Kabsa"], w=[("en", "Kabsa")]),
    "pulmedamseu": dict(q=["Ful medames"], w=[("en", "Ful medames")]),
    "mansapeu": dict(q=["Mansaf"], w=[("en", "Mansaf")]),
    "babaganusi": dict(q=["Baba ghanoush"], w=[("en", "Baba ghanoush")]),
    # 지중해
    "seupanakopita": dict(q=["Spanakopita"], w=[("en", "Spanakopita")]),
    "tiropita": dict(q=["Tiropita"], w=[("en", "Tiropita")]),
    "dolmadeseu": dict(q=["Dolma", "Dolmades"], w=[("en", "Dolma")]),
    "paseutichio": dict(q=["Pastitsio"], w=[("en", "Pastitsio")]),
    "halrumigui": dict(q=["Halloumi", "Grilled halloumi"], w=[("en", "Halloumi")]),
    "seutipado": dict(q=["Stifado", "Greek stifado"]),
    "pulpo": dict(q=["Pulpo a la gallega", "Octopus"], w=[("en", "Pulpo a la gallega")]),
    "bbaeyabalrensia": dict(q=["Paella"], w=[("en", "Paella")]),
    "buyabeseumareuseyu": dict(q=["Bouillabaisse"], w=[("en", "Bouillabaisse")]),
    "paninikapeureje": dict(q=["Caprese panini", "Panini sandwich", "Panini (sandwich)"]),
    "petagui": dict(q=["Grilled feta", "Feta"], w=[("en", "Feta")]),
    "rabeura": dict(q=["Labra", "Labneh"]),
    "toreutiyaeseupanyolra": dict(q=["Tortilla española", "Spanish omelette"], w=[("en", "Spanish omelette")]),
    "rijoddohaesanmul": dict(q=["Seafood risotto", "Risotto"], w=[("en", "Risotto")]),
    "kebappeulraeteo": dict(q=["Kebab platter", "Kebab"], w=[("en", "Kebab")]),
    "saganaki": dict(q=["Saganaki"], w=[("en", "Saganaki")]),
    "taramosalrata": dict(q=["Taramasalata"], w=[("en", "Taramasalata")]),
    "jajiki": dict(q=["Tzatziki"], w=[("en", "Tzatziki")]),
    "kepeutedeseu": dict(q=["Keftedes"], w=[("en", "Keftedes")]),
    # 멕시칸
    "takoalpaseutoreu": dict(q=["Al pastor", "Tacos al pastor"], w=[("en", "Al pastor")]),
    "posore": dict(q=["Pozole"], w=[("en", "Pozole")]),
    "agwachilre": dict(q=["Aguachile"], w=[("en", "Aguachile")]),
    "kareunitaseu": dict(q=["Carnitas"], w=[("en", "Carnitas")]),
    "bareubakoa": dict(q=["Barbacoa"], w=[("en", "Barbacoa")]),
    "toreutiyasupeu": dict(q=["Tortilla soup"], w=[("en", "Tortilla soup")]),
    "kochinitapibil": dict(q=["Cochinita pibil"], w=[("en", "Cochinita pibil")]),
    "romosaltado": dict(q=["Lomo saltado"], w=[("en", "Lomo saltado")]),
    "chaupa": dict(q=["Chalupa"]),
    "asado": dict(q=["Asado"], w=[("en", "Asado")]),
    "milranesa": dict(q=["Milanesa"], w=[("en", "Milanesa")]),
    "kosinya": dict(q=["Coxinha"], w=[("en", "Coxinha")]),
    "paung": dict(q=["Pão de queijo"]),
    "senbiche": dict(q=["Ceviche"], w=[("en", "Ceviche")]),
    "takoseudepaseutoreu": dict(q=["Tacos de pastor", "Tacos al pastor"], w=[("en", "Tacos al pastor")]),
    "guakamolretako": dict(q=["Guacamole"], w=[("en", "Guacamole")]),
    "tamalre": dict(q=["Tamale"], w=[("en", "Tamale")]),
    "chilrakilreseu": dict(q=["Chilaquiles"], w=[("en", "Chilaquiles")]),
    "toseutada": dict(q=["Tostada"], w=[("en", "Tostada (dish)")]),
    "kareuneasada": dict(q=["Carne asada"], w=[("en", "Carne asada")]),
    "antikucho": dict(q=["Anticuchos"], w=[("en", "Anticuchos")]),
    "papaarauankaina": dict(q=["Papa a la huancaína"], w=[("en", "Papa a la huancaína")]),
    "mokeka": dict(q=["Moqueca"], w=[("en", "Moqueca")]),
    "ropabieha": dict(q=["Ropa vieja"], w=[("en", "Ropa vieja")]),
    "takodekareunitaseu": dict(q=["Tacos de carnitas", "Carnitas"], w=[("en", "Carnitas")]),
    "ahidegayana": dict(q=["Ají de gallina"], w=[("en", "Ají de gallina")]),
    "peijoada": dict(q=["Feijoada"], w=[("en", "Feijoada")]),
    "kubansaendeuwichi": dict(q=["Cuban sandwich"], w=[("en", "Cuban sandwich")]),
    "bandehapaisa": dict(q=["Bandeja paisa"], w=[("en", "Bandeja paisa")]),
    "menudo": dict(q=["Menudo (soup)", "Menudo"], w=[("en", "Menudo (soup)")]),
    "pupusa": dict(q=["Pupusa"], w=[("en", "Pupusa")]),
    # 아메리카
    "sikagodipdisipija": dict(q=["Chicago-style deep dish pizza", "Deep dish pizza"], w=[("en", "Chicago-style pizza")]),
    "syurimpeuaengeuricheu": dict(q=["Shrimp and grits"], w=[("en", "Shrimp and grits")]),
    "biseukitaengeureibi": dict(q=["Biscuits and gravy"], w=[("en", "Biscuits and gravy")]),
    "seulropijo": dict(q=["Sloppy joe"], w=[("en", "Sloppy joe")]),
    "bipeujeoki": dict(q=["Beef jerky"], w=[("en", "Jerky")]),
    "keulraembeikeu": dict(q=["Clam bake", "Clambake"], w=[("en", "Clambake")]),
    "nyubeogeu": dict(q=["Lobster Newberg"], w=[("en", "Lobster Newberg")]),
    "tyunasaendeuwichi": dict(q=["Tuna sandwich", "Tuna fish sandwich"], w=[("en", "Tuna sandwich")]),
    "peurenchidip": dict(q=["French dip"], w=[("en", "French dip")]),
    "pokeubelrisaendeuwichi": dict(q=["Pork belly sandwich", "Pork roll sandwich"]),
    "sijeoraep": dict(q=["Caesar wrap", "Chicken Caesar wrap"]),
    "chikinaenwapeul": dict(q=["Chicken and waffles"], w=[("en", "Chicken and waffles")]),
    "ddangkongbeoteojelrisaendeuwichi": dict(q=["Peanut butter and jelly sandwich"], w=[("en", "Peanut butter and jelly sandwich")]),
    "beikeonchijeupeurai": dict(q=["Bacon cheese fries", "Cheese fries"], w=[("en", "Cheese fries")]),
    "minimiteubol": dict(q=["Meatball"], w=[("en", "Meatball")]),
    "sikagohatdogeu": dict(q=["Chicago-style hot dog"], w=[("en", "Chicago-style hot dog")]),
    "teksaseuchilri": dict(q=["Chili con carne"], w=[("en", "Chili con carne")]),
    "galrikbeuredeu": dict(q=["Garlic bread"], w=[("en", "Garlic bread")]),
    "mojjarelraseutik": dict(q=["Mozzarella sticks"], w=[("en", "Mozzarella sticks")]),
    "rentilseutyu": dict(q=["Lentil soup"], w=[("en", "Lentil soup")]),
    # 채식/비건
    "nokdujeonbyeong": dict(q=["Bindaetteok", "Mung bean pancake"], w=[("en", "Bindaetteok"), ("ko", "빈대떡")]),
    "bigeongimchibokeumbap": dict(q=["Kimchi fried rice"], w=[("en", "Kimchi fried rice"), ("ko", "김치볶음밥")]),
    "konggarujeon": dict(q=["Injeolmi", "Roasted soybean powder"]),
    "chaesopaseuta": dict(q=["Pasta primavera"], w=[("en", "Pasta primavera")]),
    "palrapelbol": dict(q=["Falafel"], w=[("en", "Falafel")]),
    "bigeonchijeukeikeu": dict(q=["Vegan cheesecake"]),
    "chaesomandu": dict(q=["Vegetable dumpling", "Jiaozi"], w=[("en", "Jiaozi")]),
    "bigeonpaenkeikeu": dict(q=["Vegan pancake", "Pancake"], w=[("en", "Pancake")]),
    "tempeseuteikeu": dict(q=["Tempeh"], w=[("en", "Tempeh")]),
    "bigeonburito": dict(q=["Burrito"], w=[("en", "Burrito")]),
    "bigeondoenjangguk": dict(q=["Doenjang-guk", "된장국"], w=[("en", "Doenjang-guk"), ("ko", "된장국")]),
    "sigeumchiseumudi": dict(q=["Green smoothie", "Smoothie"], w=[("en", "Smoothie")]),
    "bigeonrajanya": dict(q=["Vegetarian lasagna", "Lasagna"], w=[("en", "Lasagna")]),
    "dubuddoddiarol": dict(q=["Tofu wrap"]),
    "kongbokeumbap": dict(q=["Fried rice"], w=[("en", "Fried rice")]),
    # 건강식단
    "saleungyeransaelreodeu": dict(q=["Egg salad"], w=[("en", "Egg salad")]),
    "jeotansuhwamulbokeum": dict(q=["Stir-fried vegetables", "Vegetable stir fry"], w=[("en", "Stir frying")]),
    "gonyakbokeumbap": dict(q=["Konjac rice", "Konjac"]),
    "boribapjeongsik": dict(q=["Barley rice", "Boribap"], w=[("ko", "보리밥"), ("en", "Barley")]),
    "kwinoabol": dict(q=["Quinoa salad", "Buddha bowl"], w=[("en", "Quinoa")]),
    "proteinShake": dict(q=["Protein shake"], w=[("en", "Protein shake")]),
    "creatine": dict(q=["Creatine"], w=[("en", "Creatine")]),
    "dubusaelreodeubol": dict(q=["Tofu salad"]),
    # 디저트·간식
    "jelrato": dict(q=["Gelato"], w=[("en", "Gelato")]),
    "tapiokapuding": dict(q=["Tapioca pudding"], w=[("en", "Tapioca pudding")]),
    "kokoahatchoko": dict(q=["Hot chocolate"], w=[("en", "Hot chocolate")]),
    "seukonseteu": dict(q=["Scone"], w=[("en", "Scone")]),
}


# ── 다시 찾을 요리의 검색어 (검수에서 사진이 딴 것이거나 품질이 낮았던 것) ──
FIX = {
    "ikageso": dict(q=["ゲソ", "いかげそ", "Fried squid tentacles"], w=[("ja", "ゲソ")]),
    "kwateuroporeumaji": dict(q=["Pizza ai quattro formaggi", "Quattro Formaggi pizza", "Quattro formaggi"], w=[("it", "Pizza ai quattro formaggi")]),
    "kaijjyao": dict(q=["Khai jiao", "ไข่เจียว", "Thai omelette"], w=[("th", "ไข่เจียว"), ("en", "Khai jiao")]),
    "kaoniao": dict(q=["Khao niao", "Sticky rice basket", "ข้าวเหนียว"], w=[("en", "Glutinous rice")]),
    "kangkung": dict(q=["Tumis kangkung", "Kangkung goreng", "Stir fried water spinach"]),
    "migorengjawa": dict(q=["Mie goreng jawa", "Bakmi jawa goreng", "Mie jawa"]),
    "sambareu": dict(q=["Sambar (dish)", "Sambar with rice", "Sambhar"], w=[("en", "Sambar (dish)")]),
    "kichuri": dict(q=["Khichdi plate", "Khichuri dish", "Moong dal khichdi"], w=[("en", "Khichdi")]),
    "mireuchikasalra": dict(q=["Mirchi ka salan", "Mirchi salan Hyderabadi"]),
    "rajeuma": dict(q=["Rajma curry", "Rajma chawal", "Rajma"], w=[("en", "Rajma")]),
    "batinda": dict(q=["Baati", "Bati curry", "Dal baati"], w=[("en", "Baati")]),
    "beurikeu": dict(q=["Tunisian brik", "Brik à l'œuf", "Brik tunisien"], w=[("en", "Brik")]),
    "asyuresyute": dict(q=["Aşure", "Ashure pudding", "Noah's pudding"], w=[("en", "Ashure")]),
    "jatareumandu": dict(q=["Manti (food)", "Manti dumplings", "Mantı"], w=[("en", "Manti (food)")]),
    "kupeuta": dict(q=["Kufteh", "Kufta kebab", "Köfte"]),
    "halba": dict(q=["Halva sesame", "Tahini halva", "Halva"]),
    "halrumigui": dict(q=["Grilled halloumi", "Halloumi cheese grilled", "Halloumi"]),
    "seutipado": dict(q=["Stifado beef stew", "Stifado", "Greek beef stew"], w=[("el", "Στιφάδο")]),
    "paninikapeureje": dict(q=["Panini sandwich", "Caprese sandwich grilled", "Panini"]),
    "petagui": dict(q=["Feta psiti", "Baked feta", "Grilled feta cheese"]),
    "rabeura": dict(q=["Labra (food)", "Bengali labra"]),
    "toreutiyasupeu": dict(q=["Sopa de tortilla", "Tortilla soup bowl", "Aztec soup"]),
    "chaupa": dict(q=["Chalupa (food)", "Chalupa mexicana", "Chalupa"]),
    "seulropijo": dict(q=["Sloppy joe sandwich", "Sloppy Joe"]),
    "bipeujeoki": dict(q=["Beef jerky strips", "Jerky strips", "Beef jerky"]),
    "boteunudeul": dict(q=["Boat noodle soup", "Kuay teow reua", "ก๋วยเตี๋ยวเรือ"]),
    "mubbi": dict(q=["Moo ping", "หมูปิ้ง", "Thai grilled pork skewers"]),
    "kosyari": dict(q=["Koshari dish", "Koshary plate", "Kushari"]),
    "makeulrube": dict(q=["Maqluba (food)", "Maqloubeh", "Maqluba"]),
    "mireujagasemmi": dict(q=["Mirza Ghasemi", "Mirza ghasemi dish"]),
    "tamalre": dict(q=["Tamales", "Tamal (food)", "Tamale dish"]),
    "toseutada": dict(q=["Tostada (food)", "Mexican tostada", "Tostada"]),
    "konggarujeon": dict(q=["Konggaru", "Roasted soybean powder pancake"]),
    "saleungyeransaelreodeu": dict(q=["Egg salad bowl", "Egg salad"]),
    "gonyakbokeumbap": dict(q=["Konjac fried rice", "Konjac rice"]),
    "taiyaki": dict(q=["Taiyaki fish", "たい焼き", "Taiyaki"], w=[("ja", "たい焼き")]),
    "mien": dict(q=["Miến gà", "Vietnamese glass noodle soup", "Miến"]),
    "molrokia": dict(q=["Molokhia stew", "Molokhia soup", "ملوخية"], w=[("en", "Molokhia")]),
    "harisachikin": dict(q=["Harissa chicken", "Chicken with harissa"]),
    "beikeonchijeupeurai": dict(q=["Cheese fries", "Bacon cheese fries"]),
    "bigeonrajanya": dict(q=["Vegetable lasagna", "Lasagna vegetarian"]),
    "proteinShake": dict(q=["Protein shake glass", "Protein shake"]),
    "kokoahatchoko": dict(q=["Hot chocolate cup", "Hot cocoa", "Hot chocolate"]),
    "nyubeogeu": dict(q=["Lobster Newberg", "Lobster Newburg"]),
    "ebitenpura": dict(q=["Ebi tempura", "エビ天ぷら", "Shrimp tempura"], w=[("ja", "天ぷら")]),
    "chapati": dict(q=["Chapati", "Roti chapati"], w=[("en", "Chapati")]),
    "kabeusa": dict(q=["Kabsa", "Kabsah"], w=[("en", "Kabsa")]),
    "sambareuraiseu": dict(q=["Sambar rice", "Sambar sadam"]),
    "menudo": dict(q=["Menudo (soup)", "Mexican menudo"], w=[("en", "Menudo (soup)")]),
    "creatine": dict(q=["Creatine powder", "Creatine"]),
    "seukonseteu": dict(q=["Scones", "Scone with jam and cream", "Cream tea"], w=[("en", "Scone")]),
}
TERMS.update(FIX)

if __name__ == "__main__":
    main()
