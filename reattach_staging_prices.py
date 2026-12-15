# -*- coding: utf-8 -*-
"""menu_10k_staging.json 의 재료 단가·가격·구매링크를 최신 prices.json 기준으로 다시 붙인다.

다른 작업(🛒 밥값 소분 상품 전수 재매칭)이 prices.json 을 갱신한 뒤 한 번 실행하면
요리 내용(재료·조리순서)은 그대로 두고 cost/price/pack/url 만 새 단가로 바뀐다.

사용: python3 reattach_staging_prices.py [--dry]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "data"))
import recipe_sources as rs  # noqa: E402
from qty import Q  # noqa: E402
import build_items as bi  # noqa: E402

DATA = os.path.join(HERE, "data")
STAGING = os.path.join(DATA, "menu_10k_staging.json")


def main():
    dry = "--dry" in sys.argv
    menu = json.load(open(STAGING, encoding="utf-8"))
    book = json.load(open(os.path.join(DATA, "prices.json"), encoding="utf-8"))
    changed = 0
    for d in menu:
        for it in d.get("items") or []:
            n = it.get("n")
            grams = it.get("gu")
            pr = bi.price_of(n, grams, book)
            new = {"cost": pr["cost"], "price": pr["price"], "pack": pr["pack"],
                   "pack_g": pr["pack_g"], "prod": pr["prod"], "url": pr["url"]}
            for k, v in new.items():          # cost 만 바뀌고 price·pack 이 옛것으로 남지 않게 전부 맞춘다
                if it.get(k) != v:
                    changed += 1
                    it[k] = v
            if pr["price"] and it.get("cost") is not None:
                it["src"] = "참고"
    print("가격 항목 변경", changed)
    if dry:
        return
    tmp = STAGING + ".tmp"
    json.dump(menu, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, STAGING)
    print("저장", STAGING)


if __name__ == "__main__":
    main()
