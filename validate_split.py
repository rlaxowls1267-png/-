# -*- coding: utf-8 -*-
"""분할 배포 데이터(menu_index.json + menu_0..10.json) 자체 검사.

1만 개 요리를 서버가 실제로 내려 주는 형태 그대로 검사한다.
 1. index 행 수 = 조각 안 요리 수 합, k 중복 0
 2. 모든 index 행의 c(조각 번호)가 맞고, 그 조각에 그 요리가 있음
 3. items 비어 있는 요리 0
 4. items 의 n 과 ing[] 일치
 5. cost = price × (사용량/pack_g) 재계산 일치 (오차 20원)
 6. 모든 items·tools 에 공식 쿠팡 링크(jz0sMaaSBg) 존재
 7. 사진 주소 형식, 1인분 값(index.per) = 재료비/인원
 8. 이름 규칙(v74): 이름·채널이 완전히 같은 중복 0 (동명 요리는 고유 키 k·채널명 부제로 구분 — 허용), 필수 필드 존재

사용: python3 validate_split.py [--json]
"""
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
sys.path.insert(0, HERE)
sys.path.insert(0, DATA)
from qty import Q                    # noqa: E402
import recipe_sources as rs          # noqa: E402

LPTAG = "AF0945470"
OFFICIAL_LINK = "https://link.coupang.com/a/jz0sMaaSBg"   # v89.15: 공용 메인 링크 — 상품 링크로는 쓰지 않는다


def _link_ok(url):
    """v89.15: 상품 링크는 AFFSDP 직링크 또는 빈 값(링크 없음). 공용 메인 링크는 금지."""
    u = str(url or "")
    if "jz0sMaaSBg" in u:
        return False
    return u == "" or (u.startswith("https://link.coupang.com/re/AFFSDP?") and "lptag=AF0945470" in u)
PARTS = int(os.environ.get("MENU_PARTS", "11"))
UNIT_RE = re.compile(r"(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*"
                     r"(kg|g|ml|L|개|대|공기|컵|큰술|작은술|장|쪽|모|마리|미|알|봉|팩|단|줄|꼬집)")
# v89.49: 범위 수량(8~10개·1~2큰술) — 표기는 원문 유지, 원가는 중간값 (validate.py 와 같은 규칙)
RANGE_USE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[~～〜\-–]\s*(\d+(?:\.\d+)?)\s*"
                          r"(kg|g|ml|L|개|대|공기|컵|큰술|작은술|장|쪽|모|마리|미|알|봉|팩|단|줄|꼬집)")

# 꿀팁(tip)·조리순서(steps) 금지 문구 — validate.py 와 같은 기준(영구 규칙)
BANNED_TEXT = (
    "설명란에", "확인 권장", "영상 확인", "확인 필요", "별도 유의", "표기 없음", "미확인",
    "----", "____", "====", "http://", "https://", "여기를 참고",
    "영상 참조", "영상참고", "동영상", "유튜브", "유툽", "구독", "포스팅", "블로그", "만개의",
)
BANNED_RE = (re.compile(r"@\d{4,}"),)


def parse_use(use):
    s = str(use or "")
    s0 = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", s)
    mr = RANGE_USE_RE.search(s0)
    if mr:
        a, b = float(mr.group(1)), float(mr.group(2))
        return (a + b) / 2.0, mr.group(3)
    m = UNIT_RE.search(s)
    if not m:
        return None
    v = m.group(1)
    if "/" in v:
        a, b = v.split("/")
        try:
            v = float(a) / float(b)
        except Exception:
            return None
    else:
        v = float(v)
    u = m.group(2)
    # v89.23: 컵·술 계량 옆 괄호 실측 무게(예: '4컵(360g)')를 단위보다 먼저 쓴다 (validate.py 와 같음)
    if u in ("컵", "큰술", "작은술"):
        ex = rs.explicit_grams(use)
        if ex is not None:
            return ex, "g"
    return v, u


def main():
    import price_rules as _PR
    try:
        import app as _app            # 2026-12-24: index.per 검사는 상세 화면과 같은 apply_live 기준
    except Exception:
        _app = None
    try:
        _cat = json.load(open(os.path.join(DATA, "ing_cat.json"), encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        _cat = {}
    _seen_rule = set()
    want_json = "--json" in sys.argv
    index = json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))
    errs = {k: [] for k in ["count", "key", "chunk", "empty_items", "ing_mismatch",
                            "cost", "link", "photo", "per", "field", "dup_name", "price_rule", "banned"]}
    by_k = {}
    total = 0
    for c in range(PARTS):
        rows = json.load(open(os.path.join(DATA, "menu_%d.json" % c), encoding="utf-8"))
        total += len(rows)
        for d in rows:
            k = d.get("k")
            if k in by_k:
                errs["key"].append("k 중복 %s" % k)
            by_k[k] = c
    if total != len(index):
        errs["count"].append("index %d vs 조각 합 %d" % (len(index), total))

    names = {}
    same_name = collections.Counter()
    for r in index:
        k = r.get("k")
        for f in ("k", "name", "cuisine", "main", "ing", "per", "c"):
            if f not in r:
                errs["field"].append("%s: %s 없음" % (k, f))
        if not r.get("image") or not r.get("image_t"):
            errs["photo"].append("%s: 사진 없음" % r.get("name"))
        if by_k.get(k) != r.get("c"):
            errs["chunk"].append("%s: c=%s 실제=%s" % (k, r.get("c"), by_k.get(k)))
        nm = r.get("name")
        same_name[nm] += 1
        # v74: 요리명 규칙 — 이름은 표시명, 식별·상세·링크는 고유 키 k(위에서 k 중복 0 검사).
        #   동명 요리(레거시 / 유튜브 영상 등)는 채널명(video.channel) 부제와 k 로 구분하므로 이름 중복은 허용.
        #   같은 이름 + 같은 채널(채널이 있는 경우)만 오류로 본다.
        ch = str((r.get("video") or {}).get("channel") or "").strip()
        if ch:
            key = (nm, ch)
            if key in names:
                errs["dup_name"].append("%s [%s] (k %s/%s)" % (nm, ch, names[key], k))
            names[key] = k
    dup_groups = sum(1 for n, c2 in same_name.items() if c2 > 1)
    for c in range(PARTS):
        rows = json.load(open(os.path.join(DATA, "menu_%d.json" % c), encoding="utf-8"))
        for d in rows:
            name = d.get("name", "")
            _tip = str(d.get("tip") or "")
            _hits = [p for p in BANNED_TEXT if p in _tip]
            for _r in BANNED_RE:
                _hits += [m.group(0) for m in _r.finditer(_tip)]
            if _hits:
                errs["banned"].append("%s 꿀팁: %s" % (name, sorted(set(_hits))))
            for _i, _s in enumerate(d.get("steps") or []):
                _s = str(_s)
                _hits = [p for p in BANNED_TEXT if p in _s]
                for _r in BANNED_RE:
                    _hits += [m.group(0) for m in _r.finditer(_s)]
                if _hits:
                    errs["banned"].append("%s 조리순서 %d번: %s" % (name, _i + 1, sorted(set(_hits))))
            items = d.get("items") or []
            ing = d.get("ing") or []
            if not items:
                errs["empty_items"].append(name)
                continue
            ns = [i.get("n") for i in items]
            if set(ns) != set(ing):
                errs["ing_mismatch"].append("%s: items-only %s / ing-only %s"
                                            % (name, sorted(set(ns) - set(ing))[:3],
                                               sorted(set(ing) - set(ns))[:3]))
            for it in items:
                nm_it = it.get("n")
                if nm_it not in _seen_rule and it.get("price") and it.get("pack_g"):
                    _seen_rule.add(nm_it)
                    for msg in _PR.problems(nm_it, {"prod": it.get("prod"), "price": it.get("price"),
                                                    "pack_g": it.get("pack_g")}, _cat.get(nm_it)):
                        errs["price_rule"].append("%s: %s" % (nm_it, msg))
                pu = parse_use(it.get("use"))
                if pu and it.get("price") and it.get("pack_g") and it.get("cost") is not None:
                    g = rs.grams_of(it.get("n"), pu[0], pu[1], Q)
                    # 1팩보다 많이 쓰면 쓴 만큼 값을 매긴다(예전에는 1팩 가격으로 잘랐다)
                    want = max(10, int(round(it["price"] * g / it["pack_g"] / 10.0) * 10))
                    if abs(want - it["cost"]) > 20:
                        errs["cost"].append("%s/%s: %s vs %s" % (name, it.get("n"),
                                                                  it.get("cost"), want))
                url = str(it.get("url") or "")
                if not _link_ok(url):
                    errs["link"].append("%s/%s: %s" % (name, it.get("n"), url[:70]))
            for t in (d.get("tools") or []):
                lks = t.get("links")
                if isinstance(lks, dict):
                    for kk, lv in lks.items():
                        if lv and not _link_ok(lv):
                            errs["link"].append("%s/%s links.%s: %s" % (name, t.get("n"), kk, str(lv)[:70]))
            tot = sum(int(i.get("cost") or 0) for i in items)
            serv = d.get("servings") or 2
            want_per = int(round(tot / float(serv) / 10.0) * 10) if tot else 0
            # 2026-12-24: index.per 는 목록이 아니라 상세(apply_live 반영, half-up) 1인분 값과 같아야 한다
            if _app is not None:
                try:
                    _li = _app.apply_live(items)
                    _tot_live = sum(int(_app.item_cost(i) or 0) for i in _li)
                    want_per = _app.r10(_tot_live / float(serv)) if _tot_live else 0
                except Exception:
                    pass
            row = next((r for r in index if r.get("k") == d.get("k")), None)
            if row is not None and want_per != (row.get("per") or 0):
                errs["per"].append("%s: index %s vs 요리 %s" % (name, row.get("per"), want_per))

    total_err = sum(len(v) for v in errs.values())
    print("[분할] index %d행 · 조각 합 %d · k 중복 %d · 동명 요리 %d그룹(k·채널명 부제로 구분)" % (len(index), total, len(errs["key"]), dup_groups))
    for k, v in errs.items():
        if v:
            print("[%s] %d건" % (k, len(v)))
            for line in v[:8]:
                print("   -", line)
            if len(v) > 8:
                print("   ... 외 %d건" % (len(v) - 8))
    print("\n총 문제", total_err, "건")
    if want_json:
        json.dump({"total": total_err, "errors": {k: v[:200] for k, v in errs.items()}},
                  open(os.path.join(DATA, "validate_split_report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    return 1 if total_err else 0


if __name__ == "__main__":
    sys.exit(main())
