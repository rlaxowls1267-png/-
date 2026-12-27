# -*- coding: utf-8 -*-
"""밥값 카드 마크업 변경 대응 — 오늘(2026-12-18) 수집용 임시 실행기.

사이트가 카드 두 가지로 내려준다.
  A) <h3><a>상품명</a></h3> ... <div class="unit">1개당 1,558원</div>      (규격 없음)
  B) <h3 class="pack-title">상품명</h3> ... <div class="unit"><b class="spec">1kg×3</b>  (규격 있음)
price_source.parse_cards 는 '<h3>' 만 찾아서 B 카드를 통째로 버렸고, 규격(spec)이 있는 카드가
B 뿐이라 오늘은 거의 모든 재료가 '쿠팡 카드 없음/용량 파싱 실패'로 떨어졌다.

이 파일은 저장소 코드를 건드리지 않고, 수집용으로만 <h3 class="pack-title"> 를 <h3> 로 바꿔
파서에 넘긴다(규격 파싱은 기존 <b class="spec"> 그대로). 커밋하지 않는다.

    python3 work/collect_patched.py --names "$(cat work/chunk_1.txt)" --workers 8 --delay 0.35
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "data"))

import price_source as ps                                # noqa: E402

_orig_parse = ps.parse_cards


def parse_cards(page):
    return _orig_parse(re.sub(r'<h3 class="pack-title">', "<h3>", page))


ps.parse_cards = parse_cards

import collect_prices as cp                              # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--delay", type=float, default=0.35)
    ap.add_argument("--fail-out", default="")
    a = ap.parse_args()
    names = [x.strip() for x in a.names.split(",") if x.strip()]
    cp.load_deny()
    cp.load_cat()
    try:
        cp.REF_BOOK.update(json.load(open(cp.BOOK, encoding="utf-8")))
    except Exception:                                    # noqa: BLE001
        pass
    ok, fail = cp.collect(names, workers=a.workers, delay=a.delay)
    print(f"수집 성공 {ok} · 실패 {len(fail)} / 대상 {len(names)}", flush=True)
    if a.fail_out:
        json.dump([{"n": n, "why": w} for n, w in fail],
                  open(os.path.join(HERE, a.fail_out), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
