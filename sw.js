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
//     '유튜브 100만+ 영상 705개 · 요리 10,561개...' 통계 줄과 관련 JS·CSS 삭제 (2026-12-17)
const CACHE = "babgap-v22";
const SHELL = ["/", "/manifest.webmanifest", "/babgap-sign.png", "/babgap-sign-xmas.png", "/favicon.ico", "/icon-192.png", "/icon-512.png", "/apple-touch-icon.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()).catch(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // API는 항상 네트워크 우선 (가격·레시피는 최신이어야 함)
  if (url.pathname.startsWith("/api/")) {
    e.respondWith(
      fetch(req).catch(() => caches.match(req).then((r) => r || Response.error()))
    );
    return;
  }

  // 화면·아이콘은 캐시 먼저, 뒤에서 갱신
  e.respondWith(
    caches.match(req).then((hit) => {
      const net = fetch(req)
        .then((res) => {
          if (res && res.status === 200 && res.type === "basic") {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => hit);
      return hit || net;
    })
  );
});
