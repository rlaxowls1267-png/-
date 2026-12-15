# -*- coding: utf-8 -*-
"""970개 요리의 실제 레시피 출처를 모아 data/recipe_src.json 에 쌓는다 (이어받기 가능).

사용법:
    python3 collect_recipes.py --sources 1            # 아직 근거 없는 요리부터 1출처씩
    python3 collect_recipes.py --sources 2            # 2번째 출처 보충
    python3 collect_recipes.py --limit 60 --workers 3
    python3 collect_recipes.py --menu data/menu_extra/asia.json   # 다른 목록 파일
    python3 collect_recipes.py --status
"""
import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import recipe_sources as rs                       # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
OUT = os.path.join(HERE, "data", "recipe_src.json")
WANT = 2


def load(path=OUT):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                              # noqa: BLE001
        return {"at": None, "dishes": {}}


def save(data, path=OUT):
    data["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def norm(s):
    return re.sub(r"[\s·,\-\(\)\[\]/]", "", str(s or "")).lower()


def title_score(dish_name, mains, title):
    t, n = norm(title), norm(dish_name)
    if not n:
        return -1
    if t.startswith(n):
        score = 4
    elif n in t:
        score = 2
    else:
        return -1
    for m in mains:
        if norm(m) and norm(m) in t:
            score += 1
    for other in ("국수", "볶음밥", "만두", "전골", "덮밥", "김밥", "샐러드", "파스타", "찌개"):
        if other in t and other not in n:
            score -= 1
    return score


def queries_for(dish):
    qs = [dish.get("name")]
    for a in (dish.get("alias") or [])[:2]:
        qs.append(a)
    return [q for q in qs if q]


def collect_dish(dish, delay=1.2, want=WANT):
    name = dish.get("name", "")
    mains = [str(x) for x in (dish.get("main") or [])]
    ranked = []
    for q in queries_for(dish):
        try:
            hits = rs.search_10000(q)
        except Exception:                          # noqa: BLE001
            hits = []
        time.sleep(delay)
        for h in hits:
            sc = title_score(name, mains, h["title"])
            if sc < 0:
                for a in (dish.get("alias") or []):
                    sc = max(sc, title_score(a, mains, h["title"]))
            if sc >= 0:
                ranked.append((sc, h))
        if len(ranked) >= 4:
            break
    ranked.sort(key=lambda x: -x[0])
    loose = False
    if not ranked:
        # 제목에 요리명이 없어도 10000recipe 자체 검색 순위를 믿고 상위 2개를 쓴다
        try:
            hits = rs.search_10000(dish.get("q") or name)
        except Exception:                          # noqa: BLE001
            hits = []
        time.sleep(delay)
        ranked = [(0, h) for h in hits]
        loose = True
    sources, seen = [], set()
    for _, h in ranked[:want + 3]:
        if len(sources) >= want:
            break
        if h["seq"] in seen:
            continue
        seen.add(h["seq"])
        try:
            d = rs.detail_10000(h["seq"])
        except Exception:                          # noqa: BLE001
            d = None
        time.sleep(delay)
        if not d or len(d["ing"]) < (3 if loose else 2):
            continue
        if loose:
            d["loose"] = True
        d["match"] = max([title_score(name, mains, d["title"])] +
                         [title_score(a, mains, d["title"]) for a in (dish.get("alias") or [])] or [0])
        sources.append(d)
    return sources


def status(data, menu):
    have = data.get("dishes", {})
    c = {"0": 0, "1": 0, "2+": 0}
    for d in menu:
        n = len(have.get(d["k"], {}).get("sources", []))
        c["0" if n == 0 else ("1" if n == 1 else "2+")] += 1
    print("진행률 · 출처 0개", c["0"], "· 1개", c["1"], "· 2개 이상", c["2+"], "/", len(menu))
    return c


def load_menu(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return d if isinstance(d, list) else d.get("dishes", [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10 ** 6)
    ap.add_argument("--delay", type=float, default=1.2)
    ap.add_argument("--sources", type=int, default=WANT)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--menu", default=MENU)
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()

    menu = load_menu(a.menu)
    data = load()
    if a.status:
        status(data, menu)
        return

    dishes = data.setdefault("dishes", {})
    todo = [d for d in menu
            if len(dishes.get(d["k"], {}).get("sources", [])) < max(1, a.sources)]
    print(f"대상 {len(todo)}개 · 이미 {len(dishes)}개 · workers {a.workers}", flush=True)
    todo = todo[:a.limit]

    def work(d):
        need = max(1, a.sources - len(dishes.get(d["k"], {}).get("sources", [])))
        try:
            return d, collect_dish(d, delay=a.delay, want=need), None
        except Exception as e:                     # noqa: BLE001
            return d, [], repr(e)

    done = 0
    if a.workers <= 1:
        for d in todo:
            d, srcs, err = work(d)
            rec = dishes.setdefault(d["k"], {"name": d.get("name"), "sources": []})
            rec["sources"] = (rec.get("sources") or []) + srcs
            rec["tried_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            done += 1
            print(f"[{done}] {d['name']}: {len(rec['sources'])} "
                  f"{[s['title'][:22] for s in rec['sources']]}"
                  + (f" ERR {err}" if err else ""), flush=True)
            if done % 10 == 0:
                save(data)
    else:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            futs = {ex.submit(work, d): d for d in todo}
            for fu in as_completed(futs):
                d, srcs, err = fu.result()
                rec = dishes.setdefault(d["k"], {"name": d.get("name"), "sources": []})
                rec["sources"] = (rec.get("sources") or []) + srcs
                rec["tried_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                done += 1
                print(f"[{done}/{len(todo)}] {d['name']}: {len(rec['sources'])}"
                      + (f" ERR {err}" if err else ""), flush=True)
                if done % 20 == 0:
                    save(data)
    save(data)
    status(data, menu)


if __name__ == "__main__":
    main()
