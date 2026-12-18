// 밥값 서비스 워커 — 앱처럼 열리게 하는 최소 캐시
// v5: 상세 화면 5가지 수정 — 버튼 이름(최저가상품·판매많은상품), '처음 장보면' 줄 삭제,
//     조리도구 한 칸으로, 꿀팁 노란 카드, 유튜브 카드 개편 (2026-12-16)
// v6: 🏪 편의점 꿀조합 별도 섹션 — 일반 레시피(10,560개)와 섞지 않고 따로 보여 주고,
//     품목마다 최저가상품·판매많은상품 쿠팡 링크를 붙였다 (2026-12-16)
// v7: 홈 간판을 '모던 웜 키친' 이미지(babgap-sign.png)로 교체 (2026-12-16)
// v8: 상세 화면에 '배달 vs 집밥' 충격 비교 배너, 주재료가 겹치는 '이 재료로 내일 또' 연관 요리,
//     재료비·한 그릇 라벨 글씨를 키움. 공유 카드에 절약 차액을 가장 크게. 간판 배경을 순백으로.
//     홈의 중복 편의점 카드를 뺐다(상단 🏪 편의점 버튼으로 들어간다) (2026-12-16)
// v9: 음식 사진 누락·깨짐 전수 복구(작은 사진 로컬 서빙 포함) · 재료 사진 보완 · 홈 요리 수 문구 10,560개 · 확인 날짜 기준일 표시 (2026-12-16)
// v10: 파비콘·홈 화면 아이콘·링크 미리보기(og:image)를 새 밥값 로고로 교체 — 이모지 SVG 파비콘 폐기 (2026-12-16)
// v11: 유입 경로(채널별) 추적 추가 — Referer·utm_source·ref 를 세션 첫 진입 기준으로 /api/track 에 전달 (2026-12-16)
// v12: 🏪 편의점 꿀조합 79개 전부에 실제 완성 사진 추가 — 저장소에 포함한 로컬 사진(static/dish_imgs)으로 서빙, 목록 카드·상세 대표 사진 (2026-12-16)
// v13: 🍂 제철 음식 섹션 — 1~12월 제철 채소·과일·수산물(농사로·농정원·해양수산부 자료)과 그 재료로 만드는 요리 연결 (2026-12-16)
// v17: 🍂 제철 화면에 전체·채소·과일·수산물 분류 탭(N개) 추가, 카드 사진 아래 분홍 분류 띠 제거,
//     📖 요즘 요리 이야기를 조리 원리·상식 10편(제목·한 줄 요약·본문·꿀팁·근거 자료·요리 연결)으로 확장하고
//     요리이야기 배지(v3_cand1_story)를 상단 탭·홈·섹션 헤더에 적용 (2026-12-16)
// v19: 🧾 재료 단가·사진 전수 채우기 — 값이 비어 있던 재료 829종(소갈비·동태포·불닭볶음면·냉면육수·
//     카타이피·마시멜로·화이트초콜릿 등)에 시세·같은 재료 단가를 넣어 재료비 합계가 비지 않게 했고,
//     사진이 없던 재료(물·얼음 포함)에도 사진을 붙였다. 10,561개 요리 1인분 값을 상세 합계와 똑같이 맞춤 (2026-12-16)
// v18: 🍳 주방꿀템 탭 신설 — 요리 상세의 뻔한 조리도구(식칼·냄비) 섹션을 빼고, 시간·손품을 줄여 주는
//     도구 7종을 실사진·쿠팡 링크와 함께 별도 화면으로 모았다. 🏪 편의점 카드 밑 분홍 분류 띠도 제거.
//     🎄 크리스마스 테마(눈·등불 가랜드·산타모자·선물)는 한국시간 12/1~12/25에만 켜지고 12/26 0시에 자동 복귀 (2026-12-16)
// v20: 홈 간판을 확정된 3D 밥값 로고(도자기 밥그릇·가격표 + 코랄 오렌지/딥 차콜 매트 서체)로 교체,
//     간판 아래 메인 부제 '이제는 집밥이 대세!' 추가, 어색한 SVG 산타모자·선물 제거,
//     내장 CATMAP 오분류(나물·해산물 등)를 ing_cat.json 과 일치시킴, 아이콘·OG 이미지도 새 로고로 (2026-12-17)
// v21: 🎄 홈 간판에 크리스마스 전구 로고(babgap-sign-xmas.png, 12/1~12/25 한국시간) 적용 — 12/26 0시에 기본 로고로 자동 복귀.
//     상단 등불 가랜드 제거(간판 로고에 전구가 들어감), 눈송이·'메리 크리스마스' 배지는 12/25까지 유지.
//     메인 부제를 '배달보다 집밥, 한 끼 얼마 아낄까?' 로 교체 (2026-12-17)
// v22: 부제를 로고와 어울리는 둥근 서체로 바꾸고 크기·굵기 조정 — 메인 부제 '배달보다 집밥, 한 끼 얼마 아낄까?'
//     카페24 써라운드(Cafe24Ssurround) 15px/700(데스크톱 16.5px), 서브 문구 '유튜브 100만+ 레시피와 장보기를 한 번에'
//     나눔스퀘어라운드(NanumSquareRound) 12px/500 회색(#777), 쿠팡 단어 제거. 간판 아래
//     간판 아래 유튜브 영상 수·요리 수 통계 줄과 관련 JS·CSS 삭제 (2026-12-17)
// v23: 캐시 때문에 구버전(v18 산타모자) 화면이 계속 뜨던 문제 수정 (2026-12-17)
//   · 홈 화면(HTML)과 간판·아이콘은 '무조건 네트워크 우선' — 성공하면 캐시를 갱신하고,
//     오프라인이거나 실패했을 때만 캐시본을 쓴다. (예전에는 캐시 우선이라 첫 접속에 옛 화면이 떴다)
//   · 새 워커가 켜질 때 열려 있던 화면을 한 번 새로 고쳐, 이미 방문한 브라우저도 바로 새 버전을 보게 한다
// v24: 첫 화면(홈) 정리 — 추천 검색어 칩(김치찌개·제육볶음 등), 「12월 제철 음식」·「요즘 요리 이야기」
//   미리보기 카드 섹션을 홈에서 뻤다. 홈은 상단 4탭 → 로고·부제 → 검색창 → 실시간 음식 검색 순위만.
//   제철·요리이야기는 상단 탭 화면에서 그대로 열리고, 검색 실패 시 '혹시 이걸 찾으셨나요?' 칩은 유지 (2026-12-17)
// v26: 푸터 안내 6종 전수 점검 — 커뮤니티(닉네임·글·댓글·사진 저장·공개)를 반영해 개인정보 처리방침을 다시 쓰고,
//   이용약관(게시물 작성 기준·삭제·제한) 모달을 푸터에 추가. 이용안내에 시세 변동·배달 기준·커뮤니티 이용 방법 명시,
//   서비스 소개·레시피 기준·제휴·문의 문체 정리 (2026-12-17)
// v27: 요리 상세의 재료비 안내·배달 vs 집밥 비교 간략화(시안 1) — 상단 5~6줄 안내를 한 줄
//   ('실제 쓰는 양 기준 · 양념 포함, 가스·전기 제외 (날짜 기준)')로 줄이고, 검은 박스 2개(.gain+.verdict)와
//   4줄 .basis 설명을 없애 검은 카드 1개(아껴요 + % 절약 + 한 줄 서브)와 막대 2줄만 남겼다.
//   배달·집밥 금액이 390px에서 '약 13,00...'으로 잘리던 문제를 폰트 clamp·여백 조정으로 고침 (2026-12-17)
// v28: 추가 요금 제거 — 배달 값은 배달 플랫폼에서 팔리는 메뉴 가격의 평균치를 그대로 쓴다(요금 가산 없음).
//   화면·문구·공유 카드에서 '포함'·'+3,000' 같은 요금 표기를 전부 걷어내고, 계산식도 범위 중간값+요금에서 메뉴 평균가로 바꿈 (2026-12-17)
// v29: 요리 상세의 겹치는 '이 재료로 내일 또 해 먹을 수 있어요' 연관 요리 구간을 없애고,
//   '남은 재료로 한 끼 더!' 카드에 음식 사진과 새 설명 문구를 넣었다 (/api/reuse 에 image·image_t 추가).
//   유튜브 섹션 제목은 '가장 인기 있는 관련 영상', 맨 아래 '공유 카드 만들기'는 '해당 레시피 공유'
//   (해당 요리 주소 ?dish=키 + 요약을 Web Share API로 공유, 미지원은 링크 복사+토스트)로 바꿨다 (2026-12-17)
// v30: 링크 공유 미리보기(OG·트위터·매니페스트) 문구를 새 문구로 교체 — 제목 '밥값 — 배달보다 집밥, 한 끼 얼마 아낄까?',
//   설명 '요리 이름만 치면 집밥 한 그릇 원가, 배달 평균가 비교, 최저가 장보기와 인기 레시피까지 한 번에 보여 드려요.' (2026-12-17)
// v31: 앱 이름 정리 — 홈 화면·설치 이름(매니페스트 name)을 '밥값 — 집밥 원가·최저가 장보기·레시피'로 바꿨다.
//   레시피·장보기·원가만 남기고 낡아서 쓰지 않는 항목 표기는 화면·매니페스트에서 모두 걷어냈다 (2026-12-17)
// v32: 검색 등록 — /robots.txt(홈·요리 주소 허용, /api/ 제외)와 /sitemap.xml(홈 + 요리 10,561개 ?dish= 주소)를
//   서버에 추가. 서비스워커는 이 두 주소를 가로채지 않고 서버 응답을 그대로 보낸다 (2026-12-17)
// v33: 웜피치 브랜드 전면 적용 — 홈·상세·전 화면을 웜 크림(#FAF8F5)·소프트 피치(#FFE9DD)·포인트 오렌지(#FF5830)
//   팔레트로 통일(시안 A1·B1·C·D). 상단 바에 A1 로고·'홈 화면에 추가' 알약 버튼, 상세에 배달 vs 집밥 비교 →
//   아낀 금액(차콜 카드) → 막대 → 재료 4줄+더 보기 → 2인분 장보기 CTA. 파비콘·앱 아이콘은 A1 미니멀 웜피치,
//   링크 미리보기는 B1 배너(1200×630). 첫 화면에 안심 문구 추가 (2026-12-18)
// v34: 인기 요리 30종 사진을 무료 라이선스 사진(Wikimedia Commons, CC0·퍼블릭 도메인·CC BY)으로 교체 —
//   출처 글자(워터마크)가 박힌 사진을 없애고, CC BY 사진 17장은 상세 사진 아래에 작가·라이선스를 표시.
//   푸터에 '사진 출처' 안내(작가·라이선스·원문 링크) 추가 (2026-12-18)
const CACHE = "babgap-v34";
const SHELL = ["/", "/manifest.webmanifest", "/babgap-sign.png", "/babgap-sign-xmas.png", "/favicon.ico", "/icon-192.png", "/icon-512.png", "/apple-touch-icon.png"];
// 항상 네트워크에서 먼저 받아야 하는 주소 — 화면(HTML)과 브랜딩/아이콘 자산
const FRESH_PATHS = new Set([
  "/", "/index.html", "/manifest.webmanifest",
  "/babgap-sign.png", "/babgap-sign-xmas.png", "/og-image.png",
  "/icon-192.png", "/icon-512.png", "/apple-touch-icon.png", "/favicon.ico"
]);

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()).catch(() => self.skipWaiting())
  );
});

// 옛 버전 캐시를 지웠는지 — 지웠다면 이미 이 앱을 쓰던 브라우저이므로 화면을 한 번 새로 고친다
let replacedOld = false;

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => {
        const old = keys.filter((k) => k !== CACHE);
        replacedOld = old.length > 0;
        return Promise.all(old.map((k) => caches.delete(k)));
      })
      .then(() => self.clients.claim())
      // 새 버전이 처음 켜질 때 한 번만 — 열려 있던 화면을 새 HTML로 다시 받게 한다.
      // (예전 워커가 캐시 우선으로 옛 HTML을 물고 있던 브라우저도 바로 새 버전을 본다)
      .then(() => (replacedOld ? self.clients.matchAll({ type: "window", includeUncontrolled: true }) : []))
      .then((wins) => Promise.all((wins || []).map((w) => {
        try { return w.navigate(w.url).catch(() => {}); } catch (_) { return null; }
      })))
      .catch(() => {})
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // 검색로봇용 robots.txt·sitemap.xml 은 가로채지 않는다 — 항상 서버 응답 그대로
  if (url.pathname === "/robots.txt" || url.pathname === "/sitemap.xml") return;

  // API는 항상 네트워크 우선 (가격·레시피는 최신이어야 함)
  if (url.pathname.startsWith("/api/")) {
    e.respondWith(
      fetch(req).catch(() => caches.match(req).then((r) => r || Response.error()))
    );
    return;
  }

  // 화면(HTML)·간판·아이콘은 무조건 네트워크 우선 — 실패했을 때만 캐시본
  const isDoc = req.mode === "navigate" || url.pathname === "/" || url.pathname === "/index.html";
  if (isDoc || FRESH_PATHS.has(url.pathname)) {
    e.respondWith((async () => {
      const key = isDoc ? "/" : req;
      try {
        const res = await fetch(req, { cache: "no-cache" });
        if (res && res.status === 200 && res.type === "basic") {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(key, copy)).catch(() => {});
        }
        return res;
      } catch (_) {
        // 오프라인·서버 실패 — 캐시본(주소에 ?v=23 같은 꼬리표가 붙어 있어도 경로로 찾는다)
        const hit = (await caches.match(key)) || (await caches.match(req)) ||
                    (await caches.match(url.pathname)) || (await caches.match("/"));
        return hit || Response.error();
      }
    })());
    return;
  }

  // 그 밖의 사진·정적 파일은 캐시 먼저, 뒤에서 갱신
  e.respondWith(
    caches.match(req).then((hit) => {
      const net = fetch(req)
        .then((res) => {
          if (res && res.status === 200 && res.type === "basic") {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => hit);
      return hit || net;
    })
  );
});
