# 밥값 (babgap)

집에서 해 먹는 사람을 위한 앱. 요리를 고르면 **2인분 기준 재료 계량**과 **재료비(한 끼 원가)**,
사러 갈 때 드는 **첫 장보기 금액**, 필요한 **조리도구**를 보여 주고 배달값과 비교합니다.

## 데이터
- `data/menu_index.json` + `data/menu_0.json` ~ `menu_10.json` — **요리 10,560개**(1만 확장 배포본).
  설계는 `docs/만개확장_초기화방지_설계.md`.
  - 기동할 때는 `menu_index.json`(k·이름·분류·주재료·재료명·사진·1인분 값, 5MB)만 읽습니다.
  - `/api/dish?k=` 요청이 오면 그 요리가 득 조각(`menu_3.json` 등 5MB) **1개만** 읽고 LRU로 최근 3조각만 들고 있습니다.
  - 목록·검색·순위·통계는 index만으로 계산합니다. 상세는 요리를 통째로 읽어 오늘 가격까지 반영합니다.
  - 분할 재생성: `python3 build_menu_split.py` (입력 `data/menu_10k_staging.json`, git에는 안 올림)
- `data/menu.json` — 옛 요리 970개(단일 파일). index·조각이 없을 때의 폴백으로만 씁니다.
  각 요리: `k, name, alias, cuisine, main[], ing[], servings, steps[], tip, items[], tools[], ref[]`
  - `items[]`: `{n(재료명), use(계량), gu(사용 그램), cost(이번 요리에 드는 값), price(구매 단위 가격), pack, pack_g, prod, url, src(live|ref)}`
  - `ref[]`: 근거 출처(만개의레시피 레시피명·링크·리뷰 수)
- `data/qty.py` — 재료별 표준 계량(2인분)과 단위당 그램
- `data/prices.json` — 재료 단가표(참고 단가). `data/prices.json.orig` 는 갱신 전 원본
- `data/live_prices.json` — 식비세이버(sikbisaver.kr)에서 받은 **오늘 쿠팡 최저가**(소분 우선)
- `data/recipe_src.json` — 요리별 실제 레시피 원문 재료·조리순서(수집 원본)
- `data/dish_tools.json` — 요리별 필요 도구
- `data/generated.json` — 검색 때 그 자리에서 만든 요리(온디맨드) 캐시

## 재료 이름 매칭 (2026-12-16 교정)
- `recipe_sources.Names.match` 는 **정확히 같은 이름 → 원문 안에 들어 있는 긴 이름** 순서로만 본다.
  예전의 `raw in k`(반대 방향 포함) 때문에 `닭`→`닭가슴살소시지`, `고추장`→`고추`,
  `간장`→`유자간장드레싱`, `된장`→`레토르트된장국` 으로 둔갑하던 것을 없앴다.
- `strip_name` 은 낱말 안의 단위 글자를 지우지 않는다(`간장`·`고추장`·`대파` 보존).
- `grams_of` 는 계량표에 없는 단위(개·마리·쪽·장…)를 기본 그램으로 환산한다(마늘 2쪽 = 10g).
- 원문 재료줄과 대조해 10,549개 요리의 items·steps 를 다시 만들었고, 그 과정은
  `/workspace/tmp/rec10k/`(`repair_names.py`, `rebuild_entries.py`, `audit_all.py`)에 있다.

## 가격이 붙는 방식
1. `live_prices.json` 에 오늘 수집값이 있으면 그 값을 씁니다 → 화면에 `오늘` 배지
2. 없으면 `prices.json` 참고 단가 → `참고` 배지
3. 둘 다 없으면 금액 자리를 비우지 않고 **쿠팡 최저가/판매 많은 상품 링크**만 답니다(모든 상품 클릭 링크는 공식 추적 링크 `https://link.coupang.com/a/jz0sMaaSBg` 하나로 통일)

금액은 `cost = price × (사용량 / pack_g)` 로 계산하고, 구매 단위와 남는 회차를 함께 보여 줍니다.
(예: 마늘 92g 1,720원 · 남는 양 약 4회분 → 알리오올리오에 6쪽 ≈ 200원)

## 갱신 (하루 1회)
```bash
python3 refresh_prices.py            # 전 재료 가격 수집 → 금액 재계산 → validate
python3 refresh_prices.py --commit   # 검사 통과 시 커밋·푸시까지
```
schedule 등록은 운영 쪽에서 `refresh_prices.py --commit` 을 하루 한 번 실행하면 됩니다.
수집은 재료 전체를 매번 다시 받습니다(부분 캐시 없음). 실패 목록은 `data/price_fail.json`.

## 이용 인사이트 (방문자·검색·쿠팡 클릭)
- 브라우저가 익명 방문 ID(로컬스토리지, 안 되면 익명 쿠키)와 세션 ID로 `POST /api/track` 에 이벤트를 보냅니다(개인정보·IP·UA 원문 저장 없음, 봇 UA는 무시).
- 수집: `pv`(페이지 진입 → PV·UV·세션), `search`(요리/재료 검색어), `dish`(요리 조회), `cp`(쿠팡 클릭: `low` 최저가상품 · `pop` 판매많은상품 · `tool` 조리도구 · `conv` 편의점 · `cut` 부위 · `prod` 상품 · `reuse` 재료, 재료·요리·도구명 포함), `ev`(share_card·install_click·install_accept 등 전환).
- 유입 경로: 브라우저가 세션 첫 진입 때의 `document.referrer`·`utm_source`·`ref` 를 `src:{r,u,p}` 로 보내고(세션 스토리지 `bg_src` 에 보관해 새로고침·내부 이동에도 첫 유입 유지), 서버가 채널로 분류합니다 — 인스타그램(instagram.com, utm `ig`/`instagram`), 스레드(threads.com·net, `threads`), 유튜브(youtube.com·youtu.be, `yt`/`youtube`), 네이버(naver.com), 카카오톡(kakao), 구글(google.), 기타 외부 도메인은 호스트명, 없으면 `직접 접속`. 같은 세션은 첫 채널 고정(`_AN["sess_src"]`), `babgap.app` 내부 Referer 는 외부 유입으로 보지 않습니다. 날짜별 파일 `sources` 에 채널별 pv·visitors·session_ids·clicks 로 저장됩니다.
- 서버는 날짜별(KST) 메모리 버퍼에 모았다가 `ANALYTICS_FLUSH_EVENTS`(기본 8건) 또는 `ANALYTICS_FLUSH_SECONDS`(기본 20초)마다 `GH_TOKEN` 으로 `data-store` 브랜치의 `analytics/YYYY-MM-DD.json` 에 병합 저장합니다(실패분은 `data/analytics_pending.json` → 다음 flush 때 재시도, 토큰 없으면 `data/analytics/YYYY-MM-DD.json` 로컬 저장).
- 조회: `GET /api/_insights?days=7` — 일별 PV·UV·세션, `sources`(채널별 PV·UV·세션·쿠팡 클릭, 일별 `sources.daily` 와 기간 합계 `sources.total`), 쿠팡 클릭 유형·재료·요리 TOP, 검색어 TOP(요리/재료/없는 검색), 요리 조회 TOP, 공유·설치 전환 수, 저장 상태를 JSON으로 돌려줍니다. 관리자 확인용이며 홈 화면에는 표시하지 않습니다.

## 검사
```bash
python3 validate.py        # items 빈 요리 0, steps↔items 수치 일치, 금액 재계산, 상품 링크, 도구, 표기
python3 validate_split.py  # 1만 개 분할 배포본(index+11조각) 구조·금액·링크·사진·이름 중복
python3 test_search.py     # 대표 검색어·이상한 검색어에서 빈 화면이 나오지 않는지
```
검사가 실패하면 종료코드 1 로 끝나고, `refresh_prices.py --commit` 은 커밋하지 않습니다.

## Render 배포 메모
- 빌드: `pip install -r requirements.txt` · 실행: `gunicorn app:app` (`Procfile`, `render.yaml`)
- 환경변수: `DATA_DIR` (기본 현재 폴더). Render 무료 플랜은 디스크가 휘발성이라
  `live_prices.json`·`generated.json` 캐시는 재시작 시 사라집니다.
- **온디맨드 생성분 영구 저장(초기화 방지)**: 토큰을 넣으면 `data/generated.json` 을 GitHub 저장소에
  커밋해 두고, 재배포 뒤 로컬이 비면 그 원본에서 복구합니다.
  - `GH_TOKEN`(또는 `GITHUB_TOKEN`) — repo contents 쓰기 권한 토큰. **Render Environment에만** 넣습니다(코드에 금지).
  - `GH_REPO` 기본 `rlaxowls1267-png/babgap-data-store`(비공개), `GH_BRANCH` 기본 `data-store`.
    커뮤니티 글(`data/community.json`)과 이용 통계(`analytics/`)도 같은 저장소·브랜치에 쌓이므로,
    이 저장소는 **PRIVATE** 이어야 합니다. 공개 저장소 `rlaxowls1267-png/-` 에는 두지 않습니다.
    (2026-12-17: 공개 저장소의 `data-store` 브랜치는 삭제했습니다. 백업 원본은 비공개 저장소 하나뿐입니다.)
    저장 브랜치를 `main` 과 따로 두는 이유: `main` 에 커밋하면 Render가 재배포되어 요청이 끊깁니다.
  - 토큰이 없으면 조용히 로컬 파일만 씁니다(예전과 동일). 상태는 `GET /api/_store` 에서 보입니다(토큰 값은 안 나감).
  - 저장 실패분은 `data/generated.pending.json` 에 쌓아 두고 다음 요청 때 다시 시도합니다.
- 쿠팡파트너스 오픈API 키(`COUPANG_ACCESS_KEY`/`COUPANG_SECRET_KEY`)는 실적 조건(누적 15만 원) 미달로
  아직 발급되지 않아 쓰지 않습니다. 키가 생기면 `coupang_api.py` 가 자동으로 우선 사용하도록 붙여 두었습니다.
  키가 없으면 지금처럼 식비세이버 수집값 → 참고 단가 → 링크 순으로 조용히 내려갑니다.

## 사진
- 요리 완성 사진: 만개의레시피 레시피 대표 사진(근거로 쓰는 레시피와 같은 출처). `data/dish_images.json`에 수집 이력,
  `menu.json`의 `image`·`image_t`·`image_from` 으로 들어갑니다. `python3 attach_dish_images.py` → `--apply`.
- 해외 음식 사진: 위키미디어 공용·위키백과(자유 라이선스만) → TheMealDB → AI 생성 순서로 채웁니다.
  `python3 intl_images.py --run` → `--apply`, 전수 확인은 `python3 verify_intl.py`. AI 사진은
  `static/dish_imgs/{k}.jpg` 로 저장하고 `/static/dish_imgs/...` 로 서빙합니다.
- 재료 사진: 그 줄에 보이는 **쿠팡 상품** 사진. 식비세이버 카드에서 고르고 `img` + 후보 3개(`cands`)를
  `data/live_prices.json` 에 저장합니다. 1순위가 품절·사진 깨짐이면 다음 후보로 자동 교체.
- 규칙과 품절 판정 기준은 `docs/사진과_가격_규칙.md` 참고.

## 가격 점검
```bash
python3 repair_prices.py --report     # 기준 위반 목록
python3 repair_prices.py              # 다시 고르기(못 고르면 가격 비움)
```
한 팩 3만원·5kg·12개 이상 묶음, 가공식품, 그 재료가 아닌 상품은 쓰지 않습니다.

## 앱처럼 열리기 (PWA)
- `manifest.webmanifest`(192·512 PNG + SVG 아이콘, standalone, portrait) · `sw.js`(API는 네트워크 우선, 화면은 캐시 우선)
- `/sw.js` 는 `Cache-Control: no-cache` 로 내려 갱신이 막히지 않게 합니다.
- 홈 화면 담기: Android는 `beforeinstallprompt`, iOS는 "공유 → 홈 화면에 추가" 안내.

## 화면
- 상단 **집밥 소식**: 구글 뉴스 RSS 에서 '집밥·자취 요리·식비 절약·요리 도전' 인물 사례만 골라 3~4건.
  후보가 없으면 섹션을 숨깁니다(6시간 캐시).
- 검색: 요리 이름·별칭 우선, 재료로 검색하면 **그 재료가 주재료(main[])인 요리**부터 보여 줍니다.
  없는 요리는 그 자리에서 실제 레시피로 만들어 캐시합니다.
- 검색 결과는 사진 카드로 보여 주고, 하나를 고르면 그 요리만 크게 보여 줍니다. 위의 **← 검색 결과 보기**로 돌아갑니다.
- 유튜브 조회수 배지: `data/shows.json`(201건, 모두 100만 회 이상)에서 요리 이름이 맞는 영상만 답니다.
  영상이 없는 요리에는 배지를 달지 않습니다.
- 공유 카드: 상세 화면의 **공유 카드 만들기** → 1080×1350 PNG. iOS는 공유 시트, 그 밖에는 내려받기.
