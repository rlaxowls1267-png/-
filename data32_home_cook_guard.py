# -*- coding: utf-8 -*-
"""data32 — '집에서 따라할 수 있는 가정용 레시피 영상만' 영구 차단 가드 (v89.32, 2026-12-26 정식 탑재)

배경(태진님 절대 기준 추가 — IMG_1159):
  "기준추가: 집에서 따라할수있는 영상만 사용할 것"
  → `chueotang`(추어탕, 전체요리 1위)에 `요리요리 K-Food` 의 공장·대량 공정 영상
    (`6CgkWUhfp-4`, 6,082만 뷰)이 물려 있었다. 레시피가 아니라 대량 조리 구경 영상.

규칙(세 겹):
  1) CHANNEL_BLACKLIST — 공장·길거리·식당·방송·리뷰·먹방·반응 클립 채널이면 무조건 탈락(오류).
     예외: 사람이 "집에서 따라할 수 있는 레시피"로 확인해 승인한 (k, sid) 쌍만 통과(APPROVED).
  2) TITLE_BLACKLIST — 제목에 '업장용·업소용·공장·하루 N그릇·N년 전통·먹방·ASMR·리뷰·투어·
     해외반응·방송' 같은 비가정 신호가 있으면 오류.
  3) SOFT_PATTERNS — '식당·맛집·사장님·대박집·급식·호텔·뷔페·시장·길거리·포장마차·분식집·전통·
     대용량·시식…' 은 레시피 제목에도 흔하므로, 제목에 조리 신호(RECIPE_HINT·계량 단위)가 없고
     설명란에도 계량·단계가 없을 때만 오류. 있으면 통과.

  ※ 승인은 반드시 **k+sid 쌍**으로만 유효하다. 영상이 바뀌면(sid 변경) 자동으로 다시 검사된다.

  2026-12-26 전수 스캔(1,736종) 결과로 찾은 현재 노출분은 두 목록에 박아 둔다:
    PENDING_HIGH — v89.32(2026-12-26)에서 확정 비가정용 23종 중 21종을 가정용 정통 레시피 쇼츠로 교체 완료 → 목록에서 제거.
                   남은 2종(sasimi · hanse-bananauyu-yt)은 HOLD(레시피 쇼츠 후보 없음) — 기본은 경고, --strict/환경변수면 오류.
    REVIEW       — 의심·확인 필요 40종. 경고만.
    APPROVED     — 패턴에는 걸리지만 사람이 확인한 정상 레시피 12종.

사용(단독 실행):
  python3 data32_home_cook_guard.py [--recipes-web PATH] [--allow PATH] [--strict]
    --descs PATH  : {sid: desc} 또는 {k: desc} JSON (선택 — 설명란 계량·단계 대조)
  환경변수 BABGAP_HOME_COOK_STRICT=1 → PENDING_HIGH/REVIEW 도 오류.

validate.py 연결(초안):
  import data32_home_cook_guard as d32
  e, w, st = d32.check(shorts_items, names, descs=None, allow_path="data/home_cook_allowlist.json")
  errors["data32"] = e
"""
import json
import os
import re

# ── 1) 채널 블랙리스트: (정규식, 사유) — 채널명 기준(대소문자 무시) ─────────────
CHANNEL_BLACKLIST = [
    (r"요리요리\s*k-?food", "K-Food 공장·대량 공정 채널"),
    (r"k-?food\s*lab", "K-Food Lab 공정·수업 채널"),
    (r"street\s*food|길거리\s*음식", "길거리 음식 채널"),
    (r"야미보이|푸디보이|yummyboy|foodieboy|\beater\b", "해외·길거리 푸드 채널"),
    (r"한국맛집k", "KBS 맛집 방송 채널"),
    (r"흑백리뷰", "제품 비교·리뷰 채널"),
    (r"머먹남", "식당 투어 채널"),
    (r"술맛여행놈", "식당 리뷰 채널"),
    (r"1분\s*대리만족", "ASMR·먹방 채널"),
    (r"미국상여자|한눈에\s*세계를", "외국인·해외 반응 클립 채널"),
    (r"tv-people|tvpp|\bmbn\b|엠뚜루마뚜루|스튜디오슬램|스튜디오s\b|쇼츠클립|예능내컷|딴짓|meovvfantube",
     "방송·예능·드라마·아이돌 클립 채널"),
    (r"주백순대국", "식당 본점 자체 채널"),
    (r"사장님입니다", "식당 사장님 홍보 채널"),
    (r"맛또리", "식당 방문 리뷰 채널"),
    (r"흥미로운\s*30초", "호기심·정보 클립 채널"),
    (r"션과\s*함께", "운동 채널(오매칭)"),
    (r"순산\s*필수\s*코스", "출산 정보 채널(오매칭)"),
    (r"자체공감", "상식·트리비아 채널"),
    (r"파뿌리", "예능·먹방 채널"),
    (r"먹구원", "식당·음식 리뷰 채널"),
]

# ── 2) 제목 하드 블랙리스트: (정규식, 사유) ──────────────────────────────────
TITLE_BLACKLIST = [
    (r"업장용|업소용", "업장·업소용(상업용) 조리"),
    (r"공장|공정\s*과정|컨베이어|대량\s*생산|대량\s*조리", "공장·대량 공정"),
    (r"(?:하루|1일)\s*\d[\d,]*\s*(?:그릇|인분|개|마리|판|박스|접시|잔)", "하루 대량 판매량"),
    (r"\d{2,}\s*년\s*(?:전통|노포|달인|장인)", "○년 전통·달인·장인"),
    (r"먹방|asmr|브이로그|vlog|투어|리뷰|해외반응|외국인\s*반응|리액션|대리만족",
     "먹방·리뷰·투어·반응"),
    (r"(?:MBC|KBS|SBS|EBS|TV조선|JTBC|채널A)\s*(?:공식|방송|다큐|예능)|#?방송\b|TV\s*예능|방송\s*클립",
     "방송·예능 클립"),
]

# ── 3) 소프트 단어: 제목에 있으면 '조리 신호'가 없을 때만 오류 ───────────────
SOFT_PATTERNS = [
    (r"(?<![중한양일분사])식당", "식당"),
    (r"맛집|노포|대박집", "맛집·노포"),
    (r"포장마차|분식집|시장|길거리", "시장·길거리·포장마차"),
    (r"호텔|뷔페|급식|대용량", "호텔·뷔페·급식·대용량"),
    (r"전통|시식|정육|수산", "전통·시식·정육·수산"),
    (r"사장님", "사장님 언급"),
]

RECIPE_HINT = re.compile(
    r"(레시피|만드는|만들기|만들어|황금|초간단|비법|끓이|끓는|볶|굽|구워|조리|해먹|해 먹|집에서|"
    r"간단|쉽게|쉬운|완성|방법|how to|recipe|소스|양념|따라|배워|알려|비율|꿀팁|꿀조합)", re.I)
AMT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:g|kg|ml|L|큰술|작은술|스푼|컵|개|알|쪽|장|대|줄|꼬집|인분|T\b|t\b)")
STEP_RE = re.compile(r"(?:^|\n)\s*(?:\d[\).\]]|①|②|③|1\.|2\.|3\.|▶|✔)")

# ── 이번 스캔(2026-12-26) 결과 ───────────────────────────────────────────────
#   PENDING_HIGH: 확정 비가정용 — 교체 필요(같은 sid 인 동안만 보류)
# v89.32(2026-12-26): 비가정용 HIGH 23종 중 21종을 가정용 정통 레시피 쇼츠로 교체 완료 → PENDING_HIGH 에서 제거.
#   (교체 내역·근거: work/v8932-apply/decisions_v8932.json)
#   남은 2종은 HOLD — 사람이 확인할 후보 쇼츠가 없어 현행 유지 중이다.
PENDING_HIGH = {
    "sasimi": {
        "sid": "55pbAc1vNK8",
        "why": "HOLD(v89.32) — 알로에 사시미: 라이브 Shorts 검색 6개 검색어에서 레시피 쇼츠 후보 0(알로에 재배·피부·청/주스만) — 교체 보류, 현행 유지(호기심·정보 클립)"
    },
    "hanse-bananauyu-yt": {
        "sid": "8Xf5fNuS54A",
        "why": "HOLD(v89.32) — 바나나우유: 라이브 Shorts 검색 10개 검색어 결과 0건(편의점 랭킹·리뷰·외국인 반응뿐) — 교체 보류, 현행 유지(상식·트리비아)"
    }
}

#   REVIEW: 의심·확인 필요
REVIEW = {
    "jumeokbap": {
        "sid": "ieJrwrkGLEg",
        "why": "먀쿡 '[짱구는 못말려] 얼굴보다 더 큰 킹사이즈 주먹밥' — 애니 재현·대왕 사이즈, 레시피인지 먹방인지 확인 필요 (전체요리 3위·4,543만 뷰)"
    },
    "miyeokguk": {
        "sid": "jtPQEYqpg_Q",
        "why": "건강이좋다 — 건강정보 채널의 '맹물에 불리지 마세요' 팁 영상(레시피 여부·조리 과정 확인 필요, 전체요리 8위)"
    },
    "gimchibokeumbap": {
        "sid": "lyhSBLDOamE",
        "why": "제목 '(업장용)김치볶음밥 양념만들기' — 상업(업장)용 양념 배합. 전체요리 15위·1,319만 뷰"
    },
    "bean-sprout-soup": {
        "sid": "-u9NMKdEkcU",
        "why": "킴서울 '매운 음식점에서 주면… 리필하는 시원한 콩나물국' — 음식점 스타일 재현 레시피 여부 확인 필요 (전체요리 25위)"
    },
    "muguk": {
        "sid": "a1obzltlGZs",
        "why": "김나영의 nofilterTV — 셀럽 채널의 소고기 무국 영상(설명란에 레시피 없음, 전체요리 46위)"
    },
    "samgyetang": {
        "sid": "e8ldLVmL_hw",
        "why": "Mrs_river10 '15인분 삼계탕' — 59초 대용량 조리(레시피 여부 확인 필요)"
    },
    "dwaejigukbap": {
        "sid": "5EOQDZ7Qrc4",
        "why": "이대박 '서울에서는 돼지국밥을 왜 안 먹을까?'(18초) — 정보성 영상인지 레시피인지 확인 필요"
    },
    "kongnamulnaengguk": {
        "sid": "pPY_HYOKObk",
        "why": "채널아하(채널A 행복한아침) — 방송 레시피 클립"
    },
    "godeungeogui": {
        "sid": "4kvLsshjtE0",
        "why": "건강해져 썰 — 이슈·방송 클립 채널의 고등어구이 팁(레시피 여부 확인 필요)"
    },
    "galchijorim": {
        "sid": "BQ88N8Kk_eo",
        "why": "예능내컷 — 냉장고를 부탁해 '최강록 갈치조림 덮밥' 방송 클립"
    },
    "sotbap": {
        "sid": "QZTA7b1YLIQ",
        "why": "나니까 — '솥밥 전문가가 선택한 1등솥밥' 설명란 소세지김치 토마토솥밥(변형 의심)"
    },
    "beikeonjumeokbap": {
        "sid": "434PwgnCpQg",
        "why": "애니밥 — '[짱구는못말려] 대왕베이컨주먹밥' 애니 재현(레시피·재료 확인 필요)"
    },
    "sundaegukbap": {
        "sid": "G0YIlfdfnfA",
        "why": "한끼대첩 — 제목 '업소용 순대국 맛내기'(상업용 표현)"
    },
    "ribonjumeokbap": {
        "sid": "AMuRLMQQqI4",
        "why": "제목 '#유료광고 최유라 맞간장' — 간장 브랜드 유료 광고 레시피"
    },
    "myeolchikalguksu": {
        "sid": "cg5dvretf0o",
        "why": "푸짐스 — 제목은 레시피지만 해시태그·설명이 라면 제품 리뷰 중심"
    },
    "oikkakdugi": {
        "sid": "DvOmi9CsRPI",
        "why": "후다닥공구TV — 오이 20개 대용량 레시피·공구 채널"
    },
    "mugochujangajji": {
        "sid": "pPDFVtlnFwg",
        "why": "김진옥요리가좋다 — '무고추장아찌' 키인데 영상은 '삭힌고추 고추장아찌' (다른 요리 공유 의심)"
    },
    "bibimmyeon": {
        "sid": "762uFZQVjQ0",
        "why": "먹스타 선장 TV '문래동 카이스트표 비빔면' — 사업·메뉴 아이디어성인지 레시피인지 확인 필요"
    },
    "bokeumbap": {
        "sid": "35lPPixacpw",
        "why": "딴짓 — 냉장고를 부탁해 '중식 계란 볶음밥' 방송 예능 클립(레시피 장면 포함 여부 확인 필요)"
    },
    "danhobakseupeu": {
        "sid": "xzp3l9g4KWA",
        "why": "쇼츠클립 — 강레오 단호박 스프 방송 클립(레시피 소개인지 예능 클립인지 확인 필요)"
    },
    "syabeusyabeu": {
        "sid": "1ODs8duhj0c",
        "why": "우와소 Wowcow '샤브샤브' 18초 — 설명 없음(광고 문의만), 레시피 영상인지 확인 필요"
    },
    "tomatoseupageti": {
        "sid": "4VOZQWJiixs",
        "why": "망구미 — 코스트코 토마토홀 '추천템' 홍보 중심(레시피 포함)"
    },
    "nudeugimbap": {
        "sid": "1iX7eg1Fhas",
        "why": "츄릅 — '누드김밥 7줄 남편 출근도시락' 89초, 도시락 브이로그 성격 혼합"
    },
    "hwangtaeguk": {
        "sid": "EFepp4uTF4U",
        "why": "굿레터 — 김정난 황태국 다이어트 정보 + 쿠팡 파트너스(황태채 추천)"
    },
    "guljjamppong": {
        "sid": "FWaS8igfKGA",
        "why": "성공맛집 얌야미 '굴짬뽕=쉬워서 부끄러운 요리' — 맛집·횟집 채널, 레시피 영상인지 확인 필요"
    },
    "hwogwosogogi": {
        "sid": "5ysj2vkmJHQ",
        "why": "이상한 과자가게 — 훠궈 토마토탕 레시피(댓글 이벤트·제품 증정 포함)"
    },
    "seuteikeudeopbap": {
        "sid": "gsKTpEDzwQA",
        "why": "우유커플 — '육아휴직한 남편 밥챙기기' 육아 브이로그 성격 혼합"
    },
    "eomukjorim": {
        "sid": "UTtpcRlEthc",
        "why": "채널아하(채널A 행복한아침) — 방송 레시피 클립"
    },
    "ohyangjangyuk": {
        "sid": "0COyUEANhC0",
        "why": "청이레시피 — 설명란에 저압냄비 판매·주문(010) 안내가 붙은 레시피 영상(광고성)"
    },
    "doenjangramyeon": {
        "sid": "Ir4wGaWPZMY",
        "why": "엉이밥상 — 나혼자산다 아기맹수 냉이된장라면 재현 레시피(정상 가능)"
    },
    "hakataramen": {
        "sid": "tQCCm4tJHCE",
        "why": "뚝딱거리는cooking — 코스트코 추천템(이푸도 하카타라멘) 개봉·조리(제품 리뷰)"
    },
    "madeulren": {
        "sid": "A6v0j5AgN7s",
        "why": "이상한 과자가게 — '베이킹하는 사람들이 나가서 마들렌 안사먹는 이유?' 조리 과정 여부 확인 필요"
    },
    "doneocheu": {
        "sid": "ZSK2wuwhNKA",
        "why": "짧을숏 — 정보·이슈 채널 '백만유튜버가 인정한 한국의 던킨도너츠'"
    },
    "yakgwa": {
        "sid": "fpuJoNLtQSg",
        "why": "이상한 과자가게 — '48시간 만든 약과' 조리 과정 영상일 수 있음"
    },
    "makarong": {
        "sid": "CvErI3rA8ZU",
        "why": "이상한 과자가게 — '재료비 7000원으로 마카롱' 조리 과정 포함 가능"
    },
    "tako": {
        "sid": "9cfVF7WmpUU",
        "why": "과장말고 사장하자 — 사업·컨설팅 채널 '타코 업그레이드 해주는 이원일 셰프'"
    },
    "beigeul": {
        "sid": "c151FVX-UTg",
        "why": "식탁일기 — 베이글 SSG 할인 프로모션 링크 포함(광고·제휴)"
    },
    "hwinangsie": {
        "sid": "uxe_l6_lKG8",
        "why": "혜다다 베이킹 — 다이소 천원 베이킹틀 신상·추천템 소개 중심"
    },
    "menbosya": {
        "sid": "QN6czAZSycA",
        "why": "노브랜드 공식 채널 — 자사 제품(냉동 새우살) 레시피(브랜드 마케팅)"
    },
    "hoddeok": {
        "sid": "O77IZOov9Ak",
        "why": "치커리집 — 쿠팡 겨울 간식템(호떡 믹스) 소개 중심"
    }
}

#   APPROVED: 패턴에는 걸리지만 사람이 확인한 정상 가정용 레시피
APPROVED = {
    "yangjangpi": {
        "sid": "nSv9efhQ1yE",
        "why": "K-Food Lab 중식 조리기능사 실습 강의지만 설명란에 양장피 재료·계량 전체 — 집에서 따라 가능"
    },
    "chijeudeunggalbi": {
        "sid": "qRoqpXeMN94",
        "why": ""
    },
    "rapseutabeoteogui": {
        "sid": "zt-cf2ucSaY",
        "why": "이아온 랍스터 버터구이 asmr — 설명란에 재료(랍스터·버터·마늘) 있음"
    },
    "sujepikeul": {
        "sid": "YHsbCp7QCg4",
        "why": "쓸모집 수제피클 레시피(피자집 사장님 전수) — 집에서 따라 가능"
    },
    "caesar-salad-yt": {
        "sid": "KoBx7EEBohM",
        "why": "백종원의 쿠킹로그 특별방송 레시피"
    },
    "dwenjang": {
        "sid": "0MuBjsG-Jvg",
        "why": "곰쿡 급식대가 된장찌개 — 레시피(#레시피 해시태그)"
    },
    "baekjongwon-doenjangjjigae-yt": {
        "sid": "0MuBjsG-Jvg",
        "why": "곰쿡 급식대가 된장찌개 — 레시피(#레시피 해시태그)"
    },
    "dwaeji-bulbaek-yt": {
        "sid": "2T7BfP1sx9g",
        "why": "백종원 PAIK JONG WON 기사식당st 돼지불백 레시피"
    },
    "gamjasaelreodeusaendeuwichi": {
        "sid": "YL8fTA0x4vU",
        "why": "모모키친 대용량 감자샐러드 샌드위치 — 집밥 레시피"
    },
    "sigeumchidoenjangguk": {
        "sid": "ouKphX9nR14",
        "why": "맛있수달 급식대가 시금치된장국 — 레시피"
    },
    "yubu-udon-yt": {
        "sid": "11JSjR4mHAk",
        "why": "아롱레시피 포장마차 유부우동 — 레시피"
    },
    "ppalgankongnamulmuchim": {
        "sid": "SoQK5gn2VKM",
        "why": "후딱엄마 '반찬가게 사장님' 표현이지만 집밥 콩나물무침 레시피"
    }
}

STRICT_ENV = "BABGAP_HOME_COOK_STRICT"
DEFAULT_ALLOW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "home_cook_allowlist.json")


def _recipe_evidence(title, desc):
    """제목 조리 신호 또는 설명란 계량·단계."""
    if RECIPE_HINT.search(title or ""):
        return True
    if AMT_RE.search(title or ""):
        return True
    d = desc or ""
    if re.search(r"#?\s*레시피|recipe", d, re.I) and len(AMT_RE.findall(d)) >= 1:
        return True
    if len(AMT_RE.findall(d)) >= 3 or len(STEP_RE.findall(d)) >= 3:
        return True
    return False


def _load_allow(path):
    approved = dict(APPROVED)
    if path and os.path.exists(path):
        try:
            d = json.load(open(path, encoding="utf-8"))
            for k, v in (d.get("approved") or {}).items():
                if isinstance(v, dict) and v.get("sid"):
                    approved[k] = v
        except Exception:  # noqa: BLE001
            pass
    return approved


def check(shorts_items, names=None, descs=None, allow_path=None, strict=None):
    """shorts_items: shorts.json['items'], names: {k: 요리명}, descs: {sid|k: 설명}
    반환 (errors, warnings, stats). errors 가 비어 있어야 배포 가능."""
    names = names or {}
    descs = descs or {}
    approved = _load_allow(allow_path or DEFAULT_ALLOW)
    if strict is None:
        strict = os.environ.get(STRICT_ENV, "0") == "1"
    errors, warnings = [], []
    st = {"approved": 0, "pending_high": 0, "review": 0, "new": 0}

    for k, v in (shorts_items or {}).items():
        v = v or {}
        sid = v.get("sid") or ""
        title = v.get("title") or ""
        channel = v.get("channel") or ""
        desc = descs.get(sid) or descs.get(k) or ""
        name = names.get(k) or ""

        ch_hits = [why for rx, why in CHANNEL_BLACKLIST if re.search(rx, channel, re.I)]
        ti_hits = [why for rx, why in TITLE_BLACKLIST if re.search(rx, title, re.I)]
        soft = [lab for rx, lab in SOFT_PATTERNS if re.search(rx, title)]
        hard = ch_hits + ti_hits
        recipe_ok = _recipe_evidence(title, desc)
        flagged = bool(hard) or (bool(soft) and not recipe_ok)

        a = approved.get(k)
        if a and a.get("sid") == sid:
            st["approved"] += 1
            continue
        ph = PENDING_HIGH.get(k)
        if ph and ph.get("sid") == sid:
            st["pending_high"] += 1
            if flagged:
                msg = f"{k}({name}) sid={sid} 제목='{title[:50]}' — {ph.get('why', '')}"
                (errors if strict else warnings).append("[비가정·교체필요] " + msg)
            continue
        rv = REVIEW.get(k)
        if rv and rv.get("sid") == sid:
            st["review"] += 1
            if flagged:
                msg = f"{k}({name}) sid={sid} 제목='{title[:50]}' — {rv.get('why', '')}"
                (errors if strict else warnings).append("[의심·확인필요] " + msg)
            continue
        if not flagged:
            continue
        st["new"] += 1
        why = ", ".join(hard) if hard else f"소프트:{','.join(soft)} + 조리 신호 없음"
        errors.append(f"[비가정 신규] {k}({name}) sid={sid} 제목='{title[:60]}' 채널='{channel[:30]}' — {why}")

    # 목록 위생 점검: sid 가 바뀌었거나 노출에서 빠진 항목
    for label, d in (("교체필요", PENDING_HIGH), ("검토대기", REVIEW), ("승인", approved)):
        for k, v in d.items():
            cur = (shorts_items.get(k) or {}).get("sid")
            if not cur:
                warnings.append(f"{label} 목록에만 있음(노출 아님 → 정리): {k}")
            elif cur != v.get("sid"):
                warnings.append(f"{label} sid 불일치(교체됨 → 목록 정리): {k}")
    return errors, warnings, st


def _main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipes-web", default=None)
    ap.add_argument("--allow", default=None)
    ap.add_argument("--descs", default=None)
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    rw = a.recipes_web or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "recipes-web")
    sh = json.load(open(os.path.join(rw, "data", "shorts.json"), encoding="utf-8"))["items"]
    cat_items = json.load(open(os.path.join(rw, "data", "catalog.json"), encoding="utf-8"))["items"]
    names = {x["k"]: x.get("name") for x in cat_items}
    descs = json.load(open(a.descs, encoding="utf-8")) if a.descs else {}
    errors, warnings, st = check(sh, names, descs=descs, allow_path=a.allow,
                                 strict=(True if a.strict else None))
    print(f"[data32] 노출 {len(sh)}종 · 승인유지 {st['approved']} · 교체필요 {st['pending_high']} · "
          f"의심 {st['review']} · 신규 {st['new']}")
    for w in warnings[:60]:
        print("  [경고]", w)
    for e in errors[:60]:
        print("  [오류]", e)
    print("오류", len(errors), "건")
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    _main()
