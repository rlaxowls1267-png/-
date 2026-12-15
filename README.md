# 밥값 (babgap)

집에서 해 먹는 사람을 위한 앱. 요리를 고르면 **2인분 기준 재료 계량**과 **재료비(한 끼 원가)**,
사러 갈 때 드는 **첫 장보기 금액**, 필요한 **조리도구**를 보여 주고 배달값과 비교합니다.

## 데이터
- `data/menu.json` — 요리 970개. 각 요리: `k, name, alias, cuisine, main[], ing[], servings, steps[], tip, items[], tools[], ref[]`
  - `items[]`: `{n(재료명), use(계량), gu(사용 그램), cost(이번 요리에 드는 값), price(구매 단위 가격), pack, pack_g, prod, url, src(live|ref)}`
  - `ref[]`: 근거 출처(만개의레시피 레시피명·링크·리뷰 수)
- `data/qty.py` — 재료별 표준 계량(2인분)과 단위당 그램
- `data/prices.json` — 재료 단가표(참고 단가). `data/prices.json.orig` 는 갱신 전 원본
- `data/live_prices.json` — 식비세이버(sikbisaver.kr)에서 받은 **오늘 쿠팡 최저가**(소분 우선)
- `data/recipe_src.json` — 요리별 실제 레시피 원문 재료·조리순서(수집 원본)
- `data/dish_tools.json` — 요리별 필요 도구
- `data/generated.json` — 검색 때 그 자리에서 만든 요리(온디맨드) 캐시

## 가격이 붙는 방식
1. `live_prices.json` 에 오늘 수집값이 있으면 그 값을 씁니다 → 화면에 `오늘` 배지
2. 없으면 `prices.json` 참고 단가 → `참고` 배지
3. 둘 다 없으면 금액 자리를 비우지 않고 **쿠팡 최저가/판매 많은 상품 링크**만 답니다(`lptag=AF0945470`)

금액은 `cost = price × (사용량 / pack_g)` 로 계산하고, 구매 단위와 남는 회차를 함께 보여 줍니다.
(예: 마늘 92g 1,720원 · 남는 양 약 4회분 → 알리오올리오에 6쪽 ≈ 200원)

## 갱신 (하루 1회)
```bash
python3 refresh_prices.py            # 전 재료 가격 수집 → 금액 재계산 → validate
python3 refresh_prices.py --commit   # 검사 통과 시 커밋·푸시까지
```
schedule 등록은 운영 쪽에서 `refresh_prices.py --commit` 을 하루 한 번 실행하면 됩니다.
수집은 재료 전체를 매번 다시 받습니다(부분 캐시 없음). 실패 목록은 `data/price_fail.json`.

## 검사
```bash
python3 validate.py     # items 빈 요리 0, steps↔items 수치 일치, 금액 재계산, 상품 링크, 도구, 표기
python3 test_search.py  # 대표 검색어·이상한 검색어에서 빈 화면이 나오지 않는지
```
검사가 실패하면 종료코드 1 로 끝나고, `refresh_prices.py --commit` 은 커밋하지 않습니다.

## Render 배포 메모
- 빌드: `pip install -r requirements.txt` · 실행: `gunicorn app:app` (`Procfile`, `render.yaml`)
- 환경변수: `DATA_DIR` (기본 현재 폴더). Render 무료 플랜은 디스크가 휘발성이라
  `live_prices.json`·`generated.json` 캐시는 재시작 시 사라집니다. 영구 보관하려면 디스크를 붙이고
  `DATA_DIR` 를 그 경로로 지정하세요.
- 쿠팡파트너스 오픈API 키(`COUPANG_ACCESS_KEY`/`COUPANG_SECRET_KEY`)는 실적 조건(누적 15만 원) 미달로
  아직 발급되지 않아 쓰지 않습니다. 키가 생기면 `coupang_api.py` 가 자동으로 우선 사용하도록 붙여 두었습니다.
  키가 없으면 지금처럼 식비세이버 수집값 → 참고 단가 → 링크 순으로 조용히 내려갑니다.

## 화면
- 상단 **집밥 소식**: 구글 뉴스 RSS 에서 '집밥·자취 요리·식비 절약·요리 도전' 인물 사례만 골라 3~4건.
  후보가 없으면 섹션을 숨깁니다(6시간 캐시).
- 검색: 요리 이름·별칭 우선, 재료로 검색하면 **그 재료가 주재료(main[])인 요리**부터 보여 줍니다.
  없는 요리는 그 자리에서 실제 레시피로 만들어 캐시합니다.
