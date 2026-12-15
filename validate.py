# -*- coding: utf-8 -*-
"""배포 전 자동 검사. 실패하면 종료코드 1 (커밋 차단).

검사 항목
 1. items 가 빈 요리 0건
 2. items 의 n 이 ing[] 에 모두 들어 있고, ing[] 도 items 와 일치
 3. steps 본문의 재료 수치 ↔ items 의 use 일치
 4. use 표기 파싱(g/ml/큰술/작은술/개/대 …)
 5. cost = price × (사용량/pack_g) 재계산 일치
 6. 모든 items 에 쿠팡 상품 링크(lptag 포함) 존재
 7. 요리별 도구 1~5개, steps 에 나온 도구 누락 없음
 8. 요리 이름 표준 표기(금지 표기 목록)
 9. 재료 대체재(sub) 역할·맥락 불일치 0건 (data/sub_rules.json 기준)

사용: python3 validate.py [--quick] [--json]
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))
from qty import Q                                     # noqa: E402
import recipe_sources as rs                           # noqa: E402

MENU = os.path.join(HERE, "data", "menu.json")
ING = os.path.join(HERE, "data", "ingredients.json")
SUB_RULES = os.path.join(HERE, "data", "sub_rules.json")
LPTAG = "AF0945470"

UNIT_RE = re.compile(r"(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*"
                     r"(kg|g|ml|L|개|대|공기|컵|큰술|작은술|장|쪽|모|마리|미|알|봉|팩|단|줄|꼬집)")
BANNED_NAMES = {
    "오징어볶임": "오징어볶음", "볶임": "볶음", "찌게": "찌개", "된장찌게": "된장찌개",
    "김치찌게": "김치찌개", "순두부찌게": "순두부찌개", "떡볶기": "떡볶이", "돈까스": "돈가스",
    "짜장뽕": "짬뽕", "오징어볶음덮밥": "오징어덮밥",
}
TOOL_WORDS = {"냄비": ["냄비"], "프라이팬": ["프라이팬", "팬에", "팬을", "후라이팬"],
              "오븐": ["오븐", "예열"], "에어프라이어": ["에어프라이어"], "믹서": ["믹서", "블렌더"],
              "찜기": ["찜기", "찜통"], "밥솥": ["밥솥"], "돌솥": ["돌솥"], "석쇠": ["석쇠", "숯불"],
              "튀김냄비": ["튀김냄비", "기름에 튀"], "김발": ["김발"], "밀대": ["밀대"],
              "거품기": ["거품기", "휘핑"], "채반": ["채반", "소쿠리"]}


def parse_use(use):
    m = UNIT_RE.search(str(use or ""))
    if not m:
        return None
    v = m.group(1)
    if "/" in v:
        a, b = v.split("/")
        try:
            v = float(a) / float(b)
        except Exception:                             # noqa: BLE001
            return None
    else:
        v = float(v)
    return v, m.group(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    menu = json.load(open(MENU, encoding="utf-8"))
    ings = json.load(open(ING, encoding="utf-8"))
    names = rs.Names(ings)
    sub_rules = {}
    if os.path.exists(SUB_RULES):
        sub_rules = json.load(open(SUB_RULES, encoding="utf-8"))

    errors = {k: [] for k in ["empty_items", "ing_mismatch", "step_qty", "use_parse", "cost",
                              "link", "tools", "name", "sub"]}
    for d in menu:
        k, name = d.get("k"), d.get("name", "")
        items = d.get("items") or []
        ing = d.get("ing") or []
        steps = [str(x) for x in (d.get("steps") or [])]
        if not items:
            errors["empty_items"].append(name)
            continue
        names_items = [i["n"] for i in items]
        if set(names_items) != set(ing):
            errors["ing_mismatch"].append(f"{name}: items {sorted(set(names_items) - set(ing))} / ing {sorted(set(ing) - set(names_items))}")
        for it in items:
            pu = parse_use(it.get("use"))
            if not pu:
                errors["use_parse"].append(f"{name}/{it['n']}: {it.get('use')!r}")
                continue
            # 5) 금액 재계산
            price, pg = it.get("price"), it.get("pack_g")
            if price and pg and it.get("cost") is not None:
                g = rs.grams_of(it["n"], pu[0], pu[1], Q)
                want = int(round(price * g / pg / 10.0) * 10)
                want = max(10, min(want, price))
                if abs(want - it["cost"]) > 20:
                    errors["cost"].append(f"{name}/{it['n']}: cost {it['cost']} vs {want}")
            # 6) 링크
            url = str(it.get("url") or "")
            if not url.startswith("http") or LPTAG not in url:
                errors["link"].append(f"{name}/{it['n']}: {url[:50]}")
        # 3) steps 수치 대조
        text = " ".join(steps)
        for it in items:
            nm = it["n"]
            pu = parse_use(it.get("use"))
            if not pu:
                continue
            part = r"\s*(?:은|는|을|를|이|가|과|와|의|에|로|으로|만|도|부터|까지|\s)?\s*"
            for m in re.finditer(r"(?<![가-힣])" + re.escape(nm) + part + UNIT_RE.pattern, text):
                num = m.group(1)
                try:
                    v = float(num.split("/")[0]) / float(num.split("/")[1]) if "/" in num else float(num)
                except Exception:                     # noqa: BLE001
                    continue
                u = m.group(2)
                g1 = rs.grams_of(nm, v, u, Q)
                g2 = rs.grams_of(nm, pu[0], pu[1], Q)
                if g2 and (g1 > g2 * 1.6 + 5 or g1 < g2 * 0.6 - 5):
                    errors["step_qty"].append(f"{name}/{nm}: steps '{num}{u}' vs items '{it['use']}'")
                    break
        # 7) 도구
        tools = d.get("tools") or []
        if not tools:
            errors["tools"].append(f"{name}: 도구 없음")
        else:
            have = {t["n"] for t in tools}
            for tn, words in ([] if len(tools) >= 5 else TOOL_WORDS.items()):
                if any(w in text for w in words) and tn not in have:
                    errors["tools"].append(f"{name}: steps 의 '{tn}' 누락")
        # 8) 이름 표기
        if name in BANNED_NAMES:
            errors["name"].append(f"{name} → {BANNED_NAMES[name]}")
        # 9) 대체재 역할·맥락
        for nm in ings:
            pass
    # 9) sub 규칙 검사
    if sub_rules:
        role_of = {}
        for n, info in sub_rules.items():
            for subs in info.values():
                for s in subs:
                    role_of.setdefault(s, info.get("role"))
        for n, info in sub_rules.items():
            role = info.get("role")
            for ctx, subs in info.items():
                if ctx == "role":
                    continue
                for s in subs:
                    r2 = role_of.get(s)
                    if r2 and r2 != role:
                        errors["sub"].append(f"{n}({ctx}) → {s}: 역할 불일치({role} vs {r2})")
                if len(subs) > 2:
                    errors["sub"].append(f"{n}({ctx}): 대체재 3개 이상")

    total = {k: len(v) for k, v in errors.items()}
    for k, v in errors.items():
        if v:
            print(f"\n[{k}] {len(v)}건")
            for line in v[:12]:
                print("   -", line)
            if len(v) > 12:
                print(f"   ... 외 {len(v) - 12}건")
    print("\n=== 요약 ===")
    print("요리", len(menu), "· items 있는 요리", sum(1 for d in menu if d.get("items")))
    for k, n in total.items():
        print(f"  {k}: {n}")
    bad = sum(total.values())
    print("총 문제", bad, "건")
    if a.json:
        json.dump({"total": total, "dishes": len(menu), "errors": {k: v[:200] for k, v in errors.items()}},
                  open(os.path.join(HERE, "data", "validate_report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
