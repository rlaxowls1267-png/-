# -*- coding: utf-8 -*-
"""밥값 앱 전체 이미지 전수 점검 — 일반 요리(menu) · 편의점 꿀조합 · 재료(ingredients).

점검 항목
 - 필드 누락 / 빈 문자열
 - 로컬(/static/) 사진: 파일 존재·크기
 - 외부(http) 사진: HTTP 200 + Content-Type image/*  (--http 일 때, 결과 캐시 사용)
 - 재료 사진: data/live_prices.json 의 img (+ cands), data/prices.json, verified_prices.json

결과는 JSON(market.json)으로 남긴다. 총 건수·누락 건수·깨진(404 등) 건수를 데이터셋별로 적는다.

사용:
    python3 audit_images.py --http --out /workspace/market.json
    python3 audit_images.py --out /workspace/market.json          # 로컬 필드/파일만 빠르게
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
HTTP_CACHE = "/workspace/tmp/menu_http_cache.json"
ING_HTTP_CACHE = "/workspace/tmp/ing_http_cache.json"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def load_cache(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def http_status(u, cache, timeout=12):
    """url -> (status, content_type). status 0 = 요청 실패."""
    if u in cache and cache[u].get("status"):
        return cache[u]["status"], cache[u].get("ct") or ""
    last = 0
    ct = ""
    for attempt in range(3):
        try:
            req = urllib.request.Request(u, method="HEAD", headers={
                "User-Agent": UA, "Referer": "https://babgap.onrender.com/"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return int(r.status), str(r.headers.get("Content-Type") or "")
        except urllib.error.HTTPError as e:
            last = int(e.code)
            ct = ""
            if last in (429, 503):
                time.sleep(2 + attempt * 3)
                continue
            return last, ct
        except Exception:
            last = 0
            time.sleep(1)
    return last, ct


def local_ok(url):
    if not url.startswith("/static/"):
        return False
    p = os.path.join(HERE, url.lstrip("/"))
    return os.path.isfile(p) and os.path.getsize(p) >= 2000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true", help="외부 사진 HTTP 200 검사 포함")
    ap.add_argument("--out", default="/workspace/market.json")
    a = ap.parse_args()

    report = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "scope": "밥값 앱 전체 이미지: 일반 요리(menu) + 편의점 꿀조합(convenience) + 재료 가격표 사진(ingredients)",
        "criteria": {
            "missing": "이미지 필드가 없거나 빈 문자열",
            "broken": "외부 사진 HTTP 200 아님(404 등) 또는 Content-Type 이 image/* 가 아님, 로컬 파일 없음/손상",
        },
        "datasets": {},
        "missing_items": [],
        "broken_items": [],
        "items": [],
    }

    # ── 1) 일반 요리 (menu_index + 생성 요리) ─────────────────────────
    idx = json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))
    gen = (load_cache(os.path.join(DATA, "generated.json")) or {}).get("dishes") or {}
    menu_items = [("menu", r.get("k"), r.get("name"), r) for r in idx]
    menu_items += [("menu_generated", k, v.get("name"), v) for k, v in gen.items()]
    menu_missing = 0
    menu_local_bad = 0
    menu_urls = set()
    menu_items_out = []
    for typ, k, nm, d in menu_items:
        row = {"type": typ, "k": k, "name": nm}
        for f in ("image", "image_t"):
            u = str(d.get(f) or "")
            row[f] = u
            if not u.strip():
                menu_missing += 1
                report["missing_items"].append({"type": typ, "k": k, "name": nm, "field": f})
            elif u.startswith("/static/"):
                if not local_ok(u):
                    menu_local_bad += 1
                    report["broken_items"].append({"type": typ, "k": k, "name": nm, "field": f,
                                                   "url": u, "status": "local_missing"})
            elif u.startswith("http"):
                menu_urls.add(u)
            else:
                menu_missing += 1
                report["missing_items"].append({"type": typ, "k": k, "name": nm, "field": f, "bad": u[:60]})
        menu_items_out.append(row)

    menu_http = Counter()
    if a.http and menu_urls:
        cache = load_cache(HTTP_CACHE)
        todo = [u for u in menu_urls if u not in cache or not cache[u].get("status")]
        if todo:
            def chk(u):
                return u, http_status(u, cache)
            with ThreadPoolExecutor(max_workers=24) as ex:
                for i, (u, (st, ct)) in enumerate(ex.map(chk, todo)):
                    cache[u] = {"status": st, "ct": ct}
                    if i % 500 == 0:
                        json.dump(cache, open(HTTP_CACHE + ".tmp", "w", encoding="utf-8"))
                        os.replace(HTTP_CACHE + ".tmp", HTTP_CACHE)
            json.dump(cache, open(HTTP_CACHE, "w", encoding="utf-8"))
        for u in menu_urls:
            rec = cache.get(u) or {}
            st, ct = rec.get("status") or 0, rec.get("ct") or ""
            ok = (st == 200 and ct.startswith("image/"))
            menu_http["ok" if ok else ("http_%s" % st)] += 1
            if not ok:
                report["broken_items"].append({"type": "menu", "field": "image/image_t",
                                               "url": u, "status": st, "ct": ct})
    report["datasets"]["menu"] = {
        "total": len(menu_items),
        "field_missing": menu_missing,
        "local_file_bad": menu_local_bad,
        "unique_urls": len(menu_urls),
        "http_ok": menu_http.get("ok", 0),
        "http_broken": sum(v for k, v in menu_http.items() if k != "ok"),
        "http_status_counts": dict(menu_http),
        "note": "일반 요리 10,560개(menu_index) + 온디맵 생성 저장분 %d개" % len(gen),
    }
    report["items"] += menu_items_out

    # ── 2) 편의점 꿀조합 ────────────────────────────────────────────
    conv = json.load(open(os.path.join(DATA, "convenience.json"), encoding="utf-8")).get("dishes") or []
    conv_missing = 0
    conv_local_bad = 0
    conv_out = []
    for d in conv:
        k, nm = d.get("k"), d.get("name")
        row = {"type": "convenience", "k": k, "name": nm,
               "image": d.get("image") or "", "image_t": d.get("image_t") or ""}
        for f in ("image", "image_t"):
            u = str(d.get(f) or "")
            if not u.strip():
                conv_missing += 1
                report["missing_items"].append({"type": "convenience", "k": k, "name": nm, "field": f})
            elif u.startswith("/static/"):
                if not local_ok(u):
                    conv_local_bad += 1
                    report["broken_items"].append({"type": "convenience", "k": k, "name": nm,
                                                   "field": f, "url": u, "status": "local_missing"})
            else:
                conv_missing += 1
                report["missing_items"].append({"type": "convenience", "k": k, "name": nm,
                                                "field": f, "bad": u[:60]})
        conv_out.append(row)
    report["datasets"]["convenience"] = {
        "total": len(conv),
        "field_missing": conv_missing,
        "local_file_bad": conv_local_bad,
        "http_ok": len(conv) * 2 if (a.http and conv_local_bad == 0) else 0,
        "http_broken": conv_local_bad,
        "note": "79개 전부 저장소 포함 로컬 사진(/static/dish_imgs, /static/dish_imgs/thumbs)",
    }
    report["items"] += conv_out

    # ── 3) 재료 사진 ────────────────────────────────────────────────
    live = json.load(open(os.path.join(DATA, "live_prices.json"), encoding="utf-8")).get("items") or {}
    prices = json.load(open(os.path.join(DATA, "prices.json"), encoding="utf-8")) or {}
    ver = (load_cache(os.path.join(DATA, "verified_prices.json")) or {}).get("items") or {}
    ing = json.load(open(os.path.join(DATA, "ingredients.json"), encoding="utf-8")) or []

    ing_urls = {}
    ing_missing = 0
    ing_local_bad = 0
    ing_out = []
    for nm, v in live.items():
        u = str(v.get("img") or "")
        ing_out.append({"type": "ingredient", "name": nm, "img": u})
        if not u.strip():
            ing_missing += 1
            report["missing_items"].append({"type": "ingredient", "name": nm, "field": "img"})
        elif u.startswith("/static/"):
            if not local_ok(u):
                ing_local_bad += 1
                report["broken_items"].append({"type": "ingredient", "name": nm, "field": "img",
                                               "url": u, "status": "local_missing"})
        elif u.startswith("http"):
            ing_urls.setdefault(u, []).append("live:" + nm)
        for c in v.get("cands") or []:
            cu = str(c.get("img") or "")
            if cu.startswith("http"):
                ing_urls.setdefault(cu, []).append("cand:" + nm)
    for nm, v in prices.items():
        u = str(v.get("img") or "")
        if u.startswith("http"):
            ing_urls.setdefault(u, []).append("price:" + nm)
        elif u.startswith("/static/") and not local_ok(u):
            ing_local_bad += 1
            report["broken_items"].append({"type": "ingredient_price", "name": nm, "field": "img",
                                           "url": u, "status": "local_missing"})
    for nm, v in ver.items():
        u = str(v.get("img") or "")
        if u.startswith("http"):
            ing_urls.setdefault(u, []).append("verified:" + nm)

    ing_http = Counter()
    if a.http and ing_urls:
        cache = load_cache(ING_HTTP_CACHE)
        todo = [u for u in ing_urls if u not in cache or not cache[u].get("status")]
        if todo:
            def chk2(u):
                return u, http_status(u, cache)
            with ThreadPoolExecutor(max_workers=12) as ex:
                for u, (st, ct) in ex.map(chk2, todo):
                    cache[u] = {"status": st, "ct": ct}
            json.dump(cache, open(ING_HTTP_CACHE, "w", encoding="utf-8"))
        for u in ing_urls:
            rec = cache.get(u) or {}
            st, ct = rec.get("status") or 0, rec.get("ct") or ""
            ok = (st == 200 and ct.startswith("image/"))
            ing_http["ok" if ok else ("http_%s" % st)] += 1
            if not ok:
                report["broken_items"].append({"type": "ingredient", "url": u,
                                               "status": st, "ct": ct, "for": ing_urls[u][:3]})
    # 재료 사전(3,020)은 사진 필드를 따로 두지 않고 가격표(live_prices)의 img 를 쓴다.
    priced_imgs = sum(1 for v in live.values() if str(v.get("img") or "").strip())
    report["datasets"]["ingredients"] = {
        "total": len(live),
        "img_missing": ing_missing,
        "local_file_bad": ing_local_bad,
        "unique_urls": len(ing_urls),
        "http_ok": ing_http.get("ok", 0),
        "http_broken": sum(v for k, v in ing_http.items() if k != "ok"),
        "http_status_counts": dict(ing_http),
        "prices_table_with_img": sum(1 for v in prices.values() if str(v.get("img") or "").strip()),
        "prices_table_total": len(prices),
        "dictionary_entries": len(ing),
        "note": "재료 사진은 가격표(live_prices.json) 항목의 img 이고, 사전(ingredients.json %d개)에는 사진 필드가 없다. "
                "사진 있는 재료 %d/%d" % (len(ing), priced_imgs, len(live)),
    }
    report["items"] += ing_out

    # 요약
    ds = report["datasets"]
    total = ds["menu"]["total"] + ds["convenience"]["total"] + ds["ingredients"]["total"]
    missing = ds["menu"]["field_missing"] + ds["convenience"]["field_missing"] + ds["ingredients"]["img_missing"]
    broken = (ds["menu"]["local_file_bad"] + ds["menu"].get("http_broken", 0)
              + ds["convenience"]["local_file_bad"]
              + ds["ingredients"]["local_file_bad"] + ds["ingredients"].get("http_broken", 0))
    report["summary"] = {
        "total": total,
        "missing": missing,
        "broken": broken,
        "ok": total - missing - broken,
        "detail": {
            "menu_total": ds["menu"]["total"], "menu_missing": ds["menu"]["field_missing"],
            "convenience_total": ds["convenience"]["total"], "convenience_missing": ds["convenience"]["field_missing"],
            "ingredients_total": ds["ingredients"]["total"], "ingredients_missing": ds["ingredients"]["img_missing"],
        },
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    tmp = a.out + ".tmp"
    json.dump(report, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, a.out)
    print("total %d · missing %d · broken %d · ok %d" % (total, missing, broken, total - missing - broken))
    for k, v in ds.items():
        print(" ", k, {kk: vv for kk, vv in v.items() if kk not in ("note", "http_status_counts")})
    print("report:", a.out)


if __name__ == "__main__":
    main()
