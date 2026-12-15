# -*- coding: utf-8 -*-
"""새로 채운 요리 사진 URL 이 실제로 열리는지(HTTP 200 · image/*) 확인한다."""
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.path.join(HERE, "data", "dish_images.json")
OUT = os.path.join(HERE, "data", "intl_verify.json")
UA = "BabgapRecipeApp/1.0 (https://babgap.onrender.com; rlaxowls1267@gmail.com)"


def check(url):
    if url.startswith("/"):
        p = os.path.join(HERE, url.lstrip("/"))
        ok = os.path.exists(p) and os.path.getsize(p) > 2000
        return ok, ("local jpeg" if ok else "file missing")
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Range": "bytes=0-1023"})
            with urllib.request.urlopen(req, timeout=20) as r:
                ct = str(r.headers.get("Content-Type") or "")
                n = len(r.read(1024))
                return (r.status in (200, 206) and ct.startswith("image/") and n > 500), ct
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(10)
                continue
            return False, f"HTTP {e.code}"
        except Exception as e:                          # noqa: BLE001
            time.sleep(1.5)
            last = str(e)
    return False, last if "last" in dir() else "error"


def main():
    data = json.load(open(IMG, encoding="utf-8"))
    done = {}
    if os.path.exists(OUT):
        done = json.load(open(OUT, encoding="utf-8")).get("rows", {})
    todo = [(k, v) for k, v in data["dishes"].items()
            if str(v.get("how") or "").split(":")[0] in ("commons", "wiki", "mealdb", "ai")
            and ("image" not in (done.get(k) or {}))]
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10 ** 6
    print("확인할 요리", len(todo))
    for i, (k, v) in enumerate(todo[:limit]):
        row = {}
        for f in ("image", "thumb"):
            ok, ct = check(v.get(f) or "")
            row[f] = {"url": v.get(f), "ok": ok, "ct": ct}
            time.sleep(0.7)
        done[k] = row
        bad = [f for f in row if not row[f]["ok"]]
        print(f"[{i + 1}/{min(len(todo), limit)}] {k}: {'OK' if not bad else 'FAIL ' + str(bad)}", flush=True)
        if (i + 1) % 5 == 0:
            json.dump({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": done}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": done}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    bad = [k for k, r in done.items() if not all(x["ok"] for x in r.values())]
    print(f"전체 {len(done)}개 · 실패 {len(bad)} {bad}")


if __name__ == "__main__":
    main()
