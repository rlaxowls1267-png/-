# -*- coding: utf-8 -*-
"""하루 1회 전체 재료 가격 갱신 → menu.json·분할 데이터 금액 재계산 → 검사 → 커밋.

    python3 refresh_prices.py              # 수집+반영+검사만
    python3 refresh_prices.py --commit     # 검사 통과 시 git commit/push 까지
    python3 refresh_prices.py --workers 4  # 수집 동시성

- 재료는 menu.json items 의 모든 재료(중복 제거). 일부만 갱신하는 캐시는 쓰지 않는다.
- 실패한 재료는 기존 단가를 유지하고 목록을 남긴다(가격이 없으면 화면은 '쿠팡에서 보기' 링크만).
- 후보는 쿠팡 CDN 사진이 있는 상품만 쓴다(다른 쇼핑몰 사진·사진 없는 후보는 버린다).
- 라이브가 쓰는 분할 데이터(menu_index.json + menu_0..10.json)까지 같은 단가로 다시 계산한다.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import collect_prices as cp                            # noqa: E402


def run(cmd, **kw):
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=HERE, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--delay", type=float, default=0.35)
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--skip-collect", action="store_true")
    a = ap.parse_args()

    names = cp.names_from_menu()
    print(f"재료 {len(names)}개 가격 갱신 시작")
    fail = []
    if not a.skip_collect:
        ok, fail = cp.collect(names, workers=a.workers, delay=a.delay)
        print(f"수집 성공 {ok} · 실패 {len(fail)}")
        if fail:
            with open(os.path.join(HERE, "data", "price_fail.json"), "w", encoding="utf-8") as f:
                json.dump([{"n": n, "why": w} for n, w in fail], f, ensure_ascii=False, indent=1)

    print("쿠팡파트너스 오픈API (키 있을 때만)")
    try:
        import coupang_api
        ok2, fail2 = coupang_api.refresh(names)
        if coupang_api.enabled():
            print(f"오픈API 갱신 {ok2}건 · 실패 {len(fail2)}건")
    except Exception as e:                        # noqa: BLE001
        print("오픈API 건너뜀:", e)

    print("확인한 실제 판매가(verified_prices.json) 반영")
    cp.apply_verified()

    print("live_prices.json 정리 (쿠팡 사진·대표 후보)")
    cleared, trimmed = cp.sanitize_live()
    print(f"다른 쇼핑몰 사진 비움 {cleared}개 · 후보 정리 {trimmed}개")

    changed, total = cp.merge_book()
    print(f"prices.json 갱신 {changed}건 · 총 {total}개 재료")

    print("menu.json 금액 재계산 (가격만 — 조리 순서·재료 본문은 그대로)")
    r = run([sys.executable, "build_items.py", "--prices-only"])
    if r.returncode != 0:
        print("build_items --prices-only 실패 — 중단")
        return 2

    print("분할 데이터(10,560개) 단가·사진·1인분 값 재계산")
    r = run([sys.executable, "apply_parts_prices.py"])
    if r.returncode != 0:
        print("apply_parts_prices 실패 — 중단")
        return 2

    print("검사")
    r = run([sys.executable, "validate.py"])
    if r.returncode != 0:
        print("검사 실패 — 커밋하지 않습니다")
        return 1
    r = run([sys.executable, "validate_split.py"])
    if r.returncode != 0:
        print("분할 검사 실패 — 커밋하지 않습니다")
        return 1

    if a.commit:
        # data/ 안에서 이미 추적 중인 파일만 올린다 — 설계 중인 파일(price_rotator.py·tests/·work/·
        # coupang_api.py 등)은 커밋하지 않는다(2026-12-17 사고).
        run(["git", "add", "-u", "data/"])
        msg = "가격 갱신: 식비세이버 수집 · 재료 %d개 · 실패 %d개" % (len(names) - len(fail), len(fail))
        run(["git", "commit", "-m", msg])
        run(["git", "push", "origin", "HEAD:main"])
    print("완료")
    return 0


if __name__ == "__main__":
    sys.exit(main())
