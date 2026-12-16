# -*- coding: utf-8 -*-
"""배달 음식값(deliv) 정밀 보정 — 요리 이름·분류별 실제 식당 판매 평균가로 다시 쓴다.

사용:
    python3 fix_deliv.py            # 미리보기(어떤 규칙이 몇 개를 잡는지 + 예시)
    python3 fix_deliv.py --apply    # data/menu_0..10.json, menu.json, menu_10k_staging.json 반영
"""
import collections
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import deliv_rules as R                      # noqa: E402
from deliv_rules import NAME_RULES, NAME_RE, deliv_of, match_rule   # noqa: E402

DATA = os.path.join(HERE, "data")
PARTS = int(os.environ.get("MENU_PARTS", "11"))


def rule_of(d):
    lo, hi, i = match_rule(d.get("name"))
    if lo:
        return "이름:" + NAME_RULES[i][0][:22], lo, hi
    it = d.get("idtype") or ""
    if it in R.IDTYPE:
        return "분류:" + it, *R.IDTYPE[it]
    cu = d.get("cuisine") or ""
    if cu in R.CUISINE:
        return "요리:" + cu, *R.CUISINE[cu]
    return "기본", *R.DEFAULT


def main():
    apply = "--apply" in sys.argv
    files = [os.path.join(DATA, "menu_%d.json" % c) for c in range(PARTS)]
    if os.path.exists(os.path.join(DATA, "menu.json")):
        files.append(os.path.join(DATA, "menu.json"))
    if os.path.exists(os.path.join(DATA, "menu_10k_staging.json")):
        files.append(os.path.join(DATA, "menu_10k_staging.json"))

    per_rule = collections.Counter()
    changed = 0
    total = 0
    samples = []
    out = {}
    for path in files:
        if not os.path.exists(path):
            continue
        rows = json.load(open(path, encoding="utf-8"))
        if isinstance(rows, dict):                       # menu.json 은 {k: dish}
            values = list(rows.values())
        else:
            values = rows
        for d in values:
            if not isinstance(d, dict) or not d.get("name"):
                continue
            total += 1
            label, lo, hi = rule_of(d)
            per_rule[label if not label.startswith("이름:") else "이름:" + label[3:]] += 1
            new = [lo, hi]
            old = d.get("deliv")
            if old != new:
                changed += 1
                if len(samples) < 3000:
                    samples.append((d.get("name"), old, new, label))
            d["deliv"] = new
        out[path] = rows

    print("요리 %d개 · 바뀐 값 %d개" % (total, changed))
    print("\n[규칙별 개수]")
    for k, v in per_rule.most_common():
        print("  %-6d %s" % (v, k))

    random.seed(7)
    print("\n[바뀐 값 예시 40]")
    for nm, old, new, label in random.sample(samples, min(40, len(samples))):
        print("  %-22s %-16s → %-16s  (%s)" % (nm[:22], str(old), str(new), label))

    if apply:
        for path, rows in out.items():
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False, separators=(",", ":"))
            print("저장:", os.path.relpath(path, HERE))
    else:
        print("\n(미리보기입니다. 반영하려면 --apply)")


if __name__ == "__main__":
    main()
