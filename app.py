import base64
import collections
import copy
import hashlib
import hmac
import json
import math
import os
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, redirect, request, send_from_directory

try:
    import data_mod
except Exception:
    data_mod = None

try:
    from deliv_rules import deliv_of
except Exception:                      # 배포본에 규칙 파일이 없어도 앱은 뜨게
    def deliv_of(name, idtype="", cuisine=""):
        return [8000, 12000]


# ── 레시피 출처 표기 ────────────────────────────────────────────
# 화면·API 어디에도 외부 레시피 사이트 이름과 원문 링크를 내보내지 않는다(태진님 지시).
# 유튜브 100만+ 근거는 영상 배지(video)로 따로 보여 주므로 여기서는 자체 검증 표기만 남긴다.
# 감출 이름은 글자로 적지 않고 유니코드로 둔다(코드·화면 어디에도 그 글자가 남지 않게).
HIDE_SRC = "\ub9cc\uac1c\uc758\ub808\uc2dc\ud53c"
HIDE_HOST = "10000recipe.com"
VERIFY_LABEL = "밥값 레시피 검증"


def r10(v):
    """10원 단위 half-up 반올림 — 화면 JS Math.round(v/10)*10 과 같은 결과.
    (Python round 는 2.5→2 짝수 반올림이라 서버·화면 1인분 값이 10원씩 달라지던 것 통일, 2026-12-24)"""
    try:
        return int(math.floor(float(v) / 10.0 + 0.5)) * 10
    except Exception:
        return 0


def _hidden_ref(r):
    return HIDE_SRC in str(r.get("s") or "") or HIDE_SRC in str(r.get("site") or "") \
        or HIDE_HOST in str(r.get("u") or "") or HIDE_HOST in str(r.get("url") or "")


def refs_out(refs):
    """ref 목록에서 감출 출처는 이름만 남기고 원문 링크·리뷰수를 지운다."""
    out = []
    for r in (refs or []):
        if not isinstance(r, dict):
            continue
        out.append({"s": VERIFY_LABEL} if _hidden_ref(r) else r)
    return out


def image_from_out(d):
    """사진 출처 — 감출 출처면 비워서 화면에 표기·링크가 남지 않게 한다."""
    src = d.get("image_from") or {}
    if HIDE_SRC in str(src.get("site") or "") or HIDE_HOST in str(src.get("url") or ""):
        return {}
    return src


# ── v75: 화면에는 우리 사진(/static/)만 · 유튜브 설명 원문 내림 · 임베드 차단 영상 컷 ─────
IMG_OK_PREFIX = "/static/"


def img_out(u):
    """v75: 우리 사진(/static/)만 내려보낸다. 외부 핫링크(만개 recipe1.ezmember.co.kr·위키 등)는 빈 값."""
    u = str(u or "")
    return u if u.startswith(IMG_OK_PREFIX) else ""


_V75 = {"desc": None, "block": None, "embed": None, "at": 0.0}


def _v75_load():
    now = datetime.now(KST).timestamp()
    if _V75["desc"] is None or now - _V75["at"] > 3600:
        _V75["desc"] = _read_json("dish_desc.json") or {}
        _V75["block"] = set((_read_json("yt_text_block.json") or {}).get("step_keys") or [])
        _V75["embed"] = set((_read_json("yt_embed_blocked.json") or {}).get("vids") or [])
        _V75["at"] = now
    return _V75


def desc_of(k, long=False):
    d = (_v75_load()["desc"] or {}).get(str(k or "")) or {}
    return d.get("detail" if long else "card") or ""


def yt_text_blocked(k):
    return str(k or "") in (_v75_load()["block"] or set())


# ── v76: 노출 제외(visibility.json) — 데이터는 그대로 두고 목록·검색·사이트맵에서만 뺀다 ──
_VIS = {"set": None, "at": 0.0}


def hidden_set():
    now = datetime.now(KST).timestamp()
    if _VIS["set"] is None or now - _VIS["at"] > 3600:
        d = _read_json("visibility.json") or {}
        _VIS["set"] = set(str(x) for x in (d.get("hidden") or []))
        _VIS["at"] = now
    return _VIS["set"]


def is_hidden(k):
    return str(k or "") in hidden_set()





app = Flask(__name__)


@app.before_request
def _force_custom_domain():
    """예전 주소(babgap.onrender.com)로 들어오면 공식 도메인(babgap.app)으로 301 이동."""
    host = (request.host or "").split(":")[0].lower().strip(".")
    if host == "babgap.onrender.com" or host.endswith(".onrender.com"):
        qs = request.query_string.decode("utf-8", "ignore")
        target = "https://babgap.app" + request.path + (("?" + qs) if qs else "")
        return redirect(target, code=301)

@app.after_request
def _scrub_sources(resp):
    """JSON 응답 어디에도 감출 출처 이름·원문 링크가 남지 않게 마지막으로 걸러 낸다."""
    try:
        if resp.mimetype == "application/json" and resp.status_code < 400:
            body = resp.get_data(as_text=True)
            if HIDE_SRC in body or HIDE_HOST in body:
                body = body.replace(HIDE_SRC, VERIFY_LABEL)
                body = re.sub(r"https?://(?:www\.)?10000recipe\.com[^\"\\s]*", "", body)
                resp.set_data(body)
    except Exception:
        pass
    try:
        if request.path.startswith("/static/dish_imgs/") and resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    except Exception:
        pass
    return resp



DATA_DIR = os.environ.get("DATA_DIR", ".")
HOMELIFE_CACHE = os.path.join(DATA_DIR, "homelife.json")
LIVE_PRICES = os.path.join(DATA_DIR, "data", "live_prices.json")
KST = timezone(timedelta(hours=9))

LPTAG = "AF0945470"
# v89.15 (2026-12-25): 공용 메인 링크(jz0sMaaSBg) 폐기 — 상품 링크가 없으면 빈 값으로 두고(버튼 숨김)
# 공용 홈 링크로 fallback하지 않는다. 상품 링크는 쿠팡 파트너스 실 API의 AFFSDP 직링크만 쓴다.
COUPANG_LINK = ""

# ── v89.5: 물값 0원 원칙 — 순수 물은 금액에 포함하지 않는다 (2026-12-24 태진님 지시) ──
# 물·생수·얼음처럼 돈을 들이지 않고 쓰는 재료. 육수·설탕물·소금물·녹말물·김치국물 같은
# 조리용 혼합물은 넣지 않는다. 쌀뜨물·표고불린물은 예전부터 0원이던 조리 부산물이라 함께 0원 유지.
WATER_FREE = ("물", "생수", "수돗물", "정수물", "찬물", "냉수", "온수", "뜨거운물",
              "따뜻한물", "미지근한물", "끓는물", "식힌물", "얼음물", "얼음", "쌀뜨물", "표고불린물")


def is_water_free(name):
    """순수 물(0원 고정 재료)인지 — 공백을 뺀 이름이 WATER_FREE 에 있으면 True."""
    n = re.sub(r"\s+", "", str(name or ""))
    return bool(n) and n in WATER_FREE

# ── v89.8: 집에서 공짜로 나오는 국물·김치국물·표고불린물·육수만 재료 목록·장보기 합계에서 뺀다 (태진님 12-24 지시) ──
# v89.66: 코인육수·멸치육수·다시마육수·사골육수·닭육수·냉면육수·육수팩 등 쿠팡에서 실제로 사는 육수 제품까지
#         통째로 빠지던 버그 수정 — '…육수' 로 끝나는 이름을 일괄 제외하지 않고 진짜 무료인 이름만 남긴다.
SOUP_FREE = ("국물", "김치국물", "표고불린물", "육수")


def is_soup_free(name):
    """무료 국물류(국물·김치국물·김칫국물·표고불린물·육수) — 0원이 아니라 항목 자체를 재료 목록에서 뺀다."""
    n = re.sub(r"\s+", "", str(name or ""))
    if not n:
        return False
    return n in SOUP_FREE or n.endswith("국물")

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
_PART_CACHE = {}


def _parts(prefix):
    """embed.py가 쪼개 둔 모듈을 모두 읽어 하나의 목록으로 만든다.

    기동할 때 전부 올리면 메모리를 그대로 쓰므로, 실제로 필요할 때만 읽고 캐시한다.
    """
    if prefix in _PART_CACHE:
        return _PART_CACHE[prefix]
    out = []
    try:
        names = importlib.import_module(f"data_{prefix}").PARTS
    except Exception as e:
        _PART_ERR[prefix] = f"PARTS {e!r}"
        _PART_CACHE[prefix] = out
        return out
    for n in names:
        try:
            out += getattr(importlib.import_module(n), "ITEMS", [])
        except Exception as e:
            _PART_ERR[n] = repr(e)
    _PART_CACHE[prefix] = out
    return out


# <<MENU_INDEX>>
# ── 1만 개 요리: 인덱스만 상주, 상세(재료·조리순서)는 조각을 그때 읽는다 ──
# 구조: docs/만개확장_초기화방지_설계.md 2절
#   data/menu_index.json        k·이름·분류·주재료·재료명·사진·1인분값 (기동 시 1회)
#   data/menu_0..10.json        요리 전체(재료·조리순서), 11조각
MENU_PARTS = int(os.environ.get("MENU_PARTS", "11"))
CHUNK_LIMIT = int(os.environ.get("CHUNK_LIMIT", "3"))
_IDX = {"rows": None, "by_k": None}
_CHUNKS = collections.OrderedDict()
_LEGACY = {"menu": None}


def _per_serving(d):
    """재료비 합계 → 1인분 값(10원 단위)."""
    total = sum(int(i.get("cost") or 0) for i in (d.get("items") or []))
    serv = d.get("servings") or 2
    if not total or not serv:
        return 0
    return r10(total / float(serv))


def _row_of(d):
    """요리 하나 → index 행(목록·검색·순위에 필요한 것만)."""
    row = {
        "k": d.get("k"),
        "name": d.get("name"),
        "cuisine": d.get("cuisine") or "",
        "main": d.get("main") or [],
        "ing": d.get("ing") or [],
        "idtype": d.get("idtype") or "",
        "image": img_out(d.get("image")),
        "image_t": img_out(d.get("image_t")),
        "per": _per_serving(d),
        "steps": len(d.get("steps") or []),
        "tools": len(d.get("tools") or []),
        "ref": ((d.get("ref") or [{}])[0].get("s") if d.get("ref") else "") or "",
        "servings": d.get("servings") or 2,
        "has_items": bool(d.get("items")),
        "c": None,
    }
    if d.get("alias"):
        row["alias"] = d["alias"]
    if d.get("generated"):
        row["generated"] = True
    return row


def menu_rows():
    """index 행 목록. 첫 호출 때 한 번만 읽는다(2~5MB, 이후 상주)."""
    if _IDX["rows"] is not None:
        return _IDX["rows"]
    rows = _read_json("menu_index.json")
    if not isinstance(rows, list) or not rows:
        rows = [_row_of(d) for d in _legacy_menu()]
    for _r in rows:                      # v75: 외부 핫링크 사진 주소는 index 단계에서 지운다
        if not str(_r.get("image") or "").startswith(IMG_OK_PREFIX):
            _r["image"] = ""
        if not str(_r.get("image_t") or "").startswith(IMG_OK_PREFIX):
            _r["image_t"] = ""
    _IDX["rows"] = rows
    return rows


def menu_by_k():
    if _IDX["by_k"] is None:
        _IDX["by_k"] = {str(r.get("k")): r for r in menu_rows() if r.get("k")}
    return _IDX["by_k"]


def _legacy_menu():
    """조각 파일이 없을 때 쓰는 옛 단일 파일(menu.json → 임베딩). 필요할 때만 읽는다."""
    if _LEGACY["menu"] is None:
        _LEGACY["menu"] = _read_json("menu.json") or _parts("menu")
    return _LEGACY["menu"]


def _chunk(c):
    """조각 1개(요리 960여 개)를 읽어 k→요리 로 둔다. 최근 CHUNK_LIMIT개만 유지(LRU)."""
    try:
        c = int(c)
    except Exception:
        return {}
    got = _CHUNKS.get(c)
    if got is not None:
        _CHUNKS.move_to_end(c)
        return got
    rows = _read_json("menu_%d.json" % c) or []
    got = {str(x.get("k")): x for x in rows if isinstance(x, dict)}
    _CHUNKS[c] = got
    while len(_CHUNKS) > max(1, CHUNK_LIMIT):
        _CHUNKS.popitem(last=False)
    return got


def dish_by_k(k):
    """k로 요리 전체(재료·조리순서)를 찾는다. 없으면 None."""
    k = str(k or "").strip()
    if not k:
        return None
    gen = generated()
    if k in gen:
        return gen[k]
    row = menu_by_k().get(k)
    if row is not None and row.get("c") is not None:
        d = _chunk(row["c"]).get(k)
        if d:
            return d
    for d in _legacy_menu():
        if str(d.get("k")) == k:
            return d
    return None


def chunk_stats():
    """지금 메모리에 들고 있는 조각 (진단용)."""
    return list(_CHUNKS.keys())
# <</MENU_INDEX>>
# <</EMBEDDED_DATA>>


# ── 오늘 가격(밥값 수집분) ────────────────────────────────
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
        if is_water_free(row.get("n")) or is_soup_free(row.get("n")):
            # v89.5 물 0원 고정 · v89.8 물·국물·육수는 재료 목록·장보기 합계에서 아예 뺀다(태진님 지시)
            continue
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
                # 2026-12-16: 1팩 가격으로 자르던 상한을 풀었다(감자 1kg을 500g 값으로
                # 계산해 5,290원으로 보이던 오류). 쓴 만큼 값을 매긴다.
                row["cost"] = max(10, r10(price * g / pg))
        elif row.get("price"):
            row.setdefault("src", "ref")
        # v89: '상품 보기' 링크는 쿠팡 파트너스 오픈API 인기 상품(캐시) 우선. 없으면 기존 링크 그대로.
        # v89.4: 링크뿐 아니라 상품명·가격·사진·규격까지 같은 상품으로 맞춘다.
        # v89.14 (2026-12-24): 가격·규격을 갈아끼운 뒤에는 아래에서 cost 를 같은 기준으로 다시 계산한다.
        _pu = _popular_of(row.get("n"))
        if _pu and _pu.get("url") and _pop_hit(row.get("n"), _pu.get("prod")):
            row["url"] = _pu["url"]
            if _pu.get("prod"):
                row["prod"] = _pu["prod"]
            if _pu.get("price"):
                row["price"] = _pu["price"]
            if _pu.get("img"):
                row["img"] = _pu["img"]
            _sp = _pop_spec(_pu.get("prod"))
            if _pu.get("pack_g"):          # v89.10: 캐시에 적어 둔 규격을 우선(골뱅이 600g 세트 등)
                row["pack"] = _pu.get("pack") or _spec_text(float(_pu["pack_g"]), "g")
                row["pack_g"] = int(round(float(_pu["pack_g"])))
            elif _sp:
                row["pack"] = _spec_text(_sp[0], _sp[1])
                row["pack_g"] = int(round(_sp[0]))
            if row.get("img"):
                row["cands"] = [{"img": row["img"], "url": row["url"], "prod": row.get("prod") or "",
                                 "price": row.get("price"), "pack": row.get("pack") or ""}]
            row["pop_prod"] = _pu.get("prod") or ""
            row["pop_price"] = _pu.get("price")
        # v89.14 (2026-12-24): 표시 팩가·규격이 바뀐 뒤 원가를 같은 가격 기준으로 다시 계산한다.
        #   · 원가 = 표시 팩가 × 사용량 ÷ 규격  (이전에는 인기상품 적용 뒤에도 옛 live 가격의 cost 가 남아
        #     1,749종에서 1인분 값과 장보기 총액이 서로 다른 가격 기준으로 계산됐다)
        #   · 한 팩으로 모자라는 항목(gu > pack_g)은 ceil(gu/pack_g)팩 기준으로 규격·가격을 함께 키운다
        #     → 원가 > 팩가(COST_GT_PRICE) 0건 · 규격 부족으로 1팩 가격만 내는 오류 제거
        #   · 참고 단가(src=ref)만 있는 재료도 같은 기준으로 맞춘다 (예: 아롱사태 750g을 500g 팩가으로 계산하던 것)
        if row.get("price") and row.get("pack_g"):
            try:
                _g = float(row.get("gu") or 0)
                _pg = float(row.get("pack_g") or 0)
            except Exception:
                _g = _pg = 0.0
            if _g > 0 and _pg > 0 and row.get("price"):
                _packs = max(1, int(math.ceil(_g / _pg - 1e-9)))
                if _packs > 1:
                    row["price"] = int(row["price"]) * _packs
                    row["pack_g"] = int(round(_pg * _packs))
                    _lbl = str(row.get("pack") or _spec_text(_pg, "g"))
                    if not re.search(r"[×xX]\s*\d+\s*$", _lbl):
                        row["pack"] = "%s×%d" % (_lbl, _packs)
                    row["packs"] = _packs
                    _pg = float(row["pack_g"])
                row["cost"] = max(10, r10(float(row["price"]) * _g / _pg))
        # v89.8: 튀김용 식용유는 한 병을 다 먹는 게 아니라 흡수분만 쓴다(흡수율 20% 기준)
        #   예: 고추마늘치킨·꿔바로우의 '식용유 1.8L(튀김용)' 7,960원 → 1,590원
        if str(row.get("n") or "") == "식용유" and float(row.get("gu") or 0) >= 500 and row.get("cost") is not None:
            row["cost"] = max(10, r10(int(row["cost"]) * 0.2))
        out.append(row)
    return out


def _pop_hit(name, prod):
    """v89.10: 인기 상품이 그 재료의 상품인지 — coupang_popular.kw_hit 한 곳에서 판정한다(금지어·동의어 포함)."""
    try:
        import coupang_popular
        return coupang_popular.kw_hit(name, prod)
    except Exception:
        import unicodedata

        def _plain(s):
            s = unicodedata.normalize("NFKC", str(s or ""))
            for ch in "()[]/,·":
                s = s.replace(ch, " ")
            return s
        qn = "".join(_plain(name).split()).lower()
        pn = "".join(_plain(prod).split()).lower()
        if not qn or not pn:
            return False
        return qn in pn


def _pop_ok(name, prod, kind=None):
    """v89.14 (2026-12-24): 인기 상품이 그 재료·도구의 가정용 상품인지 —
    kw_hit + 전수감사 기준(규격 미표기·카테고리 상한·금지어·도구 규격 불일치)을 함께 통과해야 한다."""
    try:
        import coupang_popular as _cp
        if not _cp.kw_hit(name, prod):
            return False
        return not _cp.household_issues(name, prod, 1, kind=kind, rocket=True)
    except Exception:
        return _pop_hit(name, prod)


def _popular_of(name):
    """쿠팡 파트너스 인기 상품 캐시(data/coupang_popular.json) 조회 — 없으면 None."""
    try:
        import coupang_popular
        return coupang_popular.lookup(name)
    except Exception:
        return None


# v89.4: 인기 상품 이름에서 팩 규격(g·ml)을 읽어 표시 규격(pack)을 그 상품에 맞춘다.
_POP_QTY = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)", re.I)


def _pop_grams(v, u):
    return float(v) * (1000.0 if u.lower() in ("kg", "l") else 1.0)


def _pop_spec_one(s):
    """상품명 한 덩어리 → (총량, 'g'|'ml') 또는 None. '500g * 4팩' → (2000, 'g')."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\s*[*x×]\s*(\d+)", s, re.I)
    if m:
        kind = "ml" if m.group(2).lower() in ("ml", "l") else "g"
        return _pop_grams(m.group(1), m.group(2)) * int(m.group(3)), kind
    found = _POP_QTY.findall(s)
    if not found:
        return None
    vals = [_pop_grams(a, b) for a, b in found]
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


def _pop_spec(prod):
    """인기 상품명 → (총량, 'g'|'ml') 예: '... 3kg(소), 1박스' → (3000, 'g'). 못 읽으면 None."""
    s = str(prod or "")
    # v89.10: '중+대' 같은 크기 표기를 묶음 '+' 로 오인해 1kg 을 2kg 으로 읽던 버그 수정
    s = re.sub(r"(?<=[가-힣])\+(?=[가-힣])", " ", s)
    if "+" in s:
        parts = [p for p in s.split("+") if _POP_QTY.search(p)]
        if len(parts) > 1:
            tot = 0.0
            kind = None
            for p in parts:
                sp = _pop_spec_one(p)
                if not sp:
                    return None
                tot += sp[0]
                kind = sp[1]
            return tot, (kind or "g")
    return _pop_spec_one(s)


def _spec_text(amount, kind):
    """(3000,'g')→'3kg', (1680,'ml')→'1680ml'."""
    if kind == "ml":
        if amount >= 1000 and amount % 100 == 0:
            return "%gL" % (amount / 1000.0)
        return "%gml" % amount
    if amount >= 1000:
        return "%gkg" % (amount / 1000.0)
    return "%gg" % amount


# ── 없는 요리는 그 자리에서 만든다 (온디맨드) ──────────────────
# 생성분은 재배포해도 사라지지 않도록 외부(GitHub 저장소)에 원본을 둔다.
# 환경변수에 토큰이 없으면 조용히 로컬 파일만 쓰고(예전과 같이 동작), 상태는 /api/_store 로 보인다.
#   GH_TOKEN 또는 GITHUB_TOKEN  — repo contents 쓰기 권한 토큰 (Render Environment에만)
#   GH_REPO   기본 rlaxowls1267-png/babgap-data-store — 커뮤니티 글·이용 통계가 들어가는
#             비공개(PRIVATE) 전용 저장소. 공개 저장소(-)에는 커뮤니티·통계 백업을 두지 않는다.
#   GH_BRANCH 기본 data-store  — 본 배포 브랜치(main)가 아닌 저장 브랜치에 커밋해 재배포를 불러일으키지 않는다
GEN_PATH = os.path.join(DATA_DIR, "data", "generated.json")
GEN_PATH_PENDING = os.path.join(DATA_DIR, "data", "generated.pending.json")
GEN_REMOTE_PATH = "data/generated.json"
GH_REPO = os.environ.get("GH_REPO") or "rlaxowls1267-png/babgap-data-store"
GH_TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
GH_BRANCH = os.environ.get("GH_BRANCH") or "data-store"
_GEN = {"at": 0.0, "data": None}
_GEN_LOCK = threading.Lock()
_STORE = {"tried": False, "ok": None, "error": "", "at": "", "saved": 0, "pending": 0}


def _gh_on():
    return bool(GH_TOKEN)


def _gh(method, path, body=None, timeout=8):
    """GitHub REST 호출. 토큰은 헤더에만 쓰고 로그·응답에 남기지 않는다."""
    url = "https://api.github.com" + path
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + GH_TOKEN,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "babgap-app",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "ignore")
    return json.loads(raw) if raw.strip() else {}


def _gh_get_generated():
    """저장 브랜치의 generated.json을 읽는다(재배포 후 복구용). 없으면 None."""
    if not _gh_on():
        return None
    from urllib.parse import quote
    try:
        j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, GEN_REMOTE_PATH, quote(GH_BRANCH, safe="")))
        content = (j or {}).get("content") or ""
        if not content:
            return None
        raw = base64.b64decode(content).decode("utf-8", "ignore")
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception as e:
        _STORE["error"] = "get %r" % (e,)
        return None


def _gh_ensure_branch():
    """저장 브랜치가 없으면 기본 브랜치(main) 끝에서 만든다."""
    from urllib.parse import quote
    try:
        _gh("GET", "/repos/%s/git/ref/heads/%s" % (GH_REPO, quote(GH_BRANCH, safe="")))
        return True
    except Exception:
        pass
    try:
        repo = _gh("GET", "/repos/%s" % GH_REPO)
        base = (repo or {}).get("default_branch") or "main"
        ref = _gh("GET", "/repos/%s/git/ref/heads/%s" % (GH_REPO, quote(base, safe="")))
        sha = ((ref or {}).get("object") or {}).get("sha")
        if not sha:
            return False
        _gh("POST", "/repos/%s/git/refs" % GH_REPO,
            {"ref": "refs/heads/" + GH_BRANCH, "sha": sha})
        return True
    except Exception as e:
        _STORE["error"] = "branch %r" % (e,)
        return False


def _gh_commit(dishes):
    """저장 브랜치의 generated.json에 dishes 를 합쳐 커밋한다(충돌 시 3회 재시도)."""
    from urllib.parse import quote
    now_iso = datetime.now(KST).isoformat()
    for attempt in range(3):
        sha = None
        cur = {}
        try:
            j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, GEN_REMOTE_PATH, quote(GH_BRANCH, safe="")))
            sha = (j or {}).get("sha")
            content = (j or {}).get("content") or ""
            if content:
                cur = json.loads(base64.b64decode(content).decode("utf-8", "ignore")) or {}
        except Exception:
            cur = {}
        if not sha and attempt == 0:
            _gh_ensure_branch()
        merged = dict((cur.get("dishes") or {}))
        merged.update(dishes)
        body = {"message": "밥값: 새로 만든 요리 %d개 저장" % len(dishes),
                "content": base64.b64encode(json.dumps(
                    {"at": now_iso, "dishes": merged, "app": "babgap"},
                    ensure_ascii=False).encode("utf-8")).decode("ascii"),
                "branch": GH_BRANCH}
        if sha:
            body["sha"] = sha
        try:
            _gh("PUT", "/repos/%s/contents/%s" % (GH_REPO, GEN_REMOTE_PATH), body)
            _STORE.update({"ok": True, "error": "", "at": datetime.now(KST).isoformat(),
                           "saved": _STORE.get("saved", 0) + len(dishes), "pending": 0})
            return True
        except Exception as e:
            _STORE["error"] = "put %r" % (e,)
            time.sleep(1.0 + attempt)
    return False


def _queue_remote(dishes):
    """저장은 요청을 붙잡지 않게 백그라운드로 넘긴다. 실패분은 pending 파일에 남긴다."""
    if not _gh_on() or not dishes:
        return

    def run():
        ok = _gh_commit(dishes)
        if not ok:
            try:
                old = _read_json("generated.pending.json") or {}
                d = dict(old.get("dishes") or {})
                d.update(dishes)
                old["dishes"] = d
                json.dump(old, open(GEN_PATH_PENDING, "w", encoding="utf-8"), ensure_ascii=False)
                _STORE["pending"] = len(d)
            except Exception:
                pass

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        pass


def generated():
    # v89.25: 임시 자동 생성(gen_*) 완전 OFF — 로컬·저장소에 옛 데이터가 남아 있어도 어떤 경로로도 노출하지 않는다.
    return {}
    now = datetime.now(KST).timestamp()
    if _GEN["data"] is not None and now - _GEN["at"] < 60:
        return _GEN["data"]
    data = _read_json("generated.json") or {}
    dishes = data.get("dishes", data if isinstance(data, dict) else {})
    # 로컬이 비어 있으면(재배포 직후) 저장소 원본에서 복구한다
    if not dishes and _gh_on() and not _STORE["tried"]:
        _STORE["tried"] = True
        remote = _gh_get_generated()
        if remote and (remote.get("dishes")):
            dishes = remote["dishes"]
            try:
                with open(GEN_PATH, "w", encoding="utf-8") as f:
                    json.dump(remote, f, ensure_ascii=False)
            except Exception:
                pass
            _STORE.update({"ok": True, "error": ""})
    if not dishes:
        pend = _read_json("generated.pending.json") or {}
        if pend.get("dishes"):
            dishes = pend["dishes"]
    _GEN["data"] = dishes if isinstance(dishes, dict) else {}
    _GEN["at"] = now
    return _GEN["data"]


def save_generated(k, dish):
    # v89.25: 임시 자동 생성(gen_*) 완전 OFF — 로컬·저장소 어디에도 저장하지 않는다.
    return
    with _GEN_LOCK:
        data = _read_json("generated.json") or {"dishes": {}}
        data.setdefault("dishes", {})[k] = dish
        data["at"] = datetime.now(KST).isoformat()
        try:
            with open(GEN_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            _GEN["data"] = data["dishes"]
            _GEN["at"] = datetime.now(KST).timestamp()
            _MAINIDX["idx"] = None
        except Exception:
            pass
    _queue_remote({k: dish})


# ── 이용 인사이트 (익명 집계 · 초기화 방지 저장) ──────────────────
# 브라우저가 보내는 익명 이벤트(페이지 진입·검색·요리 조회·쿠팡 제휴 클릭·공유/설치)를
# 날짜별로 모아 data-store 브랜치의 analytics/YYYY-MM-DD.json 에 병합 저장한다.
# IP·원문 UA·개인 식별 정보는 저장하지 않는다(익명 방문 ID는 날짜별 솔트 해시로만 보관).
ANALYTICS_REMOTE_DIR = "analytics"
ANALYTICS_LOCAL_DIR = os.path.join(DATA_DIR, "data", "analytics")
ANALYTICS_PENDING = os.path.join(DATA_DIR, "data", "analytics_pending.json")
ANALYTICS_FLUSH_EVENTS = int(os.environ.get("ANALYTICS_FLUSH_EVENTS", "8"))
ANALYTICS_FLUSH_SECONDS = int(os.environ.get("ANALYTICS_FLUSH_SECONDS", "20"))
ANALYTICS_MAX_IDS = int(os.environ.get("ANALYTICS_MAX_IDS", "50000"))
_AN_CLICK_TYPES = ("low", "pop", "tool", "conv", "other")
_AN_EVENT_NAMES = {"share_card", "install_click", "install_accept", "install_share",
                   "install_copy", "conv_open", "story_open"}
_AN_BOT_RE = re.compile(
    r"(?:googlebot|bingbot|yandexbot|baiduspider|duckduckbot|applebot|slurp|crawler|spider|"
    r"facebookexternalhit|facebot|twitterbot|linkedinbot|telegrambot|discordbot|whatsapp|"
    r"headlesschrome|phantomjs|curl/|wget/|python-requests|python-urllib|go-http-client|"
    r"httpclient|okhttp/|kube-probe|healthcheck|uptime|pingdom|datadog|lighthouse|pagespeed)", re.I)
_AN = {
    "started": False, "lock": threading.Lock(), "flush_lock": threading.Lock(),
    "buf": {}, "events": 0, "last_flush": 0.0, "last_flush_at": "",
    "last_ok": None, "last_error": "", "remote": {}, "insights_cache": {},
    "flushes": 0, "sess_src": {},
}


def _an_blank(date):
    return {
        "date": date, "updated": "",
        "pv": 0, "uv": 0, "sessions": 0,
        "visitors": [], "session_ids": [],
        "search_dish": {}, "search_ing": {}, "search_none": {},
        "dishes": {},
        "clicks": {k: 0 for k in _AN_CLICK_TYPES},
        "click_ing": {k: {} for k in _AN_CLICK_TYPES},
        "click_dish": {},
        "click_dish_type": {k: {} for k in _AN_CLICK_TYPES},
        "events": {}, "share_dish": {},
        "sources": {},
    }


def _an_merge(dst, src):
    """일별 집계(증분)를 누적본에 합친다. dst 를 돌려준다."""
    if not isinstance(src, dict):
        return dst
    dst["pv"] = int(dst.get("pv") or 0) + int(src.get("pv") or 0)
    for lk, ok in (("visitors", "uv"), ("session_ids", "sessions")):
        a = set(dst.get(lk) or [])
        a.update(src.get(lk) or [])
        lst = sorted(a)[:ANALYTICS_MAX_IDS]
        dst[lk] = lst
        dst[ok] = len(lst)
    for key in ("search_dish", "search_ing", "search_none", "click_dish", "events", "share_dish"):
        d = dict(dst.get(key) or {})
        for k, v in (src.get(key) or {}).items():
            d[k] = int(d.get(k) or 0) + int(v or 0)
        dst[key] = d
    clk = dict(dst.get("clicks") or {})
    for k, v in (src.get("clicks") or {}).items():
        clk[k] = int(clk.get(k) or 0) + int(v or 0)
    dst["clicks"] = clk
    for key in ("click_ing", "click_dish_type"):
        cur = {k: dict(v or {}) for k, v in (dst.get(key) or {}).items()}
        for ck, mp in (src.get(key) or {}).items():
            t = cur.setdefault(ck, {})
            for k, v in (mp or {}).items():
                t[k] = int(t.get(k) or 0) + int(v or 0)
        dst[key] = cur
    dd = {k: dict(v) for k, v in (dst.get("dishes") or {}).items()}
    for k, v in (src.get("dishes") or {}).items():
        if not isinstance(v, dict):
            continue
        cur = dd.setdefault(k, {"name": v.get("name") or "", "n": 0})
        cur["n"] = int(cur.get("n") or 0) + int(v.get("n") or 0)
        if v.get("name"):
            cur["name"] = v["name"]
    dst["dishes"] = dd
    srcs = {k: dict(v) for k, v in (dst.get("sources") or {}).items() if isinstance(v, dict)}
    for nm, rw in (src.get("sources") or {}).items():
        if not isinstance(rw, dict) or not nm:
            continue
        cur = srcs.setdefault(nm, {"pv": 0, "visitors": [], "session_ids": [], "clicks": 0})
        cur["pv"] = int(cur.get("pv") or 0) + int(rw.get("pv") or 0)
        cur["clicks"] = int(cur.get("clicks") or 0) + int(rw.get("clicks") or 0)
        for lk, ok in (("visitors", "uv"), ("session_ids", "sessions")):
            a = set(cur.get(lk) or [])
            a.update(rw.get(lk) or [])
            lst = sorted(a)[:ANALYTICS_MAX_IDS]
            cur[lk] = lst
            cur[ok] = len(lst)
    dst["sources"] = srcs
    if src.get("updated"):
        dst["updated"] = src.get("updated")
    return dst


def _an_norm(data, date):
    """원격·로컬 파일의 일별 JSON을 현재 스키마로 정규화한다(빈 키·형식 보정)."""
    out = _an_blank(date)
    if isinstance(data, dict):
        _an_merge(out, data)
        out["date"] = date
        out["batches"] = list(data.get("batches") or [])
        if data.get("updated"):
            out["updated"] = data.get("updated")
    return out


def _an_buf_day(date):
    d = _AN["buf"].get(date)
    if d is None:
        d = _an_blank(date)
        d["batches"] = []
        _AN["buf"][date] = d
    return d


def _an_hash(date, raw):
    if not raw:
        return ""
    return hashlib.sha256((date + "|" + str(raw)).encode("utf-8")).hexdigest()[:16]


def _an_clean(s, n=60):
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(s if s is not None else "")).strip()
    return s[:n]


_AN_SRC_DIRECT = "직접 접속"

# v89.82: utm_source 별칭표 — utm_source 가 있으면 Referer 보다 먼저 이 표로 채널을 정한다.
#   (인스타·틱톡 인앱 브라우저는 Referer 를 지우고 들어오므로 utm_source 가 유일한 단서인 경우가 많다)
_AN_UTM_ALIASES = {
    "threads": "스레드", "thread": "스레드",
    "instagram": "인스타그램", "ig": "인스타그램", "insta": "인스타그램",
    "youtube": "유튜브", "yt": "유튜브", "shorts": "유튜브",
    "tiktok": "틱톡", "tt": "틱톡",
    "blog": "블로그", "naver": "블로그", "tistory": "블로그",
}


def _an_src_token(s, n=48):
    t = re.sub(r"[^0-9a-z._-]+", "", str(s or "").strip().lower())
    return t.strip("._-")[:n]


def _an_src_host(raw):
    raw = str(raw or "").strip()
    if not raw:
        return ""
    try:
        from urllib.parse import urlsplit
        pr = urlsplit(raw if "://" in raw else ("//" + raw))
        h = (pr.hostname or "").lower().strip(".")
        if h:
            return h
    except Exception:
        pass
    return ""


def _an_src_internal(host, req_host=""):
    h = str(host or "").lower().strip(".")
    if not h:
        return False
    if h in ("localhost", "127.0.0.1", "0.0.0.0"):
        return True
    if h == "babgap.onrender.com" or h.endswith(".onrender.com"):
        return True
    if h == "babgap.app" or h.endswith(".babgap.app"):
        return True
    rh = str(req_host or "").split(":")[0].lower()
    if rh and h == rh:
        return True
    if rh.startswith("www.") and h == rh[4:]:
        return True
    return False


def _an_src_from_host(host):
    h = str(host or "").lower().strip(".")
    if not h:
        return ""

    def _dom(d):
        return h == d or h.endswith("." + d)

    if _dom("instagram.com"):
        return "인스타그램"
    if _dom("threads.com") or _dom("threads.net"):
        return "스레드"
    if _dom("youtube.com") or _dom("youtu.be"):
        return "유튜브"
    if _dom("tiktok.com"):
        return "틱톡"
    if _dom("tistory.com"):
        return "블로그"
    if _dom("naver.com"):
        return "네이버"
    if "kakao" in h:
        return "카카오톡"
    if h == "google" or h.startswith("google.") or ".google." in h:
        return "구글"
    # 앱 스킴 주소(android-app://com.instagram.android 등)
    # Threads 앱(com.instagram.barcelona)은 'instagram' 이 들어 있어 인스타보다 먼저 봐야 한다.
    if "barcelona" in h:
        return "스레드"
    if "instagram" in h:
        return "인스타그램"
    if "threads" in h:
        return "스레드"
    if "youtu" in h:
        return "유튜브"
    if "tiktok" in h or "musically" in h:
        return "틱톡"
    if "tistory" in h:
        return "블로그"
    if "naver" in h:
        return "네이버"
    return ""


def _an_src_from_token(tok):
    t = _an_src_token(tok)
    if not t:
        return ""
    t2 = t[4:] if t.startswith("www.") else t
    if t2 in ("ig", "insta", "instagram") or "instagram" in t2:
        return "인스타그램"
    if t2 in ("threads", "thread") or "threads" in t2:
        return "스레드"
    if t2 in ("yt", "youtube", "shorts") or "youtube" in t2 or "youtu.be" in t2:
        return "유튜브"
    if t2 in ("tt", "tiktok") or "tiktok" in t2 or "musically" in t2:
        return "틱톡"
    if t2 in ("blog", "tistory") or "tistory" in t2:
        return "블로그"
    if "naver" in t2:
        return "네이버"
    if "kakao" in t2:
        return "카카오톡"
    if t2 == "google" or t2.startswith("google.") or ".google." in t2:
        return "구글"
    return ""


def _an_classify_source(ref="", utm="", refp="", req_host=""):
    """유입 경로를 채널 이름으로 분류한다.
    utm_source → ref 파라미터 → Referer 순서로 보고, 알려진 채널이 없으면
    첫 번째 외부 값(utm/ref 문자열 또는 호스트명)을 채널로, 아무것도 없으면 '직접 접속'.
    v89.82: utm_source 는 별칭표(_AN_UTM_ALIASES)로 먼저 판정하고(예: utm_source=tt → 틱톡,
    utm_source=shorts → 유튜브, utm_source=naver → 블로그), 모르는 영문 값은
    _an_src_token 으로 소문자·특수문자 제거·48자 제한해 그대로 채널명으로 남긴다.
    """
    fallback = ""
    for kind, raw in (("utm", utm), ("refp", refp), ("ref", ref)):
        raw = str(raw or "").strip()
        if not raw:
            continue
        if kind == "ref" or "://" in raw or "/" in raw:
            h = _an_src_host(raw)
            if not h or _an_src_internal(h, req_host):
                continue
            hit = _an_src_from_host(h)
            if hit:
                return hit
            if not fallback:
                fallback = h[4:] if h.startswith("www.") else h
            continue
        tok = _an_src_token(raw)
        if kind == "utm" and tok in _AN_UTM_ALIASES:
            return _AN_UTM_ALIASES[tok]
        hit = _an_src_from_token(raw)
        if hit:
            return hit
        if not fallback and tok:
            fallback = tok
    return fallback[:48] or _AN_SRC_DIRECT


def _an_src_ctx(src):
    src = src if isinstance(src, dict) else {}
    return (_an_clean(src.get("r"), 300), _an_clean(src.get("u"), 80), _an_clean(src.get("p"), 120))


def _an_src_row(srcs, name):
    row = srcs.get(name)
    if not isinstance(row, dict):
        row = {"pv": 0, "visitors": [], "session_ids": [], "clicks": 0}
        srcs[name] = row
    row.setdefault("visitors", [])
    row.setdefault("session_ids", [])
    return row


def _an_source_pv(day, vh, sh, src_ctx, req_host=""):
    """pv 를 유입 채널별로 집계한다. 같은 세션이 이미 다른 채널로 잡혔으면 첫 채널을 유지한다."""
    srcs = day.setdefault("sources", {})
    name = _AN["sess_src"].get(sh, "") if sh else ""
    if not name and sh:
        for nm, rw in srcs.items():
            if isinstance(rw, dict) and sh in (rw.get("session_ids") or []):
                name = nm
                break
    if not name:
        name = _an_classify_source(*(src_ctx or ("", "", "")), req_host=req_host)
    if sh:
        if len(_AN["sess_src"]) > 200000:
            _AN["sess_src"].clear()
        _AN["sess_src"][sh] = name
    row = _an_src_row(srcs, name)
    row["pv"] = int(row.get("pv") or 0) + 1
    if vh:
        row["visitors"].append(vh)
    if sh:
        row["session_ids"].append(sh)
    for lk, ok in (("visitors", "uv"), ("session_ids", "sessions")):
        lst = sorted(set(row.get(lk) or []))[:ANALYTICS_MAX_IDS]
        row[lk] = lst
        row[ok] = len(lst)
    return name


def _an_source_click(day, sh, src_ctx, req_host=""):
    """쿠팡 클릭을 세션이 잡힌 유입 채널에 더한다."""
    srcs = day.setdefault("sources", {})
    name = _AN["sess_src"].get(sh, "") if sh else ""
    if not name and sh:
        for nm, rw in srcs.items():
            if isinstance(rw, dict) and sh in (rw.get("session_ids") or []):
                name = nm
                break
    if not name:
        name = _an_classify_source(*(src_ctx or ("", "", "")), req_host=req_host)
    row = _an_src_row(srcs, name)
    row["clicks"] = int(row.get("clicks") or 0) + 1
    return name


def _an_apply(day, ev, vid, sid, date, src=None, req_host=""):
    name = str(ev.get("ev") or "").strip()
    src_ctx = _an_src_ctx(src)
    vh = _an_hash(date, "v|" + vid) if vid else ""
    sh = _an_hash(date, "s|" + sid) if sid else ""
    if name == "pv":
        day["pv"] = int(day.get("pv") or 0) + 1
        if vh:
            day["visitors"].append(vh)
            day["uv"] = len(set(day["visitors"]))
        if sh:
            day["session_ids"].append(sh)
            day["sessions"] = len(set(day["session_ids"]))
        r = ev.get("r") if ev.get("r") is not None else src_ctx[0]
        u = ev.get("u") if ev.get("u") is not None else src_ctx[1]
        p = ev.get("p") if ev.get("p") is not None else src_ctx[2]
        _an_source_pv(day, vh, sh, (_an_clean(r, 300), _an_clean(u, 80), _an_clean(p, 120)), req_host)
        return True
    if name == "search":
        q = _an_clean(ev.get("q"), 60)
        if not q:
            return False
        kind = str(ev.get("kind") or "").strip().lower()
        if kind not in ("dish", "ing", "none"):
            kind = "none"
        mp = day.setdefault("search_" + kind, {})
        mp[q] = int(mp.get(q) or 0) + 1
        return True
    if name == "dish":
        k = _an_clean(ev.get("k"), 80)
        nm = _an_clean(ev.get("name"), 60)
        if not k and not nm:
            return False
        k = k or nm
        cur = day.setdefault("dishes", {}).setdefault(k, {"name": nm, "n": 0})
        cur["n"] = int(cur.get("n") or 0) + 1
        if nm:
            cur["name"] = nm
        return True
    if name == "cp":
        ck = _an_clean(ev.get("ck"), 16).lower() or "other"
        if ck not in ("low", "pop", "tool", "conv", "cut", "prod", "reuse", "other"):
            ck = "other"
        clk = day.setdefault("clicks", {})
        clk[ck] = int(clk.get(ck) or 0) + 1
        ing = _an_clean(ev.get("ing") or ev.get("tool") or ev.get("q"), 60)
        if ing:
            mp = day.setdefault("click_ing", {}).setdefault(ck, {})
            mp[ing] = int(mp.get(ing) or 0) + 1
        dish = _an_clean(ev.get("dish"), 60)
        if dish:
            mp = day.setdefault("click_dish", {})
            mp[dish] = int(mp.get(dish) or 0) + 1
            mp = day.setdefault("click_dish_type", {}).setdefault(ck, {})
            mp[dish] = int(mp.get(dish) or 0) + 1
        _an_source_click(day, sh, src_ctx, req_host)
        return True
    if name == "ev":
        en = _an_clean(ev.get("name"), 32).lower()
        if en not in _AN_EVENT_NAMES:
            return False
        mp = day.setdefault("events", {})
        mp[en] = int(mp.get(en) or 0) + 1
        if en == "share_card":
            dish = _an_clean(ev.get("dish"), 60)
            if dish:
                sd = day.setdefault("share_dish", {})
                sd[dish] = int(sd.get(dish) or 0) + 1
        return True
    return False


def _an_bot(ua):
    u = str(ua or "")
    if len(u) < 15:
        return True
    return bool(_AN_BOT_RE.search(u))


def _an_local_path(date):
    return os.path.join(ANALYTICS_LOCAL_DIR, "%s.json" % date)


def _an_local_get(date):
    try:
        with open(_an_local_path(date), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _an_local_put(date, day):
    try:
        os.makedirs(ANALYTICS_LOCAL_DIR, exist_ok=True)
        p = _an_local_path(date)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(day, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, p)
    except Exception:
        pass


def _an_save_pending_locked():
    try:
        os.makedirs(os.path.dirname(ANALYTICS_PENDING), exist_ok=True)
        tmp = ANALYTICS_PENDING + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"at": datetime.now(KST).isoformat(), "buf": _AN["buf"]},
                      f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, ANALYTICS_PENDING)
    except Exception:
        pass


def _an_clear_pending_locked():
    try:
        if os.path.exists(ANALYTICS_PENDING):
            os.remove(ANALYTICS_PENDING)
    except Exception:
        pass


def _an_boot():
    """서버 시작 후 첫 요청 때 저장 실패분(pending)을 메모리에 되살리고 타이머를 띄운다."""
    if _AN["started"]:
        return
    _AN["started"] = True
    try:
        with open(ANALYTICS_PENDING, encoding="utf-8") as f:
            pend = json.load(f)
        if isinstance(pend, dict) and isinstance(pend.get("buf"), dict):
            with _AN["lock"]:
                for date, day in pend["buf"].items():
                    if isinstance(day, dict):
                        d = _an_buf_day(date)
                        dd = dict(day)
                        dd.pop("batches", None)
                        _an_merge(d, dd)
                        _AN["events"] += max(1, int(day.get("pv") or 0) + sum((day.get("clicks") or {}).values()))
    except Exception:
        pass
    try:
        threading.Thread(target=_an_timer, daemon=True).start()
    except Exception:
        pass


def _an_timer():
    while True:
        time.sleep(max(3, ANALYTICS_FLUSH_SECONDS))
        try:
            with _AN["lock"]:
                do = bool(_AN["buf"]) and (time.time() - _AN["last_flush"] >= ANALYTICS_FLUSH_SECONDS)
            if do:
                _an_flush()
        except Exception:
            pass


def _an_remote_get(date):
    """data-store 브랜치의 analytics/YYYY-MM-DD.json 을 읽는다(없으면 None)."""
    if not _gh_on():
        return None
    from urllib.parse import quote
    rpath = "%s/%s.json" % (ANALYTICS_REMOTE_DIR, date)
    try:
        j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, rpath, quote(GH_BRANCH, safe="")), timeout=8)
    except Exception as e:
        if getattr(e, "code", None) == 404 or "404" in str(e):
            return None
        raise
    content = (j or {}).get("content") or ""
    if not content:
        return None
    try:
        data = json.loads(base64.b64decode(content).decode("utf-8", "ignore"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _an_save_day(date, delta):
    """delta 를 날짜별 파일에 병합 저장한다. GH_TOKEN 있으면 data-store 브랜치, 없으면 로컬 파일."""
    batch = str(delta.get("_batch") or "")
    body_delta = {k: v for k, v in delta.items() if k != "_batch"}
    if not _gh_on():
        cur = _an_norm(_an_local_get(date), date)
        if batch and batch in (cur.get("batches") or []):
            return True
        _an_merge(cur, body_delta)
        cur["date"] = date
        cur["updated"] = datetime.now(KST).isoformat()
        b = list(cur.get("batches") or [])
        if batch:
            b.append(batch)
        cur["batches"] = b[-40:]
        _an_local_put(date, cur)
        return True
    from urllib.parse import quote
    rpath = "%s/%s.json" % (ANALYTICS_REMOTE_DIR, date)
    for attempt in range(3):
        sha = None
        cur = _an_blank(date)
        try:
            j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, rpath, quote(GH_BRANCH, safe="")), timeout=8)
            sha = (j or {}).get("sha")
            content = (j or {}).get("content") or ""
            if content:
                old = json.loads(base64.b64decode(content).decode("utf-8", "ignore"))
                cur = _an_norm(old, date)
        except Exception as e:
            if getattr(e, "code", None) != 404 and "404" not in str(e):
                _AN["last_error"] = "get %r" % (e,)
                time.sleep(0.8 + attempt)
                continue
            # 파일이 아직 없다 — 저장 브랜치가 없으면 만든다
            try:
                _gh_ensure_branch()
            except Exception:
                pass
        if batch and batch in (cur.get("batches") or []):
            return True
        _an_merge(cur, body_delta)
        cur["date"] = date
        cur["updated"] = datetime.now(KST).isoformat()
        b = list(cur.get("batches") or [])
        if batch:
            b.append(batch)
        cur["batches"] = b[-40:]
        body = {
            "message": "밥값: %s 이용 인사이트 저장" % date,
            "content": base64.b64encode(json.dumps(cur, ensure_ascii=False,
                                                    separators=(",", ":")).encode("utf-8")).decode("ascii"),
            "branch": GH_BRANCH,
        }
        if sha:
            body["sha"] = sha
        try:
            _gh("PUT", "/repos/%s/contents/%s" % (GH_REPO, rpath), body, timeout=12)
            _an_local_put(date, cur)
            _AN["remote"][date] = (time.time(), cur)
            return True
        except Exception as e:
            _AN["last_error"] = "put %r" % (e,)
            time.sleep(0.8 + attempt)
    return False


def _an_flush(wait=False):
    """버퍼를 날짜별로 저장한다. 실패분은 버퍼로 되돌려 다음 flush 때 다시 시도한다."""
    if wait:
        _AN["flush_lock"].acquire()
    elif not _AN["flush_lock"].acquire(blocking=False):
        return False
    try:
        with _AN["lock"]:
            if not _AN["buf"]:
                return True
            snapshot = {d: copy.deepcopy(v) for d, v in _AN["buf"].items()}
            _AN["buf"] = {}
            _AN["events"] = 0
        ok_all = True
        for date, delta in snapshot.items():
            delta["_batch"] = os.urandom(6).hex()
            ok = False
            try:
                ok = _an_save_day(date, delta)
            except Exception as e:
                _AN["last_error"] = "save %r" % (e,)
                ok = False
            if not ok:
                ok_all = False
                with _AN["lock"]:
                    cur = _an_buf_day(date)
                    d2 = {k: v for k, v in delta.items() if k != "_batch"}
                    _an_merge(cur, d2)
                    _AN["events"] += 1
            else:
                _AN["remote"].pop(date, None)
                _AN["insights_cache"].clear()
        with _AN["lock"]:
            _AN["last_flush"] = time.time()
            _AN["last_flush_at"] = datetime.now(KST).isoformat()
            _AN["last_ok"] = ok_all
            _AN["flushes"] += 1
            if ok_all:
                _AN["last_error"] = ""
            if _AN["buf"]:
                _an_save_pending_locked()
            else:
                _an_clear_pending_locked()
        return ok_all
    finally:
        _AN["flush_lock"].release()


def _an_flush_async():
    try:
        threading.Thread(target=_an_flush, daemon=True).start()
    except Exception:
        pass


def _an_get_day(date):
    """일별 집계: 원격(또는 로컬) 파일 + 아직 저장 안 된 메모리 버퍼를 합쳐 돌려준다."""
    day = _an_blank(date)
    remote = None
    if _gh_on():
        now = time.time()
        today = datetime.now(KST).strftime("%Y-%m-%d")
        ttl = 3 if date == today else 300
        got = _AN["remote"].get(date)
        if got is not None and now - got[0] < ttl:
            remote = got[1]
        else:
            try:
                remote = _an_remote_get(date)
                _AN["remote"][date] = (now, remote)
            except Exception as e:
                _AN["last_error"] = "insights get %r" % (e,)
                remote = got[1] if got is not None else None
    else:
        remote = _an_local_get(date)
    if remote:
        day = _an_norm(remote, date)
    else:
        loc = _an_local_get(date)
        if loc:
            day = _an_norm(loc, date)
    with _AN["lock"]:
        delta = _AN["buf"].get(date)
        if delta:
            d2 = copy.deepcopy(delta)
            d2.pop("batches", None)
            _an_merge(day, d2)
    return day


_STEP_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|L|개|대|쪽|장|모|마리|큰술|작은술|컵|봉|팩|근|줌)")


def _scale_numbers(text, scale):
    """조리 순서 글 안의 수량을 인분 환산 비율로 고친다(2인분 기준으로 적을 때)."""
    if abs(scale - 1.0) < 1e-6:
        return text

    def rep(m):
        v = float(m.group(1)) * scale
        u = m.group(2)
        nv = round(v) if u in ("g", "ml") and v >= 10 else round(v * 10) / 10.0
        s = ("%.1f" % nv).rstrip("0").rstrip(".")
        return s + u
    return _STEP_UNIT.sub(rep, str(text))


def build_from_recipe(name, q=None):
    """레시피 출처에서 그 요리를 찾아 items/steps 를 만든다. 못 찾으면 None."""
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
        # 인분: 1·2인분은 원본 그대로, 3인분 이상은 2인분으로 비례 환산해 적는다(2026-12-16 확정).
        try:
            orig = int(srcs[0].get("servings") or 0)
        except Exception:
            orig = 0
        if orig >= 3:
            serv, scale = 2, 2.0 / orig
        elif orig in (1, 2):
            serv, scale = orig, 1.0
        else:
            serv, scale = 2, 1.0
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
                v, u = bi.nice(amt[0] * scale, amt[1]), amt[1]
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
            "k": _slug(name), "name": name, "cuisine": "", "servings": serv,
            "main": [i["n"] for i in items[:2]], "ing": [i["n"] for i in items],
            # 조리 단계는 자르지 않는다(예전 8·10단계 상한 때문에 설렁탕 21단계가 잘렸다)
            "items": items, "steps": bi.clean_steps(srcs[0].get("steps") or [], 40) or [name + " 조리법을 정리 중입니다."],
            "tip": "", "deliv": [8000, 12000], "fee": 3000, "est": 1,
            "ref": [{"s": x.get("site"), "t": (x.get("title") or "")[:60], "u": x.get("url"),
                     "r": x.get("reviews") or 0} for x in srcs[:2]],
            "tools": [], "generated": True,
        }
        _img = srcs[0].get("image") or ""
        if _img:
            dish["image"] = _img
            dish["image_t"] = _thumb(_img)
            dish["image_from"] = {"site": srcs[0].get("site") or VERIFY_LABEL,
                                  "title": srcs[0].get("title") or "",
                                  "url": srcs[0].get("url") or ""}
        if scale != 1.0:
            dish["steps"] = [_scale_numbers(s, scale) for s in dish["steps"]]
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
    """(요리 요약 행, 재료) — 예전에는 요리 전체를 돌려줬지만, 1만 개에서는
    index 행(이름·분류·주재료·재료명·사진·1인분값)만 쓴다. 요리 전체는 dish_by_k(k).
    """
    rows = menu_rows()
    gen = generated()
    if gen:
        have = {str(r.get("k")) for r in rows}
        extra = [_row_of(d) for k, d in gen.items() if str(k) not in have]
        if extra:
            rows = list(rows) + extra
    if hidden_set():                      # v76: 노출 제외 목록은 목록·검색·카테고리·관련요리에서 뺀다
        rows = [r for r in rows if not is_hidden(r.get("k"))]
    ing = ingredients()
    return rows, ing


def ingredients():
    """재료 사전(3천 개). 5분 캐시."""
    now = datetime.now(KST).timestamp()
    if _DCACHE["ing"] is not None and now - _DCACHE["at"] < 300:
        return _DCACHE["ing"]
    ing = _read_json("ingredients.json")
    if not isinstance(ing, list) or not ing:
        ing = _parts("ing")
    _DCACHE.update({"at": now, "ing": ing})
    return ing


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


def price_asof():
    """재료 가격을 마지막으로 확인한 날 (YYYY.MM.DD)."""
    try:
        at = (_read_json("live_prices.json") or {}).get("at") or ""
        if at[:4].isdigit():
            return "%s.%s.%s" % (at[0:4], at[5:7], at[8:10])
    except Exception:
        pass
    return ""


_CAL = {"at": 0.0, "data": None}


def calorie_data():
    """v50: 요리별 1인분 칼로리·탄단지 (data/calories.json, 농촌진흥청 국가표준식품성분 DB 10.4).
    모든 재료가 DB에 매핑된 요리만 담겨 있다(미매핑 재료가 하나라도 있으면 항목 자체가 없다)."""
    now = datetime.now(KST).timestamp()
    if _CAL["data"] is not None and now - _CAL["at"] < 3600:
        return _CAL["data"]
    d = _read_json("calories.json") or {}
    _CAL.update({"data": d, "at": now})
    return d


def calorie_of(k):
    """k → [kcal10, carb, protein, fat, [[재료, kcal], ...]] 또는 None."""
    d = calorie_data()
    if not isinstance(d, dict):
        return None
    return (d.get("dishes") or {}).get(str(k or ""))


def item_cost(it):
    if is_water_free(it.get("n")) or is_soup_free(it.get("n")):   # v89.5 물 · v89.8 국물·육수
        return 0
    if it.get("cost") is not None:
        return it["cost"]
    price = it.get("price") or 0
    # v89.8: cost 가 비어 있으면 쓰는 양(gu) × 상품가 / 규격(pack_g) 으로 계산한다
    #   (예전에는 '노두유 3g'·'사천고추 5g' 이 통가격 6,900·20,510원으로 잡혔다)
    try:
        _g, _pg = float(it.get("gu") or 0), float(it.get("pack_g") or 0)
    except Exception:
        _g = _pg = 0.0
    if price and _g > 0 and _pg > 0:
        return max(10, r10(price * _g / _pg))
    u, p = _num(it.get("use")), _num(it.get("pack"))
    if u and p and u[1] == p[1] and p[0] > 0 and price:
        return r10(price * u[0] / p[0])
    return price


def _thumb(url, size="m"):
    """레시피 사진 주소의 작은 판(_m 300x300). 없으면 원본."""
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
        rows = _parts("shows")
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
        dv = d.get("deliv") or deliv_of(d.get("name"), d.get("idtype"), d.get("cuisine"))
        v = show_of(d) or {}
        per = d.get("per") or 0
        rows.append({
            "k": d.get("k"), "name": d.get("name"),
            "per": per,
            "deliv": dv,
            "views": v.get("views") or 0,
            "line": ("한 그릇 %s원 · 배달 %s원" % (format(per, ","), format(int((dv[0] + dv[1]) / 2), ","))) if per else "",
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
        "display_title": str(_display_titles().get(str(d.get("k")) or "") or ""),
        "cuisine": d.get("cuisine", ""),
        "main": d.get("main", []),
        "servings": serv,
        "has_items": bool(items),
        "total": total,
        "per": r10(total / serv) if total else 0,
        "steps": len(d.get("steps") or []),
        "tools": len(d.get("tools") or []),
        "ref": ("" if HIDE_SRC in str((d.get("ref") or [{}])[0].get("s") or "") else ((d.get("ref") or [{}])[0].get("s") if d.get("ref") else "")),
        "image": img_out(d.get("image")),
        "image_t": img_out(d.get("image_t") or _thumb(d.get("image") or "")),
        "desc": desc_of(d.get("k")),
        # v89.48: 다른 채널·다른 레시피의 화제 영상(shows_expanded.json)을 이름 유사성으로 대신 내려주지 않는다.
        #   영상은 요리 자체의 것(쇼츠 기준 video.url == shorts.sid)만 내려주고, 없으면 빈 값(상세는 쇼츠 카드만).
        "video": ({} if (d.get("video") or {}).get("no_embed") else (d.get("video") or {})),
    }


def row_summary(r):
    """index 행(요리 전체를 안 읽어도 되는 요약) → 목록·검색 응답 한 줄.

    한 그릇 값은 분할할 때 prices.json 기준으로 계산해 둔 값을 쓴다. 상세 화면은
    요리를 통째로 읽어 오늘 가격(apply_live)까지 반영해 다시 계산한다.
    """
    serv = r.get("servings") or 2
    per = r.get("per") or 0
    row = {
        "k": r.get("k"),
        "name": r.get("name"),
        "display_title": str(_display_titles().get(str(r.get("k")) or "") or ""),
        "cuisine": r.get("cuisine", ""),
        "main": r.get("main", []),
        "servings": serv,
        "has_items": bool(r.get("has_items", True)),
        "total": per * serv,
        "per": per,
        "steps": r.get("steps") or 0,
        "tools": r.get("tools") or 0,
        "ref": ("" if HIDE_SRC in str(r.get("ref") or "") else (r.get("ref") or "")),
        "image": img_out(r.get("image")),
        "image_t": img_out(r.get("image_t") or _thumb(r.get("image") or "")),
        "desc": desc_of(r.get("k")),
        # v89.48: 이름 기반 화제 영상 fallback 제거 — 요리 자체 video 만
        "video": ({} if (r.get("video") or {}).get("no_embed") else (r.get("video") or {})),
    }
    _cal = calorie_of(r.get("k"))
    if _cal:
        row["kcal"] = _cal[0]
    return row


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


# 이어 해 먹을 요리를 고를 때 주재료로 치지 않는 양념·기본 재료
REL_COND = {
    "소금", "천일염", "물", "설탕", "후추", "후춧가루", "간장", "국간장", "맛간장", "식용유",
    "올리브오일", "참기름", "들기름", "고추장", "된장", "고춧가루", "맛술", "미림", "청주",
    "물엿", "식초", "마늘", "다진마늘", "생강", "다진생강", "전분", "버터", "우유", "꿀",
    "굴소스", "두반장", "춘장", "마요네즈", "커민", "오향", "깨", "통깨", "참깨", "케첩",
    "스리라차",
}

_POP = {"at": 0.0, "map": None}


def pop_map():
    """대중성 점수 — 요리 이름(정규화) → 가산점.

    유튜브 조회 100만이 넘는 영상이 붙은 요리, 홈 순위·대표 집밥 목록에 있는 요리를
    앞세운다. 기본 요리 10,784개 속에 한 번 나오는 창작 요리는 영상도 순위도 없으니 뒤로 밀린다.
    """
    now = datetime.now(KST).timestamp()
    if _POP["map"] is not None and now - _POP["at"] < 600:
        return _POP["map"]
    m = {}
    for key, v in show_index().items():
        try:
            views = int(v.get("views") or 0)
        except Exception:
            views = 0
        if views >= 1000000:
            k = _squash(key)
            m[k] = max(m.get(k, 0), 8 + min(6, views // 5000000))
    for nm in TREND_SEED:
        k = _squash(nm)
        m[k] = max(m.get(k, 0), 9)          # 누구나 찾는 대표 집밥
    for k in _trend_ready():
        m[k] = max(m.get(k, 0), 6)          # 이 앱에서 실제로 찾아본 요리
    _POP.update({"map": m, "at": now})
    return m


def _ing_w(nm):
    """겹침 점수 가중치 — 기본 양념(소금·물·설탕·간장·기름 …)은 0.2,
    대파·양파·마늘 같은 향채는 0.5, 고기·채소 같은 주재료는 1.0으로 센다."""
    k = _squash(nm)
    if k in REL_COND:
        return 0.2
    if k in {"대파", "쪽파", "실파", "양파", "마늘", "다진마늘", "생강", "다진생강",
             "고추", "홍고추", "청양고추", "꽈리고추", "깻잎", "부추"}:
        return 0.5
    return 1.0


_INGTOK = {"at": 0.0, "set": None}
_MULTIIDX = {"at": 0.0, "idx": None}


def _ing_tokens():
    """재료로 인정되는 토큰(정규화) 집합 — 재료 사전 이름·별칭 + 모든 요리의 ing 값."""
    now = datetime.now(KST).timestamp()
    if _INGTOK["set"] is not None and now - _INGTOK["at"] < 300:
        return _INGTOK["set"]
    s = set()
    _, ing = dataset()
    for g in ing:
        for a in [g.get("n")] + list(g.get("alias") or []):
            if a:
                s.add(_squash(a))
    for d in menu_rows():
        for x in (d.get("ing") or []):
            k = _squash(x)
            if k:
                s.add(k)
    _INGTOK.update({"set": s, "at": now})
    return s


def multi_index():
    """요리 행 × (ing 정규화 집합) — 다중 재료 교집합 검색용 역인덱스."""
    now = datetime.now(KST).timestamp()
    if _MULTIIDX["idx"] is not None and now - _MULTIIDX["at"] < 120:
        return _MULTIIDX["idx"]
    menu, _ = dataset()
    idx = [(d, {_squash(x) for x in (d.get("ing") or []) if x}) for d in menu]
    _MULTIIDX.update({"idx": idx, "at": now})
    return idx


def _mcat(c):
    c = (c or "").strip()
    return c if c in ("한식", "양식", "중식", "일식") else "분식·기타"


def _has_batchim(word):
    ch = str(word or "").strip()
    if not ch:
        return False
    o = ord(ch[-1])
    return 0xAC00 <= o <= 0xD7A3 and ((o - 0xAC00) % 28) != 0


def _multi_search(q_raw):
    """v50: 띄어쓰기·쉼표(+)로 이어진 여러 재료의 교집합 검색.
    2개 이상의 재료 토큰이면 응답 dict를, 아니면 None(기존 단일 검색으로)."""
    raw_parts = [p for p in re.split(r"[\s,，、/+]+", q_raw) if p]
    if len(raw_parts) < 2:
        return None
    toks = []
    for p in raw_parts:
        sk = _squash(p)
        if sk and not any(sk == t["k"] for t in toks):
            toks.append({"raw": p.strip(), "k": sk})
    if len(toks) < 2:
        return None
    known = _ing_tokens()
    toks = [t for t in toks if t["k"] in known]
    if len(toks) < 2:
        return None
    keys = [t["k"] for t in toks]
    kset = set(keys)
    matched, partial_by_tok = [], {t["raw"]: [] for t in toks}
    for d, s in multi_index():
        have = sum(1 for k in keys if k in s)
        if have == len(keys):
            matched.append((d, s))
        elif len(keys) == 2 and have == 1:
            # 하나만 들어간 추천 후보 — 그 재료가 주재료(main)인 요리만
            for t in toks:
                if t["k"] in s:
                    mains = {_squash(m) for m in (d.get("main") or [])}
                    if t["k"] in mains:
                        partial_by_tok[t["raw"]].append(d)
                    break

    def _v(d):
        return ((show_of(d) or {}).get("views") or 0)

    def _rank_multi(x):
        d, s = x
        extra = len(s - kset)       # 내 재료 외에 더 필요한 재료 수
        return (-_v(d), extra, not d.get("has_items", True), d.get("per") or 99999,
                len(str(d.get("k") or "")), d.get("name") or "")

    matched.sort(key=_rank_multi)
    out, seen = [], set()
    for d, s in matched:
        if d.get("k") in seen:
            continue
        seen.add(d.get("k"))
        row = row_summary(d)
        row["match"] = "다중"
        out.append(row)
    total = len(out)
    cc = {"한식": 0, "양식": 0, "중식": 0, "일식": 0, "분식·기타": 0}
    for r in out:
        cc[_mcat(r.get("cuisine"))] += 1
    cuisine_counts = {"전체": total}
    cuisine_counts.update(cc)
    sel = (request.args.get("cuisine") or "").strip()
    if sel == "전체":
        sel = ""
    ing_rows = out
    if sel:
        g = sel if sel in ("한식", "양식", "중식", "일식") else "분식·기타"
        ing_rows = [r for r in out if _mcat(r.get("cuisine")) == g]
    partial = []
    for t in toks:
        cand = partial_by_tok.get(t["raw"]) or []
        cand.sort(key=lambda d: (-_v(d), not d.get("has_items", True), d.get("per") or 99999,
                                 len(str(d.get("k") or "")), d.get("name") or ""))
        n = 0
        for d in cand:
            if d.get("k") in seen:
                continue
            seen.add(d.get("k"))
            row = row_summary(d)
            row["match"] = "추천"
            row["only"] = t["raw"] + "만"
            partial.append(row)
            n += 1
            if n >= 2:
                break
    if out:
        trend_hit(out[0].get("name") or "")
    return dict(mode="multi", q=q_raw, tokens=[t["raw"] for t in toks], token_keys=keys,
                total=total, main_total=total, filtered_total=len(ing_rows),
                cuisine=(sel or "전체"), cuisine_counts=cuisine_counts,
                results=ing_rows[:60], partial_results=partial, partial_total=len(partial))


SEARCH_CATEGORY_SYNONYMS = {
    "해산물": ["해산물", "해물", "새우", "오징어", "낙지", "주꾸미", "문어", "바지락", "홍합", "굴", "전복", "꽃게", "조개", "꼬막", "고등어", "연어", "갈치", "삼치", "멸치", "북어", "황태", "아귀", "명태", "동태", "대구", "관자", "참치", "장어"],
    "해물": ["해산물", "해물", "새우", "오징어", "낙지", "주꾸미", "문어", "바지락", "홍합", "굴", "전복", "꽃게", "조개", "꼬막"],
    "수산물": ["해산물", "해물", "새우", "오징어", "낙지", "바지락", "홍합", "굴", "전복", "고등어", "연어", "갈치", "멸치", "북어", "황태"],
    "생선": ["생선", "고등어", "연어", "갈치", "삼치", "조기", "멸치", "북어", "황태", "명태", "동태", "대구", "가자미", "광어", "우럭", "장어", "참치", "꽁치"],
    "고기": ["고기", "돼지고기", "삼겹살", "목살", "앞다리살", "소고기", "한우", "차돌박이", "소갈비", "닭고기", "닭다리", "닭가슴살", "오리고기", "베이컨", "스팸", "소시지"],
    "육류": ["고기", "돼지고기", "삼겹살", "목살", "소고기", "한우", "차돌박이", "닭고기", "오리고기"],
    "야채": ["채소", "야채", "양파", "대파", "쪽파", "당근", "애호박", "호박", "감자", "고구마", "무", "배추", "양배추", "시금치", "콩나물", "숙주", "부추", "미나리", "브로콜리", "파프리카", "오이", "가지", "청경채", "깻잎", "상추"],
    "채소": ["채소", "야채", "양파", "대파", "쪽파", "당근", "애호박", "호박", "감자", "고구마", "무", "배추", "양배추", "시금치", "콩나물", "숙주", "부추", "미나리", "브로콜리", "파프리카", "오이", "가지", "청경채", "깻잎", "상추"],
    "버섯": ["버섯", "표고버섯", "새송이버섯", "느타리버섯", "팽이버섯", "양송이버섯", "목이버섯"],
    "해장": ["콩나물", "북어", "황태", "바지락", "김치", "라면", "순대", "사골", "어묵", "무", "미나리", "된장", "고추장", "소고기", "돼지고기", "두부", "굴", "홍합", "조개", "감자", "우거지", "시래기", "미역", "아욱", "갈비", "닭", "해물", "명태", "동태", "대구", "꽃게"],
    "면": ["소면", "중면", "국수", "칼국수", "우동", "라면", "스파게티", "파스타", "당면", "쫄면", "냉면", "쌀국수"],
    "면요리": ["소면", "중면", "국수", "칼국수", "우동", "라면", "스파게티", "파스타", "당면", "쫄면", "냉면", "쌀국수"],
}



# ── v89.xx: 12대 뜻 그룹 유의어 검색 (2026-12-26, 검색창 전용) ───────────────────
# 데이터: data/mood_groups.json(그룹 정의) · data/mood_map.json(노출 1,734종 그룹 점수·근거)
# 검색창에서 뜻 그룹 키워드/유사 표현(예: 얼큰한거 · 안 매운 국 · 10분 간단 · 다이어트)이 들어오면
# 미리 계산해 둔 group 점수순으로 요리를 돌려준다. 요리 이름·재료 이름 질의는 기존 로직 그대로.
_MOOD = {"at": 0.0, "groups": None, "map": None, "kw": None, "suffix": None,
         "dish_names": None, "ing_names": None}
_MOOD_SUFFIX = (
    "한거요", "한게요", "하는거", "하는게", "한거", "한게", "한걸", "한것", "한데",
    "한그릇", "한접시", "한끼", "한음식", "한요리", "한메뉴", "한종류", "한가지",
    "먹고싶은", "먹고싶어", "먹을만한", "먹을거리", "먹을거", "찾아줘", "보여줘",
    "추천해줘", "해줘요", "해줘", "싶어", "싶은", "같은거", "같은", "추천", "스러운",
    "스런", "다운", "만한거", "만한", "먹는거", "먹는", "한국물", "한국", "국물",
    "거리", "아이템", "음식", "요리", "메뉴", "종류", "느낌", "스타일", "편",
    "거", "게", "걸", "것", "요", "용", "한", "인", "이", "가", "은", "는", "도",
    "의", "만", "에", "로", "으로", "좀", "뭐", "뭔가", "맛", "식", "식단",
)
_MOOD_TYPE = {"국": "soup", "탕": "soup", "찌개": "soup", "전골": "soup", "국물": "soup"}
_MOOD_SOUP_ID = {"국탕", "찌개", "국", "탕", "전골", "국·찌개", "만둣국", "떡국", "해장국",
                 "칼국수", "라면", "짬뽕", "우동", "국밥", "스프"}


def _mood_data():
    now = datetime.now(KST).timestamp()
    if _MOOD["map"] is not None and now - _MOOD["at"] < 300:
        return _MOOD
    g = _read_json("mood_groups.json") or {}
    m = _read_json("mood_map.json") or {}
    groups = g.get("groups") or []
    kw = []
    for grp in groups:
        for k in (grp.get("keywords") or []):
            kk = _squash(k)
            if kk:
                kw.append((kk, grp.get("id"), grp.get("label") or grp.get("id")))
    kw.sort(key=lambda x: -len(x[0]))           # 긴 키워드 먼저 (안매운 ＞ 매운)
    dish_names = set()
    for r in menu_rows():
        for n in [r.get("name")] + list(r.get("alias") or []):
            if n:
                dish_names.add(_squash(n))
    ing_names = set()
    for it in ingredients():
        for a in [it.get("n")] + list(it.get("alias") or []):
            if a:
                ing_names.add(_squash(a))
    _MOOD.update({"groups": groups, "map": m.get("map") or {}, "kw": kw,
                  "suffix": tuple(sorted(_MOOD_SUFFIX, key=len, reverse=True)),
                  "dish_names": dish_names, "ing_names": ing_names, "at": now})
    return _MOOD


def _mood_rest(rest, suffix):
    """키워드 뒤에 남은 말이 채움말(한거·거·요…)과 유형어(국·탕·찌개…)뿐인지 본다.
    통과하면 유형 필터('soup' 또는 '')를, 아니면 None을 돌려준다."""
    dish = ""
    for _ in range(5):
        if not rest:
            return dish
        if rest in _MOOD_TYPE:
            return dish or _MOOD_TYPE[rest]
        for s in suffix:
            if rest.endswith(s):
                rest = rest[:-len(s)]
                break
        else:
            return None
    return dish if not rest else None


def _mood_parse(q_raw):
    """질의가 뜻 그룹 키워드/유사 표현인지 판별. 아니면 None."""
    md = _mood_data()
    if not md["kw"]:
        return None
    qn = _squash(q_raw)
    if not qn:
        return None
    # 요리 이름·재료 이름과 꼭 같은 질의는 기존 검색을 그대로 쓴다(100% 보존 · 예: 매운탕, 마라탕, 치즈, 크림)
    if qn in md["dish_names"] or qn in md["ing_names"]:
        return None
    max_cook = None
    m = re.search(r"(\d{1,3})\s*분", str(q_raw or ""))
    if m:
        max_cook = int(m.group(1))
        qn = qn.replace(m.group(1) + "분", "")
        if not qn:
            return {"gid": "quick", "label": "간단·빠른", "kw": m.group(0),
                    "dish": "", "max_cook": max_cook}
    for kw, gid, label in md["kw"]:
        if not qn.startswith(kw):
            continue
        dish = _mood_rest(qn[len(kw):], md["suffix"])
        if dish is None:
            continue
        return {"gid": gid, "label": label, "kw": kw, "dish": dish, "max_cook": max_cook}
    # 문장 가운데에 키워드가 있어도 앞뒤가 채움말·유형어뿐이면 받아 준다 (예: 국물 따뜻한거)
    for kw, gid, label in md["kw"]:
        pos = qn.find(kw, 1)
        if pos < 0:
            continue
        dl = _mood_rest(qn[:pos], md["suffix"])
        dr = _mood_rest(qn[pos + len(kw):], md["suffix"])
        if dl is not None and dr is not None:
            return {"gid": gid, "label": label, "kw": kw, "dish": dl or dr or "",
                    "max_cook": max_cook}
    return None


def _mood_soup(v):
    t = str(v.get("t") or "")
    if t in _MOOD_SOUP_ID:
        return True
    nm = str(v.get("n") or "").replace(" ", "")
    return bool(re.search(r"(국|탕|찌개|전골|국밥|라면|우동|칼국수|만둣국|떡국|해장국|짬뽕|스프|곰탕)$", nm))


def _mood_search(q_raw):
    """뜻 그룹 검색 — 매칭 없으면 None(기존 검색으로 넘어감)."""
    it = _mood_parse(q_raw)
    if not it:
        return None
    md = _mood_data()
    gid = it["gid"]
    by_k = menu_by_k()
    cand = []
    for k, v in md["map"].items():
        g = (v.get("g") or {}).get(gid)
        if not g:
            continue
        if it.get("dish") == "soup" and not _mood_soup(v):
            continue
        within = 1
        if it.get("max_cook"):
            # '10분' 은 10분 이내를 먼저, 나머지 빠른 요리는 뒤에 (결과가 비지 않게)
            cm = int(v.get("m") or 0)
            within = 1 if (0 < cm <= it["max_cook"]) else 0
        r = by_k.get(k)
        if r is None or is_hidden(k):
            continue
        vw = 0
        try:
            vw = int(((show_of(r) or {}).get("views")) or 0)
        except Exception:
            vw = 0
        cand.append((within, int(g.get("s") or 0), vw, k, g))
    if not cand:
        return None
    if str(it.get("kw") or "").startswith("개운"):
        # '개운한' 은 국물 해장보다 입안이 개운한 샐러드를 먼저 보여 준다
        cand.sort(key=lambda x: (-x[0], 0 if "샐러드" in (x[4].get("why") or []) else 1,
                                 -x[1], -x[2], x[3]))
    else:
        cand.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3]))
    out = []
    for within, s, vw, k, g in cand[:60]:
        r = by_k.get(k)
        row = row_summary(r)
        row["match"] = "뜻그룹"
        row["why"] = ", ".join(g.get("why") or [])
        row["mood"] = gid
        row["mood_label"] = it["label"]
        row["mood_score"] = s
        out.append(row)
    if not out:
        return None
    return {"mode": "mood", "q": q_raw, "mood": gid, "mood_label": it["label"],
            "mood_keyword": it.get("kw") or "", "mood_filter": it.get("dish") or "",
            "mood_max_cook": it.get("max_cook"), "total": len(cand),
            "results": out}


# ── v89.67: '전' 단일어 검색 가드 — 부쳐 먹는 진짜 전만 ─────────────────────────────
# 검색창에 '전' 한 글자만 넣으면 이름·노출 제목에 '전'이 든 요리가 전부 끌려와 전골·전복·전분·
# 전자레인지·전주·전찌개·메밀전병·전통까지 섞였다. '전' 검색일 때는 이름이 전(부침개·빈대떡·
# 지짐)으로 끝나는 진짜 전만 돌려준다. '전골'·'전복'처럼 직접 검색하면 기존 검색 그대로 동작한다.
_JEON_BAD_RE = re.compile(r"전골|전복|전분|전자레인지|전자렌지|전주|전찌개|전병|전통")
_JEON_END_RE = re.compile(r"(전|부침개|빈대떡|지짐)$")


def _is_jeon_dish(name):
    nm = str(name or "").strip()
    if not nm or _JEON_BAD_RE.search(nm):
        return False
    return bool(_JEON_END_RE.search(re.sub(r"\s+", "", nm)))


@app.get("/api/search")
def api_search():
    q_raw = (request.args.get("q") or "").strip()
    if not q_raw:
        return jsonify(results=[], total=0, suggestions=[])
    # v89.xx: 12대 뜻 그룹 유의어 검색 — 뜻 그룹 키워드/유사 표현이면 그룹 매칭 결과를 점수순으로.
    try:
        _mres0 = _mood_search(q_raw)
    except Exception:
        _mres0 = None
    if _mres0 is not None:
        if _mres0.get("results"):
            trend_hit(_mres0["results"][0].get("name") or "")
        return jsonify(_mres0)
    # v50: 재료 2개 이상이면 교집합(다중 재료) 검색
    _mres = _multi_search(q_raw)
    if _mres is not None:
        return jsonify(_mres)
    q = _squash(q_raw)
    menu, ing = dataset()

    # 재료 이름으로 들어온 질의인가?
    ing_names = set()
    for g in ing:
        for a in [g.get("n")] + list(g.get("alias") or []):
            if a:
                ing_names.add(_squash(a))
    is_cat_syn = q in SEARCH_CATEGORY_SYNONYMS
    is_ing = (q in ing_names) or is_cat_syn

    # 1) 이름·별칭 매칭 (재료 질의일 때는 주재료 매칭을 먼저 본다)
    #    이름과 별칭을 모두 보고 가장 좋은 점수를 쓴다 — '버터떡'을 찾을 때 이름 부분일치
    #    ('떡')보다 별칭 완전일치('상하이버터떡'의 별칭 '버터떡')가 먼저 오게 하려면
    #    첫 일치에서 멈추지 않고 완전일치(0)를 끝까지 찾아야 한다.
    hits = []
    _dts = _display_titles()
    for d in menu:
        # v89.65: 원본 이름과 노출 제목(display_title) 둘 다로 찾을 수 있게 한다
        _dt = str(_dts.get(str(d.get("k")) or "") or "")
        names = [d.get("name")] + ([_dt] if _dt else []) + list(d.get("alias") or [])
        best = None
        for nm in names:
            sn = _squash(nm)
            if not sn:
                continue
            if sn == q:
                best = 0
                break
            if best is None and (q in sn or sn in q):
                best = 1
        if best is not None:
            hits.append((best, d))
    # v89.67: '전' 단일어 검색 — 진짜 부쳐 먹는 전만. 전골·전복·전분·전자레인지·전찌개·메밀전병 등은
    #   이름·노출 제목에 '전'이 있어도 끌어오지 않는다(전골·전복을 직접 치면 기존 검색 그대로).
    _jeon_only = (q == "전")
    if _jeon_only:
        hits = [(sc, d) for sc, d in hits if _is_jeon_dish(d.get("name"))]
    if hits and not is_ing:
        hits.sort(key=lambda x: (x[0], not x[1].get("has_items", True), len(x[1].get("name") or "")))
        out = []
        for sc, d in hits[:(60 if _jeon_only else 40)]:
            row = row_summary(d)
            row["match"] = "이름"
            out.append(row)
        if out:
            trend_hit(out[0]["name"])
        return jsonify(results=out, total=len(out), q=q_raw, mode="name")

    # 2) 주재료 매칭 (그 재료가 main 인 요리)
    idx = main_index()
    if is_cat_syn:
        _syns = SEARCH_CATEGORY_SYNONYMS[q]
        keys = [k for k in idx if any(s in k for s in _syns)]
    else:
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
            return (-v, not d.get("has_items", True), len(x[0]), d.get("name") or "")

        matched.sort(key=_rank)
        out, seen = [], set()
        _HAEJANG_DISH = ("국", "탕", "찌개", "라면", "국밥", "전골", "해장", "칼국수", "우동", "국수", "수제비", "짬뽕", "순대국", "곰탕", "설렁탕", "육개장", "감자탕", "해물탕", "매운탕", "어묵탕")
        for k, d in matched:
            if d.get("k") in seen:
                continue
            if q == "해장" and (any(bad in (d.get("name") or "") for bad in ("탕수육", "탕후루", "중국", "한국", "비빔국수", "간장국수", "콩국수")) or not any(hw in (d.get("name") or "") for hw in _HAEJANG_DISH)):
                continue
            seen.add(d.get("k"))
            row = row_summary(d)
            row["match"] = "주재료"
            row["why"] = k
            # v64: 해장 검색 — 유튜브 해장 레시피(신규 30종 + 기존 유튜브 국·탕·찌개·라면류) 표시
            if q == "해장" and (d.get("haejang") or str(d.get("k") or "").endswith("-yt") or d.get("ref") == "유튜브"):
                row["haejang"] = True
            out.append(row)
        # v64: '해장' 검색은 유튜브 해장 레시피(신규 30종 + 기존 유튜브 해장 요리)를
        #      누락 없이 전부, 조회수 높은 순으로 최상단에 먼저 보여 준다.
        _result_limit = 40
        if q == "해장":
            for d in menu:
                if d.get("haejang") and d.get("k") not in seen:
                    seen.add(d.get("k"))
                    row = row_summary(d)
                    row["match"] = "주재료"
                    row["why"] = "해장"
                    row["haejang"] = True
                    out.append(row)

            def _views(r):
                try:
                    return int(((r.get("video") or {}).get("views")) or 0)
                except Exception:
                    return 0

            _yt_h = [r for r in out if r.get("haejang")]
            _other = [r for r in out if not r.get("haejang")]
            _yt_h.sort(key=lambda r: (-_views(r), r.get("name") or ""))
            _other.sort(key=lambda r: (-_views(r), not r.get("has_items", True), r.get("per") or 99999, r.get("name") or ""))
            out = _yt_h + _other
            _result_limit = max(60, len(_yt_h) + 20)
        main_total = len(out)
        # v45: 재료 검색 주재료 결과 — 카테고리 칩용 분포 집계 + 선택적 cuisine 필터
        def _scat(c):
            c = (c or "").strip()
            return c if c in ("한식", "양식", "중식", "일식") else "분식·기타"
        _cc = {"한식": 0, "양식": 0, "중식": 0, "일식": 0, "분식·기타": 0}
        for _row in out:
            _cc[_scat(_row.get("cuisine"))] += 1
        cuisine_counts = {"전체": main_total}
        cuisine_counts.update(_cc)
        sel_cuisine = (request.args.get("cuisine") or "").strip()
        if sel_cuisine == "전체":
            sel_cuisine = ""
        ing_rows = out
        if sel_cuisine:
            _g = sel_cuisine if sel_cuisine in ("한식", "양식", "중식", "일식") else "분식·기타"
            ing_rows = [r for r in out if _scat(r.get("cuisine")) == _g]
        # 이름만 비슷한 요리는 뒤에 붙인다 (카테고리 필터 중에는 주재료 요리만)
        final_rows = list(ing_rows)
        if not sel_cuisine:
            hits.sort(key=lambda x: (x[0], len(x[1].get("name") or "")))
            for sc, d in hits:
                if d.get("k") in seen:
                    continue
                seen.add(d.get("k"))
                row = row_summary(d)
                row["match"] = "이름"
                final_rows.append(row)
        return jsonify(results=final_rows[:_result_limit], total=len(final_rows), main_total=main_total,
                       filtered_total=len(ing_rows), cuisine=(sel_cuisine or "전체"),
                       cuisine_counts=cuisine_counts, q=q_raw, mode="main")

    # 2-2) 재료인데 주재료 요리가 없으면, 그 재료가 들어가는 요리를 보여 준다(빈 화면 방지)
    if is_ing:
        out = []
        for d in menu:
            if any(q in _squash(x) or _squash(x) in q for x in (d.get("ing") or [])):
                row = row_summary(d)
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

    # 3-1) 편의점 꿀조합 이름은 일반 요리로 만들어 내지 않는다 (별도 섹션에서만 보여 준다)
    if q in conv_names() or "편의점" in str(q_raw):
        return jsonify(results=[], total=0, q=q_raw, mode="conv", suggestions=sugg,
                       note="편의점 꿀조합으로 따로 모은 메뉴예요.")

    # 4) v89.25: 온디맨드 임시 자동 생성(gen_*) 완전 OFF — ?gen=1 로도 절대 새로 만들지 않는다
    allow_gen = False
    if allow_gen and len(q) >= 2:
        dish = build_from_recipe(q_raw)
        if dish:
            save_generated(dish["k"], dish)
            _MAINIDX["idx"] = None
            _MULTIIDX["idx"] = None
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


_SHORTS = {"at": 0.0, "map": None}


def shorts_map():
    """v89: 노출 요리별 유튜브 쇼츠(세로 <180초) — data/shorts.json (전수 라이브 점검 통과분만)."""
    now = datetime.now(KST).timestamp()
    if _SHORTS["map"] is not None and now - _SHORTS["at"] < 300:
        return _SHORTS["map"]
    data = _read_json("shorts.json") or {}
    items = data.get("items") if isinstance(data, dict) else {}
    _SHORTS.update({"map": items if isinstance(items, dict) else {}, "at": now})
    return _SHORTS["map"]


def shorts_of(k):
    return shorts_map().get(str(k or "")) or None


@app.get("/api/dish")
def api_dish():
    k = (request.args.get("k") or "").strip()
    d = dish_by_k(k)
    if not d:
        return jsonify(dish=None), 404
    trend_hit(d.get("name"), 2)
    s = dish_summary(d)
    # v67: 임베드 불가 영상(no_embed) 메뉴는 응답에서도 유튜브 흔적(영상·출처 링크)을 내리지 않는다
    _noemb_menu = bool((d.get("video") or {}).get("no_embed"))
    _refs_d = d.get("ref")
    if _noemb_menu and isinstance(_refs_d, list):
        _refs_d = [r for r in _refs_d if not (isinstance(r, dict) and (
            "유튜브" in str(r.get("s") or "") or "youtube.com" in str(r.get("u") or "") or "youtu.be" in str(r.get("u") or "")))]
    s.update({
        "ref": refs_out(_refs_d),
        "tools": _tools_out(d.get("tools") or []),
        "generated": bool(d.get("generated")),
        "servings": d.get("servings") or 2,
        "deliv": d.get("deliv") or deliv_of(d.get("name"), d.get("idtype"), d.get("cuisine")),
        "fee": d.get("fee", 3000),
        "items": apply_live(d.get("items") or _ing_items(d)),
        "ing": d.get("ing") or infer_ing(d),
        "steps": ([] if yt_text_blocked(k) else (d.get("steps") or [])),
        "tip": ("" if yt_text_blocked(k) else d.get("tip", "")),
        "steps_hold": bool(yt_text_blocked(k)),
        "desc": desc_of(k),
        "desc_detail": desc_of(k, True),
        "image": img_out(d.get("image")),
        "image_t": img_out(d.get("image_t") or _thumb(d.get("image") or "")),
        "image_from": image_from_out(d),
        # v89.48: shows_expanded.json 이름 기반 fallback 제거 — 요리 자체 video(쇼츠 sid 일치)만. 없으면 {}
        "video": ({} if _noemb_menu else (d.get("video") or {})),
        "shorts": shorts_of(k),
        "core": core_map().get(k) or {},
        "no_embed": _noemb_menu,
        "hidden": bool(is_hidden(k)),
        "est": d.get("est", 0),
        "price_basis": "소분 최저가 상품 가격 × 이 요리에 실제로 쓰는 양의 비율",
        "price_asof": price_asof(),
    })
    _cal = calorie_of(d.get("k"))
    if _cal and len(_cal) >= 5:
        s["nutri"] = {"kcal": _cal[0], "carb": _cal[1], "protein": _cal[2], "fat": _cal[3],
                      "chips": [{"n": _c[0], "kcal": _c[1]} for _c in (_cal[4] or [])]}
    else:
        s["nutri"] = None
    s.pop("has_items", None)
    return jsonify(dish=s)


@app.get("/api/viral")
def api_viral():
    """홈 '유튜브 황금레시피 TOP100' 카드 목록 — viral.json + 오늘 가격 기준 1인분·절약률."""
    data = _read_json("viral.json") or {}
    out = []
    for it in (data.get("items") or []):
        row = dict(it)
        d = dish_by_k(row.get("k"))
        per = 0
        deliv = [0, 0]
        if d:
            items = apply_live(d.get("items") or [])
            total = sum(item_cost(i) for i in items)
            serv = d.get("servings") or 2
            per = r10(total / float(serv)) if total else 0
            deliv = d.get("deliv") or deliv_of(d.get("name"), d.get("idtype"), d.get("cuisine") or "")
            row.setdefault("channel", (d.get("video") or {}).get("channel") or ((d.get("ref") or [{}])[0].get("ch") or ""))
            row.setdefault("views", (d.get("video") or {}).get("views") or 0)
            row.setdefault("video_url", (d.get("video") or {}).get("url") or ((d.get("ref") or [{}])[0].get("u") or ""))
            row.setdefault("thumb", d.get("image") or d.get("image_t") or "")
        # v89.18: 홈 TOP100 카드 배지 — 조리시간(cook_min)·쇼츠 유무(has_shorts). per·kcal 는 아래에서 채우고, deliv·fee 등 배달 데이터는 그대로 둔다.
        row["cook_min"] = int((d or {}).get("cook_min") or 0)
        row["has_shorts"] = bool(shorts_of(row.get("k")))
        mid = r10((deliv[0] + deliv[1]) / 2.0) if deliv and deliv[1] else 0
        gap = max(0, mid - per) if mid and per else 0
        row["thumb"] = img_out(row.get("thumb") or "")
        row["desc"] = desc_of(row.get("k"))
        row["per"] = per
        row["deliv"] = deliv
        row["deliv_mid"] = mid
        row["display_title"] = str(_display_titles().get(str(row.get("k")) or "") or "")
        row["save_won"] = gap
        row["save_pct"] = int(round(gap / float(mid) * 100)) if mid else 0
        _cal = calorie_of(row.get("k"))
        if _cal:
            row["kcal"] = _cal[0]
        out.append(row)
    # v89.12: 홈 TOP100 은 viral.json 큐레이션 순서(한식 메인 우선, rank 1..100) 그대로 내려준다
    out.sort(key=lambda r: int(r.get("rank") or 0))
    for i, r in enumerate(out):
        r["rank"] = r.get("rank") or (i + 1)
    return jsonify(updated=data.get("updated") or "", note=data.get("note") or "", items=out)


# ── v89.27: 홈 「전체 요리」 카탈로그 + 「오늘의 레시피」 ─────────────────────────────
# data/catalog.json = build_catalog.py 가 노출 1,802종 전체를 8구분(밥·찌개·국·탕·면·볶음·구이·찜·반찬·무침·간식)으로
# 매핑해 둔 목록(조회수 내림차순). data/daily_recipes.json = 오늘의 레시피 9종 키 — 매일 15:00 스케줄은 이 파일 하나만 교체한다.
_CATALOG = {"data": None, "mtime": 0.0}
_KR_DAYS = ("월", "화", "수", "목", "금", "토", "일")


def _catalog():
    """catalog.json — 파일이 바뀌면 mtime 으로 다시 읽는다(재배포 없이 교체 가능)."""
    path = os.path.join(DATA_DIR, "data", "catalog.json")
    try:
        mt = os.path.getmtime(path)
        if _CATALOG["data"] is not None and _CATALOG["mtime"] == mt:
            return _CATALOG["data"]
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        _CATALOG.update({"data": d, "mtime": mt})
        return d
    except Exception:
        return _CATALOG["data"] or {}


_DTITLES = {"data": None, "mtime": 0.0}


def _display_titles():
    """v89.65: data/display_titles.json — 노출 1,394종의 화면 표시 제목(display_title).
    원본 name 은 바꾸지 않고 카드·상세 제목에만 이 값을 먼저 쓴다. 파일이 바뀌면 mtime 으로 다시 읽는다."""
    path = os.path.join(DATA_DIR, "data", "display_titles.json")
    try:
        mt = os.path.getmtime(path)
        if _DTITLES["data"] is not None and _DTITLES["mtime"] == mt:
            return _DTITLES["data"]
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        merged = {}
        if isinstance(d, dict):
            main = d.get("items") if isinstance(d.get("items"), dict) else d
            if isinstance(main, dict):
                merged.update(main)
            extra = d.get("top100_extra")
            if isinstance(extra, dict):
                for _k, _v in extra.items():
                    merged.setdefault(str(_k), str(_v))
        _DTITLES.update({"data": merged, "mtime": mt})
        return _DTITLES["data"]
    except Exception:
        return _DTITLES["data"] or {}


_CORE = {"data": None, "mtime": 0.0}


def core_map():
    """v89.75: data/core_tips.json — 「요리의핵심」 배지 재료(요리별 ids·badges·tier).
    꿀팁 근거 1순위(A안 147종) → 특수 한 끗 소스 2순위(B1 396종) → 없으면 빈 dict(섹션 숨김). 파일이 바뀌면 mtime 으로 다시 읽는다."""
    path = os.path.join(DATA_DIR, "data", "core_tips.json")
    try:
        mt = os.path.getmtime(path)
        if _CORE["data"] is not None and _CORE["mtime"] == mt:
            return _CORE["data"]
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        dishes = d.get("dishes") if isinstance(d, dict) else None
        _CORE.update({"data": dishes if isinstance(dishes, dict) else {}, "mtime": mt})
        return _CORE["data"]
    except Exception:
        return _CORE["data"] or {}


_DURS = {"m": 0.0, "d": {}}


def _durs_map():
    """v89.64: 쇼츠 영상 길이(초) — data/shorts.json 의 dur. 카드 우상단 '▶ M:SS' 배지에 쓴다(파일 변경 시 다시 읽음)."""
    path = os.path.join(DATA_DIR, "data", "shorts.json")
    try:
        mt = os.path.getmtime(path)
        if _DURS["d"] and _DURS["m"] == mt:
            return _DURS["d"]
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        items = (d or {}).get("items") or {}
        out = {}
        if isinstance(items, dict):
            for k, v in items.items():
                if isinstance(v, dict):
                    try:
                        out[str(k)] = int(v.get("dur") or 0)
                    except Exception:
                        pass
        _DURS.update({"m": mt, "d": out})
        return out
    except Exception:
        return _DURS["d"] or {}


@app.get("/api/catalog")
def api_catalog():
    """v89.27: 홈 「전체 요리」 — 노출 카탈로그(8구분 cat·원가 per·칼로리 kcal·조리시간 cook_min·썸네일 thumb).
    v89.64: 영상 길이 dur(초) 추가 — 홈 카드 우상단 '▶ M:SS' 배지용.
    v89.86: visibility.json hidden 요리는 카탈로그에서도 뺀다(검색과 같은 기준 · count·counts 도 노출분 기준)."""
    d = _catalog()
    durs = _durs_map()
    titles = _display_titles()
    items = []
    cnt = {}
    for it in (d.get("items") or []):
        if is_hidden(it.get("k")):
            continue
        row = dict(it)
        row["dur"] = int(durs.get(str(it.get("k")) or "") or it.get("dur") or 0)
        row["display_title"] = str(titles.get(str(it.get("k")) or "") or "")
        items.append(row)
        cnt[row.get("cat")] = cnt.get(row.get("cat"), 0) + 1
    cats = d.get("cats") or []
    resp = jsonify(updated=d.get("updated") or "", count=len(items),
                   cats=cats, counts={c: int(cnt.get(c, 0)) for c in cats},
                   items=items)
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/api/daily_recipes")
def api_daily_recipes():
    """v89.27: 홈 「오늘의 레시피」 — data/daily_recipes.json 의 9종 키를 카탈로그 레코드로 채워 내려준다."""
    d = _read_json("daily_recipes.json") or {}
    cat = _catalog()
    byk = {str(it.get("k")): it for it in (cat.get("items") or [])}
    out, miss = [], []
    durs = _durs_map()
    for x in (d.get("items") or []):
        k = str((x.get("k") if isinstance(x, dict) else x) or "")
        it = byk.get(k)
        if it:
            row = dict(it)
            row["dur"] = int(durs.get(k) or it.get("dur") or 0)
            row["display_title"] = str((_display_titles().get(k) or ""))
            out.append(row)
        else:
            miss.append(k)
    date_s = str(d.get("date") or "")
    badge = ""
    try:
        _y, _m, _dd = [int(z) for z in date_s.split("-")]
        _dt = datetime(_y, _m, _dd)
        badge = ("오늘 " if _dt.date() == datetime.now(KST).date() else "") + "%d.%02d (%s)" % (_m, _dd, _KR_DAYS[_dt.weekday()])
    except Exception:
        pass
    resp = jsonify(date=date_s, updated_at=d.get("updated_at") or "",
                   label=d.get("label") or "매일 오후 3시 새 요리 10종", badge=badge,
                   items=out, count=len(out), missing=miss)
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/api/gift_sets")
def api_gift_sets():
    """v89.84: 연말연초 선물세트 — data/gift_sets.json 을 그대로 내려준다.
    링크·상품은 이 JSON 만 고치면 코드 수정·재배포 없이 라이브에 반영된다(매 요청 파일을 읽음)."""
    d = _read_json("gift_sets.json") or {}
    resp = jsonify(d)
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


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


_INGKEYS = {}


def _ing_keys(r):
    """index 행의 재료명을 상품명 키로 바꾼 목록(요청마다 다시 만들지 않게 캐시)."""
    k = r.get("k")
    got = _INGKEYS.get(k)
    if got is not None:
        return got
    got = [x for x in (_key(n) for n in (r.get("ing") or [])) if x]
    if len(_INGKEYS) > 12000:
        _INGKEYS.clear()
    _INGKEYS[k] = got
    return got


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
        if is_water_free(nm):               # v89.5: 물은 단가표를 보지 않고 0원 고정
            row["cost"] = 0
            out.append(row)
            continue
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
                    row["cost"] = r10(p["price"] * min(gg, pack_g) / pack_g)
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

    기준: 재료가 실제로 겹칠 것(기본 양념 빼고 2.0점 이상, 필요 재료의 30% 이상),
    새로 사야 할 것이 1~4개, 주재료(main)를 공유할 것. 같은 재료를 몰아서 먹되
    한 번도 들어 보지 못한 창작 요리보다 유명한 집밥을 앞세운다.

    1만 개에서는 요리 전체를 읽지 않고 index 행의 재료명(ing)으로만 견준다.
    추가로 살 재료의 가격·링크는 단가표(prices.json)에서 가져온다.
    """
    from urllib.parse import quote as _q
    k = (request.args.get("k") or "").strip()
    menu, _ = dataset()
    base = next((d for d in menu if str(d.get("k")) == k), None)
    if not base:
        return jsonify(suggestions=[])
    have_list = _names(base)
    have = set(have_list)
    if not have:
        return jsonify(suggestions=[])
    base_main = {_key(x) for x in (base.get("main") or [])}
    base_main_set = frozenset(_squash(x) for x in (base.get("main") or [])
                              if _squash(x) and _squash(x) not in REL_COND)
    base_name = _squash(base.get("name"))
    pop = pop_map()
    book = _price_book()
    out = []
    for d in menu:
        if str(d.get("k")) == k:
            continue
        # 이름만 다른 같은 음식, 주재료 구성이 똑같은 변종은 다른 요리로 치지 않는다
        d_name = _squash(d.get("name"))
        if d_name and base_name and (d_name in base_name or base_name in d_name):
            continue
        d_main_set = frozenset(_squash(x) for x in (d.get("main") or [])
                                if _squash(x) and _squash(x) not in REL_COND)
        if d_main_set and base_main_set and d_main_set == base_main_set:
            continue
        ing_names = d.get("ing") or []
        need_list = _ing_keys(d)
        need = set(need_list)
        if len(need) < 3:
            continue
        # 똑같은 이름을 먼저 맞추고, 남은 것만 부분 일치(돼지고기 ↔ 돼지고기다짐육)를 본다
        shared = need & have
        for x in need - shared:
            if len(x) < 2:
                continue
            for y in have_list:
                if len(y) > 1 and (x in y or y in x):
                    shared.add(x)
                    break
        extra = {x for x in need - shared if x not in PANTRY and _squash(x) not in REL_COND}
        if not (1 <= len(extra) <= 4):
            continue
        w_shared = sum(_ing_w(x) for x in shared)          # 기본 양념은 0.2로만 센다
        w_need = sum(_ing_w(x) for x in need) or 1
        if w_shared < 2.0 or w_shared / w_need < 0.3:
            continue
        d_main = {_key(x) for x in (d.get("main") or [])}
        overlap_main = any(a == b or (a and b and (a in b or b in a))
                           for a in base_main for b in d_main)
        nonpantry = [x for x in shared if x not in PANTRY and _squash(x) not in REL_COND]
        if len(nonpantry) < 2 and not overlap_main:
            continue
        if not nonpantry:
            continue                      # 양념만 겹치는 요리는 '남은 재료'가 아니다
        orig = {}
        for n in ing_names:
            orig.setdefault(_key(n), n)
        prices = []
        for key in extra:
            nm = orig.get(key) or key
            p = book.get(nm) or {}
            q = _q(p.get("prod") or nm)
            _pu = _popular_of(nm)
            if _pu and not _pop_hit(nm, _pu.get("prod")):
                _pu = None
            prices.append({
                "name": nm,
                "price": p.get("price"),
                "src": p.get("src") or "coupang",
                "url": (_pu.get("url") if _pu else "") or "",
                "search": "",
            })
        out.append({"k": d.get("k"), "name": d.get("name"), "cuisine": d.get("cuisine", ""),
                    "image": img_out(d.get("image")),
                    "image_t": img_out(d.get("image_t") or _thumb(d.get("image") or "")),
                    "per": d.get("per") or 0, "extra": prices, "shared": len(shared),
                    "w_shared": round(w_shared, 1), "pop": pop.get(_squash(d.get("name")), 0),
                    "score": round(pop.get(_squash(d.get("name")), 0) * 1.5 + w_shared * 1.5
                                   + (3 if overlap_main else 0) - len(extra), 1),
                    "shared_names": list(dict.fromkeys([n for n in ing_names if _key(n) in shared
                                                        and _squash(n) not in REL_COND])),
                    "shared_pantry": [n for n in ing_names if _key(n) in shared
                                      and (_key(n) in PANTRY or _squash(n) in REL_COND)]})
    # 유명한 집밥·주재료가 많이 겹치는 것 → 새로 살 것이 적은 것 → 싼 것
    out.sort(key=lambda x: (-x["score"], len(x["extra"]), x["per"] or 999999))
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
    # v75: 임베드 차단(oEmbed 401) 영상 컷 + 유튜브 설명 원문 조리법·팁 내림
    _blk = _v75_load()["embed"] or set()
    _clean = []
    for _r in out:
        _u = str((_r.get("video") or {}).get("url") or "")
        _m = re.search(r"(?:v=|youtu\.be/|/shorts/)([\w-]{6,})", _u)
        if _m and _m.group(1) in _blk:
            continue
        _r = {kk: vv for kk, vv in _r.items() if kk not in ("steps", "tip")}
        _clean.append(_r)
    return jsonify(shows=_clean[:12])


@app.get("/api/trending")
def api_trending():
    """첫 화면 실시간 음식 검색 순위 1~10위 + 실제 반영된 레시피 수치."""
    return jsonify(trending=trending(10), stats=show_stats(),
                   at=datetime.now(KST).isoformat())


@app.get("/api/stats")
def api_stats():
    return jsonify(show_stats())


# ── 편의점 꿀조합 (data/convenience.json) ──────────────────────────
# 일반 요리 10,784개(menu_*·menu_index·prices)와 파일·검색·순위를 완전히 나눈다.
# 여기서는 trend_hit()도 부르지 않는다(편의점 메뉴가 실시간 음식 순위에 섞이지 않게).
_CONV = {"data": None, "by_k": {}, "at": 0.0}


def convenience_data():
    now = datetime.now(KST).timestamp()
    if _CONV["data"] is not None and now - _CONV["at"] < 300:
        return _CONV["data"]
    data = _read_json("convenience.json") or {}
    _CONV.update({
        "data": data,
        "by_k": {str(x.get("k")): x for x in (data.get("dishes") or []) if x.get("k")},
        "at": now,
    })
    return data


def convenience_by_k(k):
    convenience_data()
    return _CONV["by_k"].get(str(k or "").strip())


_CONVNAMES = {"at": 0.0, "set": None}


def conv_names():
    """편의점 꽀조합 메뉴 이름(정규화) — 일반 검색이 같은 이름을 새로 만들지 않게."""
    now = datetime.now(KST).timestamp()
    if _CONVNAMES["set"] is not None and now - _CONVNAMES["at"] < 300:
        return _CONVNAMES["set"]
    names = set()
    for d in (convenience_data().get("dishes") or []):
        nm = str(d.get("name") or "")
        for cand in (nm, re.sub(r"\([^)]*\)", "", nm)):
            s = _squash(cand)
            if s:
                names.add(s)
    _CONVNAMES.update({"set": names, "at": now})
    return names


def _conv_row(d):
    """편의점 요리 하나 → 목록 카드 한 줄(조리 순서 본문은 상세에서)."""
    vids = d.get("videos") or []
    top = max(vids, key=lambda v: v.get("views") or 0) if vids else None
    return {
        "k": d.get("k"),
        "name": d.get("name"),
        "cat": d.get("cat"),
        "items": [{"n": i.get("n"), "use": i.get("use")} for i in (d.get("items") or [])],
        "n_items": len(d.get("items") or []),
        "n_steps": len(d.get("steps") or []),
        "tip": d.get("tip") or "",
        "video": top,
        "ref": ("" if HIDE_SRC in str((d.get("ref") or [{}])[0].get("s") or "") else ((d.get("ref") or [{}])[0].get("s") if d.get("ref") else "")),
        "image": d.get("image") or "",
        "image_t": d.get("image_t") or d.get("image") or "",
    }


@app.get("/api/convenience")
def api_convenience():
    """편의점 꿀조합 목록. cat=카테고리, q=이 안에서만 검색."""
    data = convenience_data()
    rows = data.get("dishes") or []
    cat = (request.args.get("cat") or "").strip()
    q = _squash(request.args.get("q") or "")
    out = []
    for d in rows:
        if cat and cat not in ("전체", "all") and d.get("cat") != cat:
            continue
        if q:
            hay = _squash(" ".join([
                str(d.get("name") or ""), str(d.get("cat") or ""),
                " ".join(str(i.get("n") or "") for i in (d.get("items") or [])),
                str(d.get("tip") or ""),
                " ".join(str(s) for s in (d.get("steps") or [])),
            ]))
            if q not in hay:
                continue
        out.append(_conv_row(d))
    try:
        limit = int(request.args.get("limit") or 200)
    except Exception:
        limit = 200
    total = len(out)
    return jsonify(dishes=out[:max(1, min(limit, 200))], total=total,
                   cats=data.get("cats") or [], videos=data.get("videos") or [],
                   at=data.get("at"), cat=cat, q=(request.args.get("q") or "").strip())


def _conv_pop_hit(name, prod):
    """v89.7: 쿠팡 인기 상품이 그 품목의 상품인지 확인.
    v89.14 (2026-12-24): 2글자 조각 부분 일치(`qn[i:i+2] in pn`) 규칙 제거 → 재료와 같은
    coupang_popular.kw_hit 기준(금지어·동의어·토큰 일치)으로 통일."""
    try:
        import coupang_popular
        return coupang_popular.kw_hit(name, prod)
    except Exception:
        import unicodedata

        def _plain(s):
            s = unicodedata.normalize("NFKC", str(s or ""))
            for ch in "()[]/,·":
                s = s.replace(ch, " ")
            return s
        qn = "".join(_plain(name).split()).lower()
        pn = "".join(_plain(prod).split()).lower()
        if not qn or not pn:
            return False
        if qn in pn:
            return True
        return any(t.lower() in pn for t in _plain(name).split() if len(t) >= 2 and not t.isdigit())


def _conv_items_out(items):
    """v89.7: 편의점 품목 → 쿠팡 파트너스 인기 상품 캐시 1:1 매칭(단일 '상품 보기 ↗' 링크).
    요리 재료 경로(_popular_of)와 같은 방식으로 url·prod·price·img 를 같은 상품으로 맞춘다.
    캐시에 없거나 캐시 상품이 그 품목과 무관하면 기존 공식 링크(l)로 안전하게 대체한다."""
    out = []
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        row = dict(it)
        _pu = _popular_of(it.get("n"))
        if _pu and _pu.get("url") and _conv_pop_hit(it.get("n"), _pu.get("prod")):
            row["url"] = _pu.get("url")
            if _pu.get("prod"):
                row["prod"] = _pu.get("prod")
            if _pu.get("price"):
                row["price"] = _pu.get("price")
            if _pu.get("img"):
                row["img"] = _pu.get("img")
            row["pop"] = True
        else:
            row["url"] = it.get("l") or ""
            row["pop"] = False
        out.append(row)
    return out


@app.get("/api/convenience/dish")
def api_convenience_dish():
    """편의점 꿀조합 상세 — 품목별 쿠팡 인기 상품 링크(단일 '상품 보기 ↗')·조리순서·꿀팁·유튜브."""
    d = convenience_by_k(request.args.get("k"))
    if not d:
        return jsonify(dish=None), 404
    out = dict(d)
    out["ref"] = refs_out(d.get("ref"))
    out["image_from"] = image_from_out(d)
    out["items"] = _conv_items_out(d.get("items") or [])
    return jsonify(dish=out, price_asof=price_asof())


# ── 제철 음식 (data/seasonal.json) ─────────────────────────────────
# 월별 품목은 농촌진흥청 농사로·농림축산식품부(농정원)·해양수산부 자료에서 그 달에 꼽힌 것만 담았다.
# 요리 연결은 data/menu_index.json 의 재료명(ing/main)과 정확히 일치하는 요리만 센다.
_SEASON = {"data": None, "at": 0.0, "by_ing": None}


def seasonal_data():
    now = datetime.now(KST).timestamp()
    if _SEASON["data"] is None or now - _SEASON["at"] > 600:
        _SEASON["data"] = _read_json("seasonal.json") or {"items": {}, "months": {}}
        _SEASON["at"] = now
    return _SEASON["data"]


def seasonal_by_ing():
    """재료명 → 요리 index 행 목록 (한 번만 만든다)."""
    if _SEASON["by_ing"] is None:
        idx = {}
        for r in menu_rows():
            if is_hidden(r.get("k")):
                continue
            for n in set((r.get("ing") or []) + (r.get("main") or [])):
                idx.setdefault(n, []).append(r)
        _SEASON["by_ing"] = idx
    return _SEASON["by_ing"]


def _season_item(name):
    it = (seasonal_data().get("items") or {}).get(name)
    if not it:
        return None
    out = {
        "n": it.get("n"),
        "cat": it.get("cat"),
        "months": it.get("months") or [],
        "label": it.get("label") or "",
        "img": it.get("img") or "",
        "why": it.get("why") or "",
        "nutri": it.get("nutri") or "",
        "tip": it.get("tip") or "",
        "keep": it.get("keep") or "",
        "trim": it.get("trim") or "",
        "region": it.get("region") or "",
        "n_dish": it.get("n_dish") or 0,
        "credit": it.get("credit") or {},
    }
    # v89.44: 제철 재료 '상품 보기' — 검증된 가정용 소분 상품이 있을 때만 shop 을 붙인다.
    # 없으면 키를 아예 넣지 않는다(임시 링크·추정가·'준비 중' 금지).
    sh = _season_shop(name)
    if sh:
        out["shop"] = sh
    return out


# ── v89.44: 제철 재료 '상품 보기' 검증 (v89.45: 제철 전용 완화 기준 추가) ─────
# 2026-12-27 감사(audit_seasonal_110.csv)와 같은 기준:
#   · coupang_popular 캐시 우선 → 규칙 위반이면 live_prices 대안
#   · AFFSDP 직링크 + lptag=AF0945470 (공용 메인 링크 jz0sMaaSBg 금지) · 가격 > 0
#   · kw_hit 이름일치 · household_issues(실제 price·rocket!) 통과 (기존 _pop_ok 는 price=1 이라 쓰지 않는다)
#   · 표시 규격(pack)이 비면 붙이지 않는다
# v89.45 (2026-12-27): 위 엄격 기준으로 통과하는 상품이 없는 제철 재료만, 아래 '제철 완화 기준'을 한 번 더 본다.
#   (요리 재료의 household_issues·금지어·묶음 규칙은 그대로 — 제철 카드에만 적용)
_SEASON_SHOP = {"at": 0.0, "map": None}
_SEASON_CAP = {"veg": 3000, "small_veg": 1000, "fruit_nut": 2500}   # 제철 흔한 가정용 크기(g/ml)
_SEASON_PC = {"fruit_nut": 22000}                                   # 제철 과일 가정용 박스 가격 상한
_SEASON_CNT_RANGE = re.compile(r"\d+\s*[~\-]\s*\d+\s*(?:입|개|과|미|마리)")   # '4~6입'·'8~10개입' 범위 표기


def _season_household_issues(name, prod, price, rocket=None):
    """v89.45: 제철 재료 전용 가정용 검증 — household_issues 에서 제철만 완화한 항목을 덜어 낸다.
    · OVERSIZE        : _SEASON_CAP(뿌리·잎 채소·과일) 안의 흔한 가정용 크기면 허용 (당근 1kg·대파 1kg·무 1.5kg)
    · PRICE_HIGH      : _SEASON_PC(과일 22,000원) 안이면 허용 (한라봉 2kg 19,980원)
    · NON_ROCKET_HIGH : 비로켓이어도 카테고리 가격 상한 안이면 허용 (홍어 300g 21,900원·생강 300g 6,400원)
    · '4~6입' 같은 개수 범위 표기는 다중개입(MULTIPACK)으로 보지 않는다
    금지어(BAN_WORDS·FOOD_BULK)·진짜 묶음/합포장·규격 미표기·가격 상한 초과는 그대로 막는다."""
    import coupang_popular as _cp
    s = _SEASON_CNT_RANGE.sub(" ", str(prod or ""))
    cat = _cp.category_of(name)
    key, pc = cat[0], cat[4]
    try:
        price = int(price or 0)
    except Exception:
        price = 0
    out = []
    for code in _cp.household_issues(name, s, price, rocket=None):
        if code == "OVERSIZE" and key in _SEASON_CAP:
            amt = _cp.spec_amount(s)
            if amt and amt[0] <= _SEASON_CAP[key] * 1.0001:
                continue
        if code == "PRICE_HIGH" and key in _SEASON_PC and price <= _SEASON_PC[key]:
            continue
        out.append(code)
    return out


def _season_shop_url_ok(url):
    u = str(url or "")
    return (u.startswith("https://link.coupang.com/re/AFFSDP?") and "lptag=AF0945470" in u
            and "jz0sMaaSBg" not in u)


def _season_shop_pack(raw, prod):
    """표시 규격 — 캐시 pack/pack_g 우선, 없으면 상품명에서 추출. '1000g' → '1kg'."""
    pk = str(raw.get("pack") or "").strip()
    pg = raw.get("pack_g")
    if not pk and pg:
        try:
            return _spec_text(float(pg), "g")
        except Exception:
            pass
    if pk:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)", pk, re.I)
        if m:
            val, unit = float(m.group(1)), m.group(2).lower()
            amount = val * 1000.0 if unit in ("kg", "l") else val
            return _spec_text(amount, "ml" if unit in ("ml", "l") else "g")
        return pk
    sp = _pop_spec(prod)
    if sp:
        return _spec_text(sp[0], sp[1])
    return ""


def _season_shop_candidate(name, raw, source, relaxed=False):
    """후보 하나를 감사 기준으로 검증 — 통과하면 shop dict, 아니면 None.
    relaxed=True 면 v89.45 제철 완화 기준(_season_household_issues)으로 검증한다."""
    if not isinstance(raw, dict):
        return None
    if not _season_shop_url_ok(raw.get("url")):
        return None
    try:
        price = int(raw.get("price") or 0)
    except Exception:
        price = 0
    if price <= 0:
        return None
    prod = str(raw.get("prod") or "").strip()
    if not prod or not _pop_hit(name, prod):
        return None
    hh_prod = prod.replace("1박스", "1개")       # validate 26번과 같은 가정용 표기 정규화
    if not re.search(r"\d+(?:\.\d+)?\s*(?:kg|g|ml|l)", hh_prod, re.I):
        hh_prod = (hh_prod + " " + str(raw.get("pack") or "")).strip()
    try:
        import coupang_popular as _cp
        rocket = raw.get("rocket") if source == "coupang_popular(API)" else None
        if relaxed:
            issues = _season_household_issues(name, hh_prod, price, rocket=rocket)
        else:
            issues = _cp.household_issues(name, hh_prod, price, rocket=rocket)
    except Exception:
        return None
    if issues:
        return None
    pack = _season_shop_pack(raw, prod)
    if not pack:
        return None
    return {"prod": prod, "pack": pack, "price": price,
            "url": str(raw.get("url")), "src": source}


def _season_shop_pick(name, popular, live):
    """v89.45: 엄격 기준(캐시→live) 먼저, 통과 상품이 없을 때만 제철 완화 기준(캐시→live).
    엄격 기준으로 이미 READY 인 제철 재료는 완화 기준에 닿지 않아 상품이 바뀌지 않는다."""
    cand = (_season_shop_candidate(name, popular, "coupang_popular(API)")
            or _season_shop_candidate(name, live, "live_prices"))
    if not cand:
        cand = (_season_shop_candidate(name, popular, "coupang_popular(API)", relaxed=True)
                or _season_shop_candidate(name, live, "live_prices", relaxed=True))
    return cand


def _season_shop_map():
    now = datetime.now(KST).timestamp()
    if _SEASON_SHOP["map"] is not None and now - _SEASON_SHOP["at"] < 300:
        return _SEASON_SHOP["map"]
    live = live_prices()
    out = {}
    for nm in (seasonal_data().get("items") or {}):
        cand = _season_shop_pick(nm, _popular_of(nm), live.get(nm))
        if cand:
            out[nm] = cand
    _SEASON_SHOP["map"] = out
    _SEASON_SHOP["at"] = now
    return out


def _season_shop(name):
    return _season_shop_map().get(name)


# v71: 제철 식재료 '전체' 탭 표시 순서 — 수산물 → 과일 → 채소 (같은 분류 안은 원래 월별 순서 유지)
_SEASON_ORDER = {"수산물": 0, "과일": 1, "채소": 2}


@app.get("/api/seasonal")
def api_seasonal():
    """제철 음식 — 12개월 품목. 이번 달(now)도 함께 준다."""
    data = seasonal_data()
    months = data.get("months") or {}
    items = data.get("items") or {}
    out = []
    for m in range(1, 13):
        rows = [r for r in (_season_item(n) for n in (months.get(str(m)) or [])) if r]
        rows.sort(key=lambda r: _SEASON_ORDER.get(r.get("cat"), 9))   # v71: 수산물 → 과일 → 채소
        out.append({"m": m, "items": rows})
    now_m = datetime.now(KST).month
    return jsonify(at=data.get("at"), note=data.get("note") or "", now=now_m,
                   total=len(items), months=out)


@app.get("/api/seasonal/dishes")
def api_seasonal_dishes():
    """이 제철 재료로 만들 수 있는 우리 요리 — 주재료인 요리 먼저, 그다음 1인분 값이 낮은 순."""
    name = (request.args.get("n") or "").strip()
    it = (seasonal_data().get("items") or {}).get(name)
    if not it:
        return jsonify(item=None, dishes=[]), 404
    try:
        limit = int(request.args.get("limit") or 12)
    except Exception:
        limit = 12
    try:
        offset = int(request.args.get("offset") or 0)
    except Exception:
        offset = 0
    limit = max(1, min(limit, 120))
    offset = max(0, offset)
    idx = seasonal_by_ing()
    seen, rows = set(), []
    for alias in (it.get("alias") or [name]):
        for r in idx.get(alias, []):
            k = str(r.get("k"))
            if k in seen:
                continue
            seen.add(k)
            rows.append(r)
    main_names = set(it.get("alias") or [name])
    rows.sort(key=lambda r: (0 if main_names & set(r.get("main") or []) else 1,
                             int(r.get("per") or 0) or 10 ** 9))
    durs = _durs_map()
    out = []
    for r in rows[offset:offset + limit]:
        _k66 = str(r.get("k") or "")
        _sh66 = shorts_of(_k66) or {}
        _cal66 = calorie_of(_k66)
        out.append({
            "k": r.get("k"), "name": r.get("name"), "cat": r.get("idtype") or "",
            "display_title": str(_display_titles().get(_k66) or ""),
            "image_t": img_out(r.get("image_t") or r.get("image") or ""),
            "desc": desc_of(_k66),
            "per": r.get("per") or 0, "steps": r.get("steps") or 0,
            "main": bool(main_names & set(r.get("main") or [])),
            "channel": str((r.get("video") or {}).get("channel") or "").strip(),
            # v89.66: 홈 master64Card 와 같은 2열 큰 카드 정보(칼로리·조회수·쇼츠 길이·쇼츠 유무)
            "kcal": (_cal66[0] if _cal66 else 0),
            "views": int(_sh66.get("views") or 0),
            "dur": int(durs.get(_k66) or _sh66.get("dur") or 0),
            "has_shorts": bool(_sh66),
        })
    srcs = [{"org": s.get("org"), "title": s.get("title"), "url": s.get("url")}
            for s in (it.get("src") or []) if s.get("url")]
    return jsonify(item=_season_item(name), total=len(rows), offset=offset, limit=limit,
                   dishes=out, sources=srcs[:6])


# ── 식재료 뉴스 (data/stories.json) ──────────────────────────────
# 6대 주제(보관법·고르는법·손질법·해동·핏물·비린내·세척법) 24편 + 조리 원리·상식 10편.
# 요리·재료는 이름으로 연결하고, 고조회수 영상 기반 편은 영상 ID·채널·조회수·길이·핵심 방법을 함께 내려준다.
_STORY = {"data": None, "at": 0.0, "by_name": None}


def stories_data():
    now = datetime.now(KST).timestamp()
    if _STORY["data"] is None or now - _STORY["at"] > 600:
        _STORY["data"] = _read_json("stories.json") or {"items": []}
        _STORY["at"] = now
    return _STORY["data"]


def _story_index():
    """요리 이름 → index 행 (이름이 정확히 같은 것만).

    v74: 동명 요리(레거시 / 유튜브 영상)가 있으면 영상(video)이 붙은 요리를 먼저 고른다 —
    식재료 뉴스 연관요리의 '영상이 바로 뜨는 요리' 우선 순서를 이름 정리 후에도 유지한다."""
    if _STORY["by_name"] is None:
        idx = {}
        for r in menu_rows():
            if is_hidden(r.get("k")):
                continue
            nm = str(r.get("name") or "")
            cur = idx.get(nm)
            if cur is None or (not cur.get("video") and r.get("video")):
                idx[nm] = r
        _STORY["by_name"] = idx
    return _STORY["by_name"]


@app.get("/api/stories")
def api_stories():
    """식재료 뉴스 — 136편(유튜브 6대 주제 126편 + 조리 원리·상식 10편)과 글마다 연결한 우리 요리·재료, 영상 정보."""
    data = stories_data()
    idx = _story_index()
    sea_items = seasonal_data().get("items") or {}
    base_dir = os.path.dirname(os.path.abspath(__file__))
    out = []
    for it in (data.get("items") or []):
        dishes, seen = [], set()
        for name in (it.get("dishes") or []):
            r = idx.get(str(name))
            if not r or str(r.get("k")) in seen:
                continue
            seen.add(str(r.get("k")))
            dishes.append({"k": r.get("k"), "name": r.get("name"),
                           "display_title": str(_display_titles().get(str(r.get("k")) or "") or ""),
                           "image_t": img_out(r.get("image_t") or r.get("image") or ""),
                           "desc": desc_of(r.get("k")),
                           "per": r.get("per") or 0,
                           "new": bool(r.get("new")),
                           "channel": str((r.get("video") or {}).get("channel") or "").strip(),
                           "has_video": bool(r.get("video")) and not bool((r.get("video") or {}).get("no_embed"))})
        # v89.7: 카드 썸네일 — 기사 전용 AI 실사(/static/news/<story_id>.jpg) → 대표 재료 제철 사진
        #       → (제목이 같은 주제인 허용 3편만) 연관 요리 폴백. 오매칭 dish 폴백은 제거.
        sid = str(it.get("id") or "")
        thumb = ""
        if sid:
            np = f"/static/news/{sid}.jpg"
            if os.path.isfile(os.path.join(base_dir, np.lstrip("/"))):
                thumb = np
        ings = it.get("ings") or []
        ig0 = ings[0] if ings else ""
        if not thumb and ig0 and ig0 in sea_items and sea_items[ig0].get("img"):
            img_path = str(sea_items[ig0].get("img"))
            if os.path.isfile(os.path.join(base_dir, img_path.split("?")[0].lstrip("/"))):
                thumb = img_path
        if not thumb and dishes and sid in (
                "frozen-bread-toast-kit", "chicken-bokkeumtang-odor", "dongtaetang-odor"):
            thumb = img_out(dishes[0].get("image_t") or "")
        thumb = img_out(thumb)
        row = {
            "id": it.get("id") or "", "tag": it.get("tag") or "",
            "title": it.get("title") or "", "sum": it.get("sum") or "",
            "body": it.get("body") or [], "tip": it.get("tip") or "",
            "points": it.get("points") or [],
            "vid": it.get("vid") or "", "channel": it.get("channel") or "",
            "views": int(it.get("views") or 0), "dur": it.get("dur") or "",
            "dishes": dishes, "ings": it.get("ings") or [], "thumb": thumb,
            "src": [{"t": s.get("t") or "", "u": s.get("u") or ""}
                    for s in (it.get("src") or []) if s.get("u")],
            "no_embed": bool(it.get("no_embed")),
        }
        # v73: 임베드 불가(no_embed) 편은 응답에서도 영상 흔적(vid·channel·views·dur·src)을 내리지 않는다
        if row["no_embed"]:
            for _vf in ("vid", "channel", "views", "dur", "src"):
                row.pop(_vf, None)
        out.append(row)
    return jsonify(at=data.get("at"), note=data.get("note") or "",
                   topics=data.get("topics") or [],
                   total=len(out), items=out)


# ── 커뮤니티 (회원가입 없이 활동 닉네임만) ──────────────────────────
# 글·공감은 data/community.json 에 남기고, 재배포·재기동에 날아가지 않게
# 온디맨드 요리(generated.json)와 같은 data-store 브랜치에도 함께 올린다.
CM_PATH = os.path.join(DATA_DIR, "data", "community.json")
CM_REMOTE_PATH = "data/community.json"
CM_CATS = ("집밥인증", "절약꿀팁", "레시피추천", "자유수다")
CM_MAX = 3000                      # 보관하는 글 상한(오래된 글부터 정리)
CM_IMG_MAX = 350 * 1024            # 게시글 사진: 디코딩(원본 바이트) 기준 350KB 이하
CM_IMG_FIELD_MAX = 480 * 1024      # data URL 글자수 상한(잘못된 요청·메모리 방어)
CM_IMG_RE = re.compile(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/]+={0,2})$")
CM_LOCK = threading.Lock()
CM_CACHE = {"at": 0.0, "mtime": 0.0, "data": None}
CM_RATE = {"post": {}, "like": {}, "comment": {}}
CM_CMT_MAX = 200                   # 댓글 내용 길이 상한(글자)
CM_REMOTE = {"tried": False, "ok": None, "error": "", "at": ""}


def _cm_seed():
    """처음 열었을 때 보이는 시드 글 — 실제 요리 이름과 한 그릇 값에 맞춘 일상 글."""
    now = datetime.now(KST)

    def at(minutes):
        return (now - timedelta(minutes=minutes)).isoformat()

    rows = [
        ("집밥하는남자", "집밥인증",
         "오늘 저녁은 김치찌개. 한 그릇 1,780원으로 나오는데 배달로 시키면 9,000원은 넘더라고요. "
         "돼지고기 넣고 묵은지로 끓이니 국물이 더 깊어요.", "김치찌개", 9, 12),
        ("장보기달인", "절약꿀팁",
         "대파 한 단 사면 다 못 쓰고 버리는 게 늘 아까웠는데, 썰어서 냉동해 두면 찌개·볶음에 그대로 써요. "
         "이번 달 장보기 4만원대로 내려갔습니다.", "", 63, 8),
        ("자취5년차", "레시피추천",
         "계란말이 한 그릇 1,080원. 계란 세 개에 대파만 있으면 되니까 냉장고 비었을 때 제일 먼저 만드는 메뉴예요. "
         "약불에서 천천히 말아야 안찢어집니다.", "계란말이", 185, 15),
        ("퇴근후요리", "집밥인증",
         "제육볶음 2,660원. 앞다리살로 했더니 배달 12,000원짜리보다 양이 많아요. "
         "양념은 고추장·간장·설탕을 비슷하게 넣고 마지막에 참기름.", "제육볶음", 430, 6),
        ("월급루팡", "절약꿀팁",
         "배달 앱 결제 내역 보다가 놀랐어요. 한 달에 배달 11번이면 13만원이더라고요. "
         "이번 주는 알리오올리오(1,310원)랑 김치볶음밥(2,960원)만 해 먹었더니 3만원도 안 썼습니다.", "알리오올리오", 1180, 21),
        ("된장러버", "자유수다",
         "된장찌개 3,740원이면 재료값이 좀 있는 편인데, 두부랑 애호박을 한 번에 사면 다음 끼니까지 커버돼서 결국 이득이더라고요. "
         "다들 찌개 재료 남는 건 어떻게 처리하세요?", "된장찌개", 1720, 4),
    ]
    out = []
    seeds = {
        1: "/static/community/seed_kimchi_jjigae.jpg",
        3: "/static/community/seed_gyeranmari.jpg",
    }
    # 시드 글에 붙는 예시 댓글 — 시안에서 댓글 목록이 바로 보이게.
    cmts = {
        1: [("된장러버", "묵은지 넣으면 국물이 확실히 다르죠. 김치 국물도 한 국자 같이 넣으면 더 시원해요.", 7),
            ("자취5년차", "1,780원이면 배달 안 시키게 되네요. 내일 저녁 메뉴로 저장했습니다.", 3)],
        3: [("퇴근후요리", "약불이 핵심이네요. 계란물에 물 한 큰술 넣으면 더 부드러워지더라고요.", 40)],
    }
    for i, (nick, cat, text, dish, mins, likes) in enumerate(rows):
        out.append({"id": "seed%d" % (i + 1), "nick": nick, "cat": cat, "text": text,
                    "dish": dish, "likes": likes, "at": at(mins),
                    "image": seeds.get(i + 1, ""),
                    "comments": [{"id": "seedc%d%s" % (i + 1, chr(97 + j)),
                                  "nick": cn, "text": ct, "created_at": at(m)}
                                 for j, (cn, ct, m) in enumerate(cmts.get(i + 1, []))]})
    return out


def _cm_blank(posts=None):
    return {"at": datetime.now(KST).isoformat(), "posts": list(posts or [])}


def _cm_seed_comments(posts):
    """저장소에 이미 있던 시드 글에도 예시 댓글이 보이게 — 시드 댓글 id로 한 번만 붙인다.

    저장 브랜치에 글이 있는 채로 배포되면 시드가 새로 깔리지 않아 댓글이 비어 보이므로,
    seed1·seed3 처럼 시드 댓글이 있는 글에만(댓글이 비었을 때만) 붙인다.
    """
    want = {}
    for p in _cm_seed():
        if p.get("comments"):
            want[p["id"]] = p["comments"]
    changed = False
    for p in posts:
        rows = want.get(p.get("id"))
        if not rows or p.get("comments"):
            continue
        try:
            t0 = datetime.fromisoformat(str(p.get("at") or ""))
        except Exception:
            t0 = datetime.now(KST)
        p["comments"] = [dict(c, created_at=(t0 + timedelta(minutes=3 * (i + 1))).isoformat())
                         for i, c in enumerate(rows)]
        changed = True
    return changed


def _cm_clean_nick(v):
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    s = "".join(ch for ch in s if ch >= " ")
    return s[:12]


def _cm_clean_image(v):
    """게시글 사진 — 우리 앱 사진(/static/…)이나 올린 사진(data:image/…)만 쓴다."""
    s = str(v or "").strip()
    if not s:
        return ""
    if s.startswith("/static/"):
        return s[:200]
    if s.startswith("data:image/"):
        return s[:CM_IMG_FIELD_MAX]
    return ""


def _cm_image_check(v):
    """올린 사진 검사 — JPEG·PNG·WebP data URL 만, 디코딩 350KB 이하."""
    s = str(v or "").strip()
    if not s:
        return "", ""
    if len(s) > CM_IMG_FIELD_MAX:
        return None, "사진이 너무 커요. 다시 줄여서 올려 주세요."
    m = CM_IMG_RE.match(s)
    if not m:
        return None, "사진은 JPEG·PNG·WebP 형식만 올릴 수 있어요."
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except Exception:
        return None, "사진을 읽지 못했어요. 다시 올려 주세요."
    if len(raw) > CM_IMG_MAX:
        return None, "사진은 350KB까지 올릴 수 있어요. 다시 줄여서 올려 주세요."
    head = raw[:12]
    kind = m.group(1)
    ok = ((kind == "jpeg" and head[:3] == b"\xff\xd8\xff")
          or (kind == "png" and head[:8] == b"\x89PNG\r\n\x1a\n")
          or (kind == "webp" and head[:4] == b"RIFF" and head[8:12] == b"WEBP"))
    if not ok:
        return None, "사진 내용이 형식과 맞지 않아요. 다시 올려 주세요."
    return s, ""


def _cm_clean_cmt(c):
    """댓글 한 개 — id·닉네임·내용(1~200자)·작성 시각만 남긴다."""
    if not isinstance(c, dict) or not c.get("id"):
        return None
    text = str(c.get("text") or "").replace("\r", "").strip()
    if not text:
        return None
    return {"id": str(c.get("id"))[:40],
            "nick": _cm_clean_nick(c.get("nick")) or "집밥러",
            "text": text[:CM_CMT_MAX],
            "created_at": str(c.get("created_at") or c.get("at") or "")}


def _cm_norm(data):
    """파일을 읽어 쓸 수 있는 모양으로 맞춘다(깨진 항목은 버린다)."""
    posts = []
    for p in ((data or {}).get("posts") or []):
        if not isinstance(p, dict) or not p.get("id"):
            continue
        cat = p.get("cat") if p.get("cat") in CM_CATS else CM_CATS[0]
        comments = [c for c in (_cm_clean_cmt(x) for x in (p.get("comments") or [])) if c]
        comments.sort(key=lambda x: x.get("created_at") or "")
        posts.append({
            "id": str(p.get("id"))[:40],
            "nick": _cm_clean_nick(p.get("nick")) or "집밥러",
            "cat": cat,
            "text": str(p.get("text") or "")[:300],
            "dish": str(p.get("dish") or "")[:20],
            "likes": max(0, int(p.get("likes") or 0)),
            "at": str(p.get("at") or ""),
            "image": _cm_clean_image(p.get("image")),
            "comments": comments,
        })
    posts.sort(key=lambda x: x.get("at") or "", reverse=True)
    return {"at": (data or {}).get("at") or datetime.now(KST).isoformat(), "posts": posts}


def _cm_merge_posts(*groups):
    """글 목록 합치기 — 같은 글은 하나로, 공감은 큰 쪽, 댓글은 댓글 id 기준으로 유실 없이 합친다."""
    merged = {}
    for posts in groups:
        for p in (posts or []):
            if not isinstance(p, dict) or not p.get("id"):
                continue
            prev = merged.get(p["id"])
            row = dict(p)
            if prev:
                row["likes"] = max(int(prev.get("likes") or 0), int(p.get("likes") or 0))
                seen, cmts = set(), []
                for c in list(prev.get("comments") or []) + list(p.get("comments") or []):
                    c = _cm_clean_cmt(c)
                    if not c or c["id"] in seen:
                        continue
                    seen.add(c["id"])
                    cmts.append(c)
                cmts.sort(key=lambda x: x.get("created_at") or "")
                row["comments"] = cmts
            merged[p["id"]] = row
    return sorted(merged.values(), key=lambda x: str(x.get("at") or ""), reverse=True)[:CM_MAX]


def _cm_local_get():
    try:
        with open(CM_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _cm_local_put(data):
    try:
        os.makedirs(os.path.dirname(CM_PATH), exist_ok=True)
        tmp = CM_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, CM_PATH)
        return True
    except Exception as e:
        CM_REMOTE["error"] = "local %r" % (e,)
        return False


def _cm_remote_get():
    if not _gh_on():
        return None
    from urllib.parse import quote
    try:
        j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, CM_REMOTE_PATH, quote(GH_BRANCH, safe="")), timeout=10)
        content = (j or {}).get("content") or ""
        if not content:
            return None
        data = json.loads(base64.b64decode(content).decode("utf-8", "ignore"))
        return data if isinstance(data, dict) else None
    except Exception as e:
        if "404" not in str(e):
            CM_REMOTE["error"] = "get %r" % (e,)
        return None


def _cm_remote_put(data):
    """저장 브랜치에 글 목록을 올린다. 원격에 이미 있는 글과 합치고 공감 수는 큰 쪽을 남긴다."""
    if not _gh_on():
        return False
    from urllib.parse import quote
    for attempt in range(3):
        sha, cur = None, []
        try:
            j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, CM_REMOTE_PATH, quote(GH_BRANCH, safe="")), timeout=10)
            sha = (j or {}).get("sha")
            content = (j or {}).get("content") or ""
            if content:
                old = json.loads(base64.b64decode(content).decode("utf-8", "ignore")) or {}
                cur = _cm_norm(old).get("posts") or []
        except Exception as e:
            if "404" not in str(e):
                CM_REMOTE["error"] = "put-get %r" % (e,)
        rows = _cm_merge_posts(cur, (data or {}).get("posts"))
        body = {
            "message": "밥값: 커뮤니티 글 %d개 저장" % len(rows),
            "content": base64.b64encode(json.dumps({"at": datetime.now(KST).isoformat(), "posts": rows},
                                                    ensure_ascii=False).encode("utf-8")).decode("ascii"),
            "branch": GH_BRANCH,
        }
        if sha:
            body["sha"] = sha
        else:
            try:
                _gh_ensure_branch()
            except Exception:
                pass
        try:
            _gh("PUT", "/repos/%s/contents/%s" % (GH_REPO, CM_REMOTE_PATH), body, timeout=12)
            CM_REMOTE.update({"ok": True, "error": "", "at": datetime.now(KST).isoformat()})
            return True
        except Exception as e:
            CM_REMOTE["error"] = "put %r" % (e,)
            time.sleep(0.8 + attempt)
    return False


def _cm_queue_remote(data):
    """저장은 화면 응답을 붙잡지 않게 뒤에서 한다."""
    if not _gh_on():
        return

    def run():
        try:
            _cm_remote_put(data)
        except Exception:
            pass

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        pass


def cm_data():
    """커뮤니티 글 목록 — 로컬 파일 우선, 비었으면 저장소 원본, 그것도 비었으면 시드."""
    try:
        mt = os.path.getmtime(CM_PATH)
    except Exception:
        mt = 0.0
    now = time.time()
    if CM_CACHE["data"] is not None and CM_CACHE["mtime"] == mt and now - CM_CACHE["at"] < 5:
        return CM_CACHE["data"]
    raw = _cm_local_get()
    data = _cm_norm(raw) if raw is not None else None
    # 서버를 새로 켤 때(재배포 포함) 저장 브랜치의 글을 한 번 합쳐 온다 —
    # 저장소에 들어 있던 시드만 남고 이용자가 쓴 글이 사라져 보이지 않게.
    if _gh_on() and not CM_REMOTE["tried"]:
        CM_REMOTE["tried"] = True
        remote = _cm_remote_get()
        if remote and remote.get("posts"):
            data = _cm_blank(_cm_merge_posts(remote.get("posts"), (data or {}).get("posts")))
            _cm_local_put(data)
            try:
                mt = os.path.getmtime(CM_PATH)
            except Exception:
                mt = 0.0
    if data is None or not data.get("posts"):
        data = _cm_blank(_cm_seed())
        _cm_local_put(data)
    elif _cm_seed_comments(data.get("posts") or []):
        _cm_local_put(data)
    CM_CACHE.update({"at": now, "mtime": mt, "data": data})
    return data


def _cm_counts(posts):
    c = {k: 0 for k in CM_CATS}
    for p in posts:
        if p.get("cat") in c:
            c[p["cat"]] += 1
    return c


def _cm_client_ip():
    fwd = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return fwd or (request.remote_addr or "")


def _cm_rate(kind, limit, window):
    """같은 사람이 짧은 시간에 너무 많이 쓰지 않게(글 10분 6건, 공감 1분 30번)."""
    ip = _cm_client_ip()
    now = time.time()
    book = CM_RATE.setdefault(kind, {})
    arr = [t for t in (book.get(ip) or []) if now - t < window]
    if len(arr) >= limit:
        book[ip] = arr
        return False
    arr.append(now)
    book[ip] = arr
    if len(book) > 5000:
        book.clear()
        book[ip] = arr
    return True


@app.get("/api/community")
def api_community():
    """커뮤니티 글 목록(공감 수 포함). ?cat=분류 로 걸러 볼 수 있다."""
    try:
        limit = int(request.args.get("limit") or 60)
    except Exception:
        limit = 60
    limit = max(1, min(200, limit))
    data = cm_data()
    posts = data.get("posts") or []
    cat = (request.args.get("cat") or "").strip()
    counts = _cm_counts(posts)
    rows = [p for p in posts if not cat or cat == "전체" or p.get("cat") == cat][:limit]
    resp = jsonify(ok=True, at=data.get("at"), cats=list(CM_CATS), total=len(posts),
                   counts=counts, posts=rows,
                   storage={"enabled": _gh_on(), "ok": CM_REMOTE.get("ok"),
                            "error": (CM_REMOTE.get("error") or "")[:160]})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/community")
def api_community_post():
    """글 쓰기 — 닉네임(2~12자)·분류·내용(1~300자), 관련 요리명과 음식 사진은 선택."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(ok=False, error="글 내용을 읽지 못했어요."), 400
    nick = _cm_clean_nick(body.get("nick"))
    if len(nick) < 2:
        return jsonify(ok=False, error="활동 닉네임을 2~12자로 먼저 정해 주세요."), 400
    cat = str(body.get("cat") or "").strip()
    if cat not in CM_CATS:
        cat = CM_CATS[0]
    text = str(body.get("text") or "").replace("\r", "").strip()
    if not text:
        return jsonify(ok=False, error="내용을 적어 주세요."), 400
    if len(text) > 300:
        return jsonify(ok=False, error="글은 300자까지 쓸 수 있어요."), 400
    dish = str(body.get("dish") or "").strip()[:20]
    image, why = _cm_image_check(body.get("image"))
    if why:
        return jsonify(ok=False, error=why), 400
    if not _cm_rate("post", 6, 600):
        return jsonify(ok=False, error="조금 전에 여러 번 남겼어요. 잠시 뒤 다시 써 주세요."), 429
    post = {
        "id": "c%s%s" % (int(time.time() * 1000), os.urandom(2).hex()),
        "nick": nick, "cat": cat, "text": text[:300], "dish": dish,
        "likes": 0, "at": datetime.now(KST).isoformat(),
        "image": image or "",
    }
    with CM_LOCK:
        data = _cm_norm(cm_data())
        posts = [post] + [p for p in (data.get("posts") or []) if p.get("id") != post["id"]]
        data = {"at": datetime.now(KST).isoformat(), "posts": posts[:CM_MAX]}
        _cm_local_put(data)
        CM_CACHE.update({"at": time.time(), "mtime": 0.0, "data": data})
        CM_CACHE["mtime"] = os.path.getmtime(CM_PATH) if os.path.exists(CM_PATH) else 0.0
    _cm_queue_remote(data)
    return jsonify(ok=True, post=post, total=len(data.get("posts") or []))


@app.post("/api/community/like")
@app.post("/api/community/<pid>/like")
def api_community_like(pid=None):
    """공감(❤️ 좋아요) — 글 하나의 공감 수를 1 올린다."""
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    pk = str(body.get("id") or pid or "").strip()
    if not pk:
        return jsonify(ok=False, error="어떤 글에 공감하는지 알 수 없어요."), 400
    if not _cm_rate("like", 30, 60):
        return jsonify(ok=False, error="잠시 뒤 다시 눌러 주세요."), 429
    with CM_LOCK:
        data = _cm_norm(cm_data())
        row = None
        for p in data.get("posts") or []:
            if p.get("id") == pk:
                p["likes"] = int(p.get("likes") or 0) + 1
                row = dict(p)
                break
        if row is None:
            return jsonify(ok=False, error="글을 찾지 못했어요."), 404
        data["at"] = datetime.now(KST).isoformat()
        _cm_local_put(data)
        CM_CACHE.update({"at": time.time(), "data": data})
        CM_CACHE["mtime"] = os.path.getmtime(CM_PATH) if os.path.exists(CM_PATH) else 0.0
    _cm_queue_remote(data)
    return jsonify(ok=True, id=pk, likes=row["likes"])


@app.post("/api/community/comment")
@app.post("/api/community/<pid>/comment")
def api_community_comment(pid=None):
    """댓글 달기 — 글 하나에 닉네임(2~12자)·내용(1~200자)을 남긴다."""
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    pk = str(body.get("post_id") or body.get("id") or pid or "").strip()
    if not pk:
        return jsonify(ok=False, error="어떤 글에 댓글을 남기는지 알 수 없어요."), 400
    nick = _cm_clean_nick(body.get("nick"))
    if len(nick) < 2:
        return jsonify(ok=False, error="댓글을 남기려면 활동 닉네임을 2~12자로 정해 주세요."), 400
    text = str(body.get("text") or "").replace("\r", "").strip()
    if not text:
        return jsonify(ok=False, error="댓글 내용을 적어 주세요."), 400
    if len(text) > CM_CMT_MAX:
        return jsonify(ok=False, error="댓글은 200자까지 쓸 수 있어요."), 400
    if not _cm_rate("comment", 15, 60):
        return jsonify(ok=False, error="댓글을 너무 많이 남겼어요. 잠시 뒤 다시 써 주세요."), 429
    with CM_LOCK:
        data = _cm_norm(cm_data())
        row, cmt = None, None
        for p in data.get("posts") or []:
            if p.get("id") != pk:
                continue
            cmt = {"id": "r%s%s" % (int(time.time() * 1000), os.urandom(2).hex()),
                   "nick": nick, "text": text[:CM_CMT_MAX],
                   "created_at": datetime.now(KST).isoformat()}
            p.setdefault("comments", []).append(cmt)
            row = dict(p)
            break
        if row is None:
            return jsonify(ok=False, error="글을 찾지 못했어요."), 404
        data["at"] = datetime.now(KST).isoformat()
        _cm_local_put(data)
        CM_CACHE.update({"at": time.time(), "data": data})
        CM_CACHE["mtime"] = os.path.getmtime(CM_PATH) if os.path.exists(CM_PATH) else 0.0
    _cm_queue_remote(data)
    return jsonify(ok=True, post_id=pk, comment=cmt, count=len(row.get("comments") or []))


@app.get("/api/cuts")
def api_cuts():
    """요리별 고기 부위 추천 (recipes/data/cuts.json)."""
    k = (request.args.get("k") or "").strip()
    rows = _read_json("cuts.json") or {x.get("k"): x for x in _parts("cuts") if x.get("k")}
    if isinstance(rows, dict):
        return jsonify(cut=rows.get(k))
    if isinstance(rows, list):
        for r in rows:
            if str(r.get("k")) == k:
                return jsonify(cut=r)
    return jsonify(cut=None)


@app.get("/api/_parts")
def api_parts():
    return jsonify(menu=len(menu_rows()), ing=len(ingredients()),
                   tools=len(_PART_CACHE.get("tools") or []), top=len(_PART_CACHE.get("top") or []),
                   err=_PART_ERR, chunks=chunk_stats())


@app.get("/api/_store")
def api_store():
    """온디맨드 생성분 영구 저장 상태(토큰 값은 절대 내보내지 않는다)."""
    return jsonify(enabled=_gh_on(), repo=(GH_REPO if _gh_on() else ""),
                   branch=(GH_BRANCH if _gh_on() else ""), path=GEN_REMOTE_PATH,
                   local=bool(_read_json("generated.json")), generated=len(generated()),
                   ok=_STORE.get("ok"), at=_STORE.get("at"), saved=_STORE.get("saved"),
                   pending=_STORE.get("pending"), error=(_STORE.get("error") or "")[:200])


@app.post("/api/track")
def api_track():
    """익명 이용 인사이트 수집(페이지 진입·검색·요리 조회·쿠팡 클릭·전환).

    IP·UA 원문·개인정보는 저장하지 않는다. 봇/헬스체크는 UA 로 걸러 무시한다.
    본문: {"vid": ..., "sid": ..., "events": [{"ev": ...}, ...]} 또는 단일 이벤트 JSON.
    """
    _an_boot()
    if _an_bot(request.headers.get("User-Agent", "")):
        return jsonify(ok=True, ignored="bot", n=0)
    # 내부 점검·검증 접속은 방문자 집계에서 뺀다 (?notrack=1, X-Babgap-Bot, 본문 notrack).
    if (request.args.get("notrack") in ("1", "true", "yes")
            or (request.headers.get("X-Babgap-Bot") or "").strip()
            or (request.headers.get("X-Notrack") or "").strip()):
        return jsonify(ok=True, ignored=True, n=0)
    if (request.content_length or 0) > 24000:
        return jsonify(ok=False, error="too_large", n=0), 413
    data = request.get_json(silent=True)
    if data is None:
        try:
            data = json.loads(request.get_data(as_text=True) or "{}")
        except Exception:
            data = None
    if not isinstance(data, dict):
        return jsonify(ok=False, error="bad_json", n=0), 400
    if str(data.get("notrack") if data.get("notrack") is not None else "").lower() in ("1", "true", "yes"):
        return jsonify(ok=True, ignored=True, n=0)
    events = data.get("events")
    if not isinstance(events, list):
        events = [data]
    events = events[:40]
    vid = _an_clean(data.get("vid"), 64)
    sid = _an_clean(data.get("sid"), 64)
    raw_src = data.get("src") if isinstance(data.get("src"), dict) else {}
    src = {
        "r": raw_src.get("r") if raw_src.get("r") is not None else (data.get("referrer") or data.get("r") or ""),
        "u": raw_src.get("u") if raw_src.get("u") is not None else (data.get("utm_source") or data.get("u") or ""),
        "p": raw_src.get("p") if raw_src.get("p") is not None else (data.get("ref") or data.get("p") or ""),
    }
    req_host = (request.host or "")
    now = datetime.now(KST)
    date = now.strftime("%Y-%m-%d")
    applied = 0
    do_flush = False
    with _AN["lock"]:
        day = _an_buf_day(date)
        for ev in events:
            if not isinstance(ev, dict):
                continue
            try:
                if _an_apply(day, ev, vid, sid, date, src, req_host):
                    applied += 1
            except Exception:
                continue
        if applied:
            day["updated"] = now.isoformat()
            _AN["events"] += applied
            do_flush = (_AN["events"] >= ANALYTICS_FLUSH_EVENTS or
                        (time.time() - _AN["last_flush"] >= ANALYTICS_FLUSH_SECONDS))
    if do_flush:
        _an_flush_async()
    return jsonify(ok=True, n=applied)


@app.get("/api/_insights")
def api_insights():
    """관리자 확인용 이용 인사이트 집계(익명 집계 수치만). 홈 화면에는 노출하지 않는다."""
    _an_boot()
    try:
        days = int(request.args.get("days") or 7)
    except Exception:
        days = 7
    days = max(1, min(60, days))
    now = datetime.now(KST)
    dates = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days - 1, -1, -1)]
    ck = "d%d" % days
    with _AN["lock"]:
        has_buf = bool(_AN["buf"])
    cached = _AN["insights_cache"].get(ck)
    if cached and not has_buf and time.time() - cached[0] < 2.0:
        resp = jsonify(cached[1])
        resp.headers["Cache-Control"] = "no-store"
        return resp
    daily = []
    agg = {
        "search_dish": {}, "search_ing": {}, "search_none": {}, "dishes": {},
        "clicks": {k: 0 for k in _AN_CLICK_TYPES}, "click_ing": {},
        "click_dish": {}, "click_dish_type": {}, "events": {}, "share_dish": {},
    }
    agg_sources = {}
    tot_pv = tot_sessions = uv_sum = 0
    for date in dates:
        day = _an_get_day(date)
        clicks = {k: int(v or 0) for k, v in (day.get("clicks") or {}).items()}
        evs = {k: int(v or 0) for k, v in (day.get("events") or {}).items()}
        searches = sum(int(v or 0) for v in (day.get("search_dish") or {}).values())
        searches += sum(int(v or 0) for v in (day.get("search_ing") or {}).values())
        searches += sum(int(v or 0) for v in (day.get("search_none") or {}).values())
        day_srcs = []
        for nm, rw in (day.get("sources") or {}).items():
            if not isinstance(rw, dict) or not nm:
                continue
            spv = int(rw.get("pv") or 0)
            suv = int(rw.get("uv") if rw.get("uv") is not None else len(set(rw.get("visitors") or [])))
            sses = int(rw.get("sessions") if rw.get("sessions") is not None else len(set(rw.get("session_ids") or [])))
            sclk = int(rw.get("clicks") or 0)
            day_srcs.append({"source": nm, "pv": spv, "uv": suv, "sessions": sses, "clicks": sclk})
            cs = agg_sources.setdefault(nm, {"source": nm, "pv": 0, "uv": 0, "sessions": 0, "clicks": 0})
            cs["pv"] += spv
            cs["uv"] += suv
            cs["sessions"] += sses
            cs["clicks"] += sclk
        day_srcs.sort(key=lambda x: (-x["pv"], -x["sessions"], -x["clicks"], x["source"]))
        row = {
            "date": date,
            "pv": int(day.get("pv") or 0),
            "uv": int(day.get("uv") or 0),
            "sessions": int(day.get("sessions") or 0),
            "clicks": clicks,
            "clicks_total": sum(clicks.values()),
            "events": evs,
            "searches": searches,
            "sources": day_srcs,
        }
        daily.append(row)
        tot_pv += row["pv"]
        uv_sum += row["uv"]
        tot_sessions += row["sessions"]
        for key in ("search_dish", "search_ing", "search_none", "click_dish", "events", "share_dish"):
            for k2, v2 in (day.get(key) or {}).items():
                agg[key][k2] = agg[key].get(k2, 0) + int(v2 or 0)
        for k2, v2 in clicks.items():
            agg["clicks"][k2] = agg["clicks"].get(k2, 0) + v2
        for key in ("click_ing", "click_dish_type"):
            for k2, mp in (day.get(key) or {}).items():
                t2 = agg[key].setdefault(k2, {})
                for k3, v3 in (mp or {}).items():
                    t2[k3] = t2.get(k3, 0) + int(v3 or 0)
        for k2, v2 in (day.get("dishes") or {}).items():
            if not isinstance(v2, dict):
                continue
            cur = agg["dishes"].setdefault(k2, {"name": v2.get("name") or "", "n": 0})
            cur["n"] += int(v2.get("n") or 0)
            if v2.get("name"):
                cur["name"] = v2["name"]

    def _tops(mp, limit=10):
        return sorted(mp.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]

    def _top_q(mp, limit=10):
        return [{"q": k, "n": v} for k, v in _tops(mp, limit)]

    def _top_name(mp, limit=10):
        return [{"name": k, "n": v} for k, v in _tops(mp, limit)]

    def _top_dish(mp, limit=10):
        return [{"dish": k, "n": v} for k, v in _tops(mp, limit)]

    by_type = dict(agg["clicks"])
    by_ing = {k: _top_name(mp, 10) for k, mp in agg["click_ing"].items() if mp}
    for k in ("low", "pop", "tool", "conv"):
        by_ing.setdefault(k, [])
    by_dish_type = {k: _top_dish(mp, 8) for k, mp in agg["click_dish_type"].items() if mp}
    top_dishes = [{"k": k, "name": v.get("name") or "", "n": v.get("n") or 0}
                  for k, v in sorted(agg["dishes"].items(),
                                     key=lambda kv: (-(kv[1].get("n") or 0), kv[0]))[:10]]
    events = dict(agg["events"])
    for k in ("share_card", "install_click", "install_accept"):
        events.setdefault(k, 0)
    src_pv_total = sum(v["pv"] for v in agg_sources.values())
    sources_total = []
    for v in sorted(agg_sources.values(),
                    key=lambda x: (-x["pv"], -x["sessions"], -x["clicks"], x["source"])):
        it = dict(v)
        it["share"] = round(it["pv"] * 100.0 / src_pv_total, 1) if src_pv_total else 0.0
        sources_total.append(it)
    sources_daily = [{"date": r["date"], "sources": r["sources"]} for r in daily]
    payload = {
        "ok": True,
        "generated": now.isoformat(),
        "days": days,
        "from": dates[0],
        "to": dates[-1],
        "today": daily[-1],
        "daily": daily,
        "totals": {
            "pv": tot_pv,
            "uv_today": daily[-1]["uv"],
            "uv_sum": uv_sum,
            "sessions": tot_sessions,
            "clicks": by_type,
            "clicks_total": sum(by_type.values()),
            "events": events,
        },
        "top_searches": {
            "dish": _top_q(agg["search_dish"], 10),
            "ing": _top_q(agg["search_ing"], 10),
            "none": _top_q(agg["search_none"], 10),
        },
        "top_dishes": top_dishes,
        "clicks": {
            "by_type": by_type,
            "by_ing": by_ing,
            "by_dish": _top_dish(agg["click_dish"], 10),
            "by_dish_type": by_dish_type,
        },
        "share_dish": _top_name(agg["share_dish"], 10),
        "sources": {
            "total": sources_total,
            "daily": sources_daily,
            "uv_note": "uv·sessions 합계는 일별 중복 제거 값을 더한 수(기간 내 재방문은 채널 간 중복될 수 있음)",
        },
        "storage": {
            "enabled": _gh_on(),
            "branch": (GH_BRANCH if _gh_on() else ""),
            "path": "%s/YYYY-MM-DD.json" % ANALYTICS_REMOTE_DIR,
            "pending": _AN["events"],
            "last_flush": _AN["last_flush_at"],
            "last_ok": _AN["last_ok"],
            "last_error": (_AN["last_error"] or "")[:200],
        },
    }
    _AN["insights_cache"][ck] = (time.time(), payload)
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ── v89.41: 오류 신고 — 공개 접수(POST /api/report) 1개 + 운영팀 전용 비공개 조회 ──────
# 원칙(2026-12-27 태진님 지시): 방문자 화면에는 접수만. 목록·누적 건수·처리 상태는
# 우리만 본다 — 조회·상태 변경은 Render 환경변수 REPORT_ADMIN_KEY 와 일치할 때만 200, 아니면 404.
# 개인정보 입력칸 없음·IP 원문 미저장(레이트리밋용 해시만 메모리). 저장은 비공개 저장소
# rlaxowls1267-png/babgap-data-store 의 data-store 브랜치 reports/YYYY-MM-DD.json.
REPORT_DIR = "reports"
REPORT_TYPES = ("영상이 안 맞아요", "재료·레시피 오류", "가격·링크 오류", "기타")
REPORT_STATUSES = ("new", "checked", "fixed", "hidden", "test_done")
REPORT_ADMIN_KEY = os.environ.get("REPORT_ADMIN_KEY", "")
REPORT_LOCAL_DIR = os.path.join(DATA_DIR, "data", "reports")
REPORT_LOCK = threading.Lock()
REPORT_RL = {"lock": threading.Lock(), "hits": {}}
REPORT_STATE = {"saved": 0, "last_ok": "", "last_error": ""}
REPORT_K_RE = re.compile(r"^[a-z0-9-]{1,64}$")
REPORT_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _rp_clean(s, n):
    """제어문자 제거·trim·길이 제한. 메모는 평문 그대로 저장(출력은 텍스트로만)."""
    s = str(s if s is not None else "")
    s = "".join(ch for ch in s if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    s = s.replace("\r", " ").strip()
    return s[:n]


def _rp_ip_hash():
    """레이트리밋 전용 IP 해시(원문 저장·출력 안 함)."""
    xff = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    ip = xff or (request.remote_addr or "")
    return hashlib.sha256(("bg-rep|" + ip).encode("utf-8")).hexdigest()[:16]


def _rp_rate_ok():
    """IP 해시 기준 메모리 레이트리밋 — 분 2 · 시간 10 · 일 30."""
    now = time.time()
    key = _rp_ip_hash()
    with REPORT_RL["lock"]:
        hits = REPORT_RL["hits"]
        arr = [t for t in (hits.get(key) or []) if now - t < 86400]
        if sum(1 for t in arr if now - t < 60) >= 2:
            hits[key] = arr
            return False
        if sum(1 for t in arr if now - t < 3600) >= 10:
            hits[key] = arr
            return False
        if len(arr) >= 30:
            hits[key] = arr
            return False
        arr.append(now)
        hits[key] = arr
        if len(hits) > 5000:
            for k0 in [k1 for k1, v1 in hits.items() if not v1 or now - max(v1) > 86400][:2000]:
                hits.pop(k0, None)
    return True


def _rp_local_path(date):
    return os.path.join(REPORT_LOCAL_DIR, "%s.json" % date)


def _rp_norm(data, date):
    out = {"date": date, "updated": "", "items": []}
    if isinstance(data, dict):
        out["updated"] = str(data.get("updated") or "")
        items = data.get("items")
        if isinstance(items, list):
            out["items"] = [x for x in items if isinstance(x, dict)]
    return out


def _rp_local_get(date):
    try:
        with open(_rp_local_path(date), encoding="utf-8") as f:
            return _rp_norm(json.load(f), date)
    except Exception:
        return _rp_norm(None, date)


def _rp_local_put(date, cur):
    try:
        os.makedirs(REPORT_LOCAL_DIR, exist_ok=True)
        with open(_rp_local_path(date), "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False)
        return True
    except Exception as e:
        REPORT_STATE["last_error"] = "local %r" % (e,)
        return False


def _rp_date_ok(s):
    s = str(s or "").strip()
    if not REPORT_DATE_RE.match(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except Exception:
        return False


def _rp_remote_path(date):
    return "%s/%s.json" % (REPORT_DIR, date)


def _rp_get_day(date):
    """관리자 조회용 — 저장 브랜치의 reports/<date>.json(없으면 로컬). (day, sha)"""
    if not _gh_on():
        return _rp_local_get(date), None
    from urllib.parse import quote
    rpath = _rp_remote_path(date)
    try:
        j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, rpath, quote(GH_BRANCH, safe="")), timeout=8)
    except Exception as e:
        if getattr(e, "code", None) == 404 or "404" in str(e):
            return _rp_norm(None, date), None
        raise
    sha = (j or {}).get("sha")
    content = (j or {}).get("content") or ""
    if not content:
        return _rp_norm(None, date), sha
    try:
        return _rp_norm(json.loads(base64.b64decode(content).decode("utf-8", "ignore")), date), sha
    except Exception:
        return _rp_norm(None, date), sha


def _rp_save_day(date, rec):
    """reports/<date>.json 에 신고 1건을 병합 저장한다. GH_TOKEN 없으면 로컬 파일.
    실패해도 예외를 올리지 않고 상태만 남긴다(접수 응답은 항상 조용히 ok)."""
    now_iso = datetime.now(KST).isoformat()
    with REPORT_LOCK:
        if not _gh_on():
            cur = _rp_local_get(date)
            cur["items"].append(rec)
            cur["date"] = date
            cur["updated"] = now_iso
            ok = _rp_local_put(date, cur)
            if ok:
                REPORT_STATE.update({"saved": REPORT_STATE.get("saved", 0) + 1, "last_ok": now_iso})
            return ok
        from urllib.parse import quote
        rpath = _rp_remote_path(date)
        for attempt in range(3):
            sha = None
            cur = _rp_norm(None, date)
            try:
                j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, rpath, quote(GH_BRANCH, safe="")), timeout=8)
                sha = (j or {}).get("sha")
                content = (j or {}).get("content") or ""
                if content:
                    cur = _rp_norm(json.loads(base64.b64decode(content).decode("utf-8", "ignore")), date)
            except Exception as e:
                if getattr(e, "code", None) != 404 and "404" not in str(e):
                    REPORT_STATE["last_error"] = "get %r" % (e,)
                    time.sleep(0.8 + attempt)
                    continue
                try:
                    _gh_ensure_branch()
                except Exception:
                    pass
            cur["items"].append(rec)
            cur["date"] = date
            cur["updated"] = now_iso
            body = {
                "message": "밥값: 오류 신고 %s 접수" % date,
                "content": base64.b64encode(json.dumps(cur, ensure_ascii=False,
                                                        separators=(",", ":")).encode("utf-8")).decode("ascii"),
                "branch": GH_BRANCH,
            }
            if sha:
                body["sha"] = sha
            try:
                _gh("PUT", "/repos/%s/contents/%s" % (GH_REPO, rpath), body, timeout=12)
                _rp_local_put(date, cur)
                REPORT_STATE.update({"saved": REPORT_STATE.get("saved", 0) + 1, "last_ok": now_iso,
                                     "last_error": ""})
                return True
            except Exception as e:
                REPORT_STATE["last_error"] = "put %r" % (e,)
                time.sleep(0.8 + attempt)
        return False


def _rp_update_status(date, rid, status):
    """관리자 전용 — reports/<date>.json 에서 id 가 rid 인 항목의 status 를 바꾼다."""
    now_iso = datetime.now(KST).isoformat()
    with REPORT_LOCK:
        if not _gh_on():
            cur = _rp_local_get(date)
            for it in cur["items"]:
                if it.get("id") == rid:
                    it["status"] = status
                    it["checked_at"] = now_iso
                    cur["updated"] = now_iso
                    _rp_local_put(date, cur)
                    return it
            return None
        from urllib.parse import quote
        rpath = _rp_remote_path(date)
        for attempt in range(3):
            sha = None
            cur = _rp_norm(None, date)
            try:
                j = _gh("GET", "/repos/%s/contents/%s?ref=%s" % (GH_REPO, rpath, quote(GH_BRANCH, safe="")), timeout=8)
                sha = (j or {}).get("sha")
                content = (j or {}).get("content") or ""
                if content:
                    cur = _rp_norm(json.loads(base64.b64decode(content).decode("utf-8", "ignore")), date)
            except Exception as e:
                REPORT_STATE["last_error"] = "get %r" % (e,)
                time.sleep(0.8 + attempt)
                continue
            hit = None
            for it in cur["items"]:
                if it.get("id") == rid:
                    it["status"] = status
                    it["checked_at"] = now_iso
                    hit = it
                    break
            if hit is None:
                return None
            cur["date"] = date
            cur["updated"] = now_iso
            body = {
                "message": "밥값: 오류 신고 %s 처리 상태 %s" % (date, status),
                "content": base64.b64encode(json.dumps(cur, ensure_ascii=False,
                                                        separators=(",", ":")).encode("utf-8")).decode("ascii"),
                "branch": GH_BRANCH,
            }
            if sha:
                body["sha"] = sha
            try:
                _gh("PUT", "/repos/%s/contents/%s" % (GH_REPO, rpath), body, timeout=12)
                _rp_local_put(date, cur)
                return hit
            except Exception as e:
                REPORT_STATE["last_error"] = "put %r" % (e,)
                time.sleep(0.8 + attempt)
        return None


def _rp_admin_ok():
    """X-Admin-Key 헤더가 REPORT_ADMIN_KEY 와 같을 때만 통과(쿼리 문자열 키는 허용 안 함)."""
    if not REPORT_ADMIN_KEY:
        return False
    key = (request.headers.get("X-Admin-Key") or "").strip()
    if not key:
        return False
    try:
        return hmac.compare_digest(key.encode("utf-8"), REPORT_ADMIN_KEY.encode("utf-8"))
    except Exception:
        return False


@app.post("/api/report")
def api_report():
    """공개 오류 신고 접수(유일한 공개 창구). 응답은 {"ok": true} 뿐 — 목록·건수·상태 없음."""
    if (request.content_length or 0) > 4000:
        return jsonify(ok=False, error="too_large"), 413
    data = request.get_json(silent=True)
    if data is None:
        try:
            data = json.loads(request.get_data(as_text=True) or "{}")
        except Exception:
            data = None
    if not isinstance(data, dict):
        return jsonify(ok=False, error="bad_json"), 400
    cat = _rp_clean(data.get("category") if data.get("category") is not None else data.get("type"), 40)
    if cat not in REPORT_TYPES:
        return jsonify(ok=False, error="category"), 400
    dish_key = _rp_clean(data.get("dish_key") if data.get("dish_key") is not None else data.get("dish_k"), 64)
    if dish_key and not REPORT_K_RE.match(dish_key):
        return jsonify(ok=False, error="dish_key"), 400
    dish_name = _rp_clean(data.get("dish_name"), 80)
    memo = _rp_clean(data.get("memo"), 200)
    if not dish_name and not memo:
        return jsonify(ok=False, error="empty"), 400
    if not _rp_rate_ok():
        resp = jsonify(ok=False, error="too_many")
        resp.status_code = 429
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Retry-After"] = "60"
        return resp
    now = datetime.now(KST)
    rec = {
        "id": hashlib.sha1((now.isoformat() + "|" + os.urandom(8).hex()).encode("utf-8")).hexdigest()[:10],
        "ts": now.isoformat(),
        "dish_key": dish_key,
        "dish_name": dish_name,
        "category": cat,
        "memo": memo,
        "status": "new",
    }
    if data.get("is_test") is True and _rp_admin_ok():
        rec["is_test"] = True
        rec["status"] = "test_done"
    try:
        _rp_save_day(now.strftime("%Y-%m-%d"), rec)
    except Exception as e:
        REPORT_STATE["last_error"] = "save %r" % (e,)
    resp = jsonify(ok=True)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/_reports")
def api_reports_list():
    """운영팀 전용 오류 신고 목록(비공개). 관리자 키 없거나 틀리면 404."""
    if not _rp_admin_ok():
        return jsonify(error="not_found"), 404
    date = (request.args.get("date") or "").strip()
    if not date:
        date = datetime.now(KST).strftime("%Y-%m-%d")
    if not _rp_date_ok(date):
        return jsonify(ok=False, error="date"), 400
    try:
        day, _sha = _rp_get_day(date)
    except Exception:
        day, _sha = _rp_norm(None, date)
    items = list(day.get("items") or [])
    st = (request.args.get("status") or "").strip()
    if st:
        items = [x for x in items if str(x.get("status") or "") == st]
    items.sort(key=lambda x: str(x.get("ts") or ""), reverse=True)
    payload = {
        "ok": True,
        "date": date,
        "count": len(items),
        "total": len(day.get("items") or []),
        "items": items,
        "updated": day.get("updated") or "",
    }
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/_reports/<rid>/status")
def api_report_status(rid):
    """운영팀 전용 처리 상태 변경(new → checked → fixed → hidden). 관리자 키 필수."""
    if not _rp_admin_ok():
        return jsonify(error="not_found"), 404
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        data = {}
    st = _rp_clean(data.get("status") or request.args.get("status"), 20)
    if st not in REPORT_STATUSES:
        return jsonify(ok=False, error="status"), 400
    rid = str(rid or "").strip()
    if not re.match(r"^[0-9a-f]{6,40}$", rid):
        return jsonify(ok=False, error="id"), 400
    date = _rp_clean(data.get("date") or request.args.get("date"), 10)
    dates = [date] if _rp_date_ok(date) else [
        (datetime.now(KST) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(8)]
    try:
        hit = None
        hit_date = ""
        for d0 in dates:
            hit = _rp_update_status(d0, rid, st)
            if hit is not None:
                hit_date = d0
                break
    except Exception:
        hit = None
    if hit is None:
        return jsonify(ok=False, error="not_found"), 404
    resp = jsonify(ok=True, date=hit_date, item=hit)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/tools_top")
def api_tools_top():
    """효율·범용 추천 조리도구 순위(recipes/data/tools_top.json)."""
    rows = _read_json("tools_top.json") or _parts("top")
    return jsonify(tools=rows if isinstance(rows, list) else [])


def _tools_out(rows):
    """도구 목록의 이름 키를 name 과 n 둘 다로 내려 준다(화면이 어느 쪽을 읽어도 되게).
    v89: 각 도구의 쿠팡 링크(links[].url)와 url 을 파트너스 API 인기 상품(캐시)으로 바꾼다.
    v89.14 (2026-12-24): _pop_hit 검증 없이 붙이던 오매칭(거품기→세안용 버블메이커, 시루→미니시루떡,
    밀대→물밀대, 야채 다지기→슬라이서, 실리콘 냄비 거름망→튀는기름 덮개 등)을 차단."""
    out = []
    for t in rows or []:
        if not isinstance(t, dict):
            continue
        name = t.get("name") or t.get("n") or ""
        row = dict(t)
        row["name"] = name
        row["n"] = name
        _pu = _popular_of(name)
        _url = ""
        if _pu and _pu.get("url") and _pop_ok(name, _pu.get("prod"), kind="tool"):
            _url = _pu["url"]
        # v89.15: 상품 링크가 없으면 공용 링크(jz0sMaaSBg)로 fallback하지 않고 빈 값으로 둔다
        if _url:
            row["url"] = _url
        else:
            row.pop("url", None)
        if isinstance(row.get("links"), dict):
            row["links"] = {kk: _url for kk in row["links"].keys()}
        elif isinstance(row.get("links"), list):
            links = []
            for ln in row["links"]:
                ln2 = dict(ln) if isinstance(ln, dict) else ln
                if isinstance(ln2, dict) and ln2.get("shop") == "coupang":
                    ln2["url"] = _url
                links.append(ln2)
            row["links"] = links
        out.append(row)
    return out


@app.get("/api/popular")
def api_popular():
    """v89: 쿠팡 파트너스 API 인기 상품 캐시(정규화 키 → 링크). 주방꿀템·조리도구 단어 링크용.
    v89.14 (2026-12-24): 검증(_pop_hit + 도구 규격·금지어)을 통과한 항목만 내려 준다."""
    items, at = {}, None
    try:
        import coupang_popular as _cp
        m = _cp.lookup_map()
        ca = _cp.load()
        for k, v in m.items():
            q = v.get("q") or k
            prod = v.get("prod") or ""
            try:
                ok = bool(prod) and _cp.kw_hit(q, prod)
                if ok and _cp._is_tool(q, ""):
                    ok = not _cp.household_issues(q, prod, 1, kind="tool", rocket=True)
                if ok:
                    ok = not any(w in prod.lower() for w in _cp.TOOL_WRONG)
            except Exception:
                ok = False
            if ok:
                u = v.get("url") or ""
                ok = bool(u) and "AFFSDP" in u and "lptag=AF0945470" in u and "jz0sMaaSBg" not in u
            if ok:
                items[k] = {"u": v.get("url"), "p": prod, "pr": v.get("price")}
        at = ca.get("at")
    except Exception:
        items, at = {}, None
    resp = jsonify(items=items, at=at)
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp


@app.get("/api/tools")
def api_tools():
    """요리별 조리도구 — 요리 조각의 tools[] 우선, 없으면 data/tools.json."""
    k = (request.args.get("k") or "").strip()
    row = menu_by_k().get(k)
    if row is not None:
        if row.get("tools"):
            d = dish_by_k(k)
            if d and d.get("tools"):
                return jsonify(tools=_tools_out(d["tools"]))
        return jsonify(tools=[])
    rows = _read_json("tools.json") or _parts("tools")
    if not isinstance(rows, list):
        return jsonify(tools=[])
    for r in rows:
        if str(r.get("k")) == k:
            return jsonify(tools=_tools_out(r.get("tools") or []))
    return jsonify(tools=[])


# v49: 로고는 `?v=49` 버전 꼬리표와 함께 24시간 캐시한다(매번 재검증하다 iOS 에서 물음표로 멈추던 문제 방지).
# 경량본은 WebP(21~27KB) — 구형·실패 시 PNG 팔레트본(46~47KB)으로 자동 폴백한다.
LOGO_CACHE = "public, max-age=86400"


@app.get("/babgap-sign.png")
def web_sign():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "babgap-sign.png",
                               mimetype="image/png")
    resp.headers["Cache-Control"] = LOGO_CACHE
    return resp


@app.get("/babgap-sign.webp")
def web_sign_webp():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "babgap-sign.webp",
                               mimetype="image/webp")
    resp.headers["Cache-Control"] = LOGO_CACHE
    return resp


@app.get("/babgap-sign-xmas.png")
def web_sign_xmas():
    """크리스마스 시즌(12/1~12/25 한국시간) 홈 간판 — 12/26 0시부터 위 기본 간판으로 돌아간다."""
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "babgap-sign-xmas.png",
                               mimetype="image/png")
    resp.headers["Cache-Control"] = LOGO_CACHE
    return resp


@app.get("/babgap-sign-xmas.webp")
def web_sign_xmas_webp():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "babgap-sign-xmas.webp",
                               mimetype="image/webp")
    resp.headers["Cache-Control"] = LOGO_CACHE
    return resp


# 공유 카드에 사진을 그리려면 같은 주소(동일 출처)에서 받아야 캔버스가 오염되지 않는다
CARD_IMG_HOSTS = ("upload.wikimedia.org", "www.themealdb.com")   # v75: 만개 핫링크 중계 제거


@app.get("/cardimg")
def card_img():
    """요리 완성 사진을 우리 주소로 중계해 준다(공유 카드용). 허용한 사진 주소만 받는다."""
    from urllib.parse import urlparse
    u = (request.args.get("u") or "").strip()
    p = urlparse(u)
    if p.scheme != "https" or p.netloc not in CARD_IMG_HOSTS:
        return "", 404
    try:
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (babgap)"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = r.read(4000000)
            ctype = r.headers.get("Content-Type") or "image/jpeg"
    except Exception:
        return "", 404
    if not ctype.startswith("image/"):
        return "", 404
    resp = app.response_class(data, mimetype=ctype)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.get("/manifest.webmanifest")
def web_manifest():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "manifest.webmanifest", mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp

_VER_CACHE = {"mtime": 0.0, "ver": ""}


def app_version():
    """v46: 현재 배포된 sw.js 의 CACHE 상수(babgap-vXX)를 버전 문자열로 돌려준다."""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sw.js")
    try:
        mt = os.path.getmtime(p)
        if _VER_CACHE["ver"] and _VER_CACHE["mtime"] == mt:
            return _VER_CACHE["ver"]
        with open(p, encoding="utf-8") as f:
            src = f.read()
        m = re.search(r'const\s+CACHE\s*=\s*"([^"]+)"', src)
        ver = m.group(1) if m else ""
        _VER_CACHE["mtime"] = mt
        _VER_CACHE["ver"] = ver
        return ver
    except Exception:
        return ""


@app.get("/api/_version")
def api_version():
    """v46: 앱이 서버 버전과 자기 HTML 버전을 비교해 스스로 새 버전으로 갈아탈 수 있게 한다."""
    resp = jsonify(version=app_version())
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


@app.get("/sw.js")
def web_sw():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "sw.js",
                               mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


@app.get("/icon-192.png")
def web_icon192():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "icon-192.png",
                               mimetype="image/png")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/icon-512.png")
def web_icon512():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "icon-512.png",
                               mimetype="image/png")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/apple-touch-icon.png")
def web_apple_icon():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "apple-touch-icon.png",
                               mimetype="image/png")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/favicon.ico")
def web_favicon():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "favicon.ico",
                               mimetype="image/x-icon")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/og-image.png")
def web_og_image():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "og-image.png",
                               mimetype="image/png")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


# v89.2: index.html 이 가리키는 하늘색 OG 이미지·64px 파비콘 라우트 누락(404) 복구
@app.get("/og-image-sky.jpg")
def web_og_image_sky():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "og-image-sky.jpg",
                               mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/og-image.jpg")
def web_og_image_jpg():
    # 옛 캐시 링크도 하늘색 OG 로 보이게 같은 이미지로 응답
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "og-image-sky.jpg",
                               mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/favicon-64.png")
def web_favicon64():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "favicon-64.png",
                               mimetype="image/png")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


# ── 검색 등록: robots.txt · sitemap.xml ─────────────────────────
# 홈과 요리 주소(?dish=키)를 검색로봇이 그대로 읽게 두고, 내부 API만 제외한다.
SITE_URL = "https://babgap.app"
_SITEMAP = {"xml": None, "count": 0}


@app.get("/robots.txt")
def web_robots():
    body = ("User-agent: *\n"
            "Allow: /\n"
            "Disallow: /api/\n"
            "Sitemap: %s/sitemap.xml\n" % SITE_URL)
    resp = app.response_class(body, mimetype="text/plain")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


def sitemap_keys():
    """사이트맵에 넣을 요리 key 전체 — 노출 요리(기본 데이터)만. v89.15: 검색으로 새로 만든 임시 요리(gen_*)는 제외."""
    seen = set()
    out = []
    for r in menu_rows() or []:
        k = str(r.get("k") or "").strip()
        if k and k not in seen and not is_hidden(k):
            seen.add(k)
            out.append(k)
    return out


def sitemap_xml():
    """사이트맵 XML. 첫 요청 때 한 번 만들어 두고 그대로 다시 내보낸다."""
    if _SITEMAP["xml"] is not None:
        return _SITEMAP["xml"]
    import urllib.parse
    from xml.sax.saxutils import escape
    keys = sitemap_keys()
    today = datetime.now(KST).strftime("%Y-%m-%d")
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
             '<url><loc>%s/</loc><lastmod>%s</lastmod><changefreq>daily</changefreq><priority>1.0</priority></url>'
             % (SITE_URL, today)]
    for k in keys:
        parts.append('<url><loc>%s/?dish=%s</loc><changefreq>weekly</changefreq><priority>0.6</priority></url>'
                     % (SITE_URL, escape(urllib.parse.quote(k))))
    parts.append("</urlset>")
    xml = "\n".join(parts) + "\n"
    _SITEMAP["xml"] = xml
    _SITEMAP["count"] = len(keys) + 1
    return xml


@app.get("/sitemap.xml")
def web_sitemap():
    resp = app.response_class(sitemap_xml(), mimetype="application/xml")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


def _index_response():
    resp = send_from_directory(os.path.dirname(os.path.abspath(__file__)), "index.html")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    # v76: 노출 제외된 요리의 직접 주소는 200을 유지하되 검색 색인에서만 빼도록 noindex
    _dk = (request.args.get("dish") or "").strip()
    if _dk and is_hidden(_dk):
        resp.headers["X-Robots-Tag"] = "noindex, follow"
    return resp


@app.get("/")
def web_index():
    return _index_response()


@app.get("/index.html")
def web_index_html():
    return _index_response()


@app.get("/preview-shorts")
def preview_shorts():
    resp = send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"), "preview_shorts.html")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp
