# -*- coding: utf-8 -*-
"""menu_10k_staging.json(10,561개) → menu_index.json + menu_0.json ~ menu_10.json 분할.

설계: docs/만개확장_초기화방지_설계.md 2절
- 기동 시에는 menu_index.json(이름·분류·주재료·재료명·사진·1인분값)만 읽는다.
- 상세(/api/dish)는 그 요리가 든 조각 1개만 읽고 LRU로 몇 조각만 들고 있는다.

사용: python3 build_menu_split.py [--dry]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
STAGING = os.path.join(DATA, "menu_10k_staging.json")
IMAGES = os.path.join(DATA, "dish_images_10k_staging.json")
PARTS = 11


def per_serving(d):
    """2인분 재료비 합계 → 1인분 값(10원 단위)."""
    total = sum(int(i.get("cost") or 0) for i in (d.get("items") or []))
    serv = d.get("servings") or 2
    if not total or not serv:
        return 0
    return int(round(total / float(serv) / 10.0) * 10)


def index_row(d, chunk):
    row = {
        "k": d.get("k"),
        "name": d.get("name"),
        "cuisine": d.get("cuisine") or "",
        "main": d.get("main") or [],
        "ing": d.get("ing") or [],
        "idtype": d.get("idtype") or "",
        "image": d.get("image") or "",
        "image_t": d.get("image_t") or "",
        "per": per_serving(d),
        "steps": len(d.get("steps") or []),
        "tools": len(d.get("tools") or []),
        "ref": ((d.get("ref") or [{}])[0].get("s") if d.get("ref") else "") or "",
        "servings": d.get("servings") or 2,
        "c": chunk,
    }
    if d.get("alias"):
        row["alias"] = d["alias"]
    return row


def main():
    dry = "--dry" in sys.argv
    menu = json.load(open(STAGING, encoding="utf-8"))
    try:
        imgs = (json.load(open(IMAGES, encoding="utf-8")) or {}).get("dishes") or {}
    except Exception:
        imgs = {}

    # 사진이 비어 있으면 스테이징 사진 파일에서 채운다
    filled = 0
    for d in menu:
        if not d.get("image"):
            v = imgs.get(d.get("k")) or {}
            if v.get("image"):
                d["image"] = v["image"]
                d["image_t"] = v.get("thumb") or v["image"]
                filled += 1

    menu.sort(key=lambda d: str(d.get("k")))
    chunks = [[] for _ in range(PARTS)]
    rows = []
    for i, d in enumerate(menu):
        c = i % PARTS
        chunks[c].append(d)
        rows.append(index_row(d, c))

    sizes = []
    if not dry:
        for c, part in enumerate(chunks):
            path = os.path.join(DATA, "menu_%d.json" % c)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(part, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, path)
            sizes.append(os.path.getsize(path))
        path = os.path.join(DATA, "menu_index.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
        idx_size = os.path.getsize(path)

    print("요리", len(menu), "· 조각", [len(c) for c in chunks], "· 사진 보충", filled)
    if not dry:
        print("index", round(idx_size / 1048576.0, 2), "MB ·",
              "조각", [round(s / 1048576.0, 2) for s in sizes], "MB")
        print("합계", round((idx_size + sum(sizes)) / 1048576.0, 2), "MB")
        # 1인분 값이 0인 요리 (단가 없음)
        print("1인분 값 0원", sum(1 for r in rows if not r["per"]))


if __name__ == "__main__":
    main()
