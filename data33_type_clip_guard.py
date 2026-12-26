# -*- coding: utf-8 -*-
"""data33 — 요리 종류 충돌(A)·방송·리뷰 클립(B)·설명란 레시피 부재(C)·핵심어 부재(D)·잔여 변형/비가정 신호(E) 통합 가드 (v89.34 초안)

배경(2026-12-26 태진님 지적 IMG_1162 + "전체를 다시 전수검사하라고했잖아 / 이런오류를 찾아내"):
  노출 1,734종 전수 감사(work/audit-dish-type-and-clip-2026-12-26/REPORT.md)에서
   - `galchijorim`(갈치조림)에 예능내컷 "최강록의 갈치조림 덮밥" 방송 클립이 붙어 있고 만드는 법이 없음
   - 형태 접미사 충돌·방송 클립·설명란 레시피 부재 등이 전체에 남아 있음을 확인.

규칙(전부 additive — data31/data32 는 건드리지 않는다):
  A) TYPE_SUFFIX  : 앱 요리명에 없는 형태어(덮밥·볶음밥·국밥·라면·파스타·찌개·구이·전…)가 제목에 붙으면 —
       - '이름 → 이름+형태어'(예: 갈치조림 → 갈치조림 덮밥) 또는 다른 계열 형태 전환 = HIGH
       - 같은 계열 내 조리 변형 = MED, 비유·해시태그·계열 동의어 = LOW
  B) NO_RECIPE_CLIP: 방송·예능·먹방·리뷰·방문·랭킹·브이로그·광고/공구·업소/대량 신호 + 설명란 레시피 텍스트 없음 = HIGH
       (설명란에 레시피가 있으면 MED/LOW 로 강등 · descs 없이 호출하면 레시피 유무를 모르므로 B는 MED 상한)
  C) NO_DESC_RECIPE: 설명란 비어 있음 = HIGH, 설명란은 있으나 계량·단계 단서 없음 = MED.
       (descs 가 없으면 이 규칙은 건너뛴다 — validate.py 기본 호출에서 오류 0 보장)
  D) MISSING_CORE  : 요리명 핵심 어근(부분문자열·동의어 포함)이 제목·설명란 어디에도 없음 = HIGH
       (descs 가 없으면 건너뜀. meta={k:{main,ing}} 를 주면 더 정확)
  E) RESIDUAL      : data31/data32 를 통과한 뒤 남은 업소·대용량 = HIGH, 식단/기기/대체 변형 = MED,
       외식 표현·화제 문구·설명란 단서 = LOW

  · 승인/기준선: data33_baseline.json (현재 노출 1,734종에서 확인된 A~E 결과를 k+sid 쌍으로 기록).
    같은 k 라도 sid 가 바뀌면 기준선이 자동 무효 → 다시 검사된다(재발 방지).
  · 기존 가드 존중: data31 approved / data32 APPROVED 에 같은 sid 로 있는 k 는 오류 대신 경고('기존 승인').
  · strict: 환경변수 BABGAP_DATA33_STRICT=1 또는 --strict → HIGH 뿐 아니라 MED 도 오류.

사용(단독 실행):
  python3 data33_type_clip_guard.py --recipes-web PATH [--descs PATH] [--meta PATH] [--baseline PATH] [--strict]

validate.py 연결(초안): validate_data33_snippet.txt 참고
"""
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))


def nfc(s):
    return unicodedata.normalize("NFC", str(s or ""))


def squash(s):
    return re.sub(r"\s+", "", nfc(s)).lower()


# ═══════════════════════════════════════════════════════════════════════════
# A. TYPE_SUFFIX_MISMATCH
# ═══════════════════════════════════════════════════════════════════════════
TYPE_CORE = ["덮밥", "비빔밥", "볶음밥", "주먹밥", "김밥", "죽", "국밥", "라면", "우동", "파스타",
             "국수", "찌개", "전골", "탕", "국", "구이", "튀김", "전", "만두", "샌드위치",
             "토스트", "버거", "피자", "샐러드", "파전", "조림", "찜", "볶음", "무침"]
TYPE_EXTRA = ["스파게티", "부침", "지짐", "나물", "물회", "냉채", "겉절이", "장아찌", "피클",
              "스프", "솥밥", "초밥", "필라프", "오므라이스", "떡국", "만둣국", "볶이", "수제비",
              "칼국수", "소면", "냉면", "막국수", "쫄면", "당면", "짬뽕", "핫도그", "와플",
              "팬케이크", "도넛", "머핀", "쿠키", "케이크", "파이", "마카롱", "전병", "빈대떡", "회"]
MULTI_ALL = set(TYPE_CORE) | set(TYPE_EXTRA)
MULTI = sorted([t for t in MULTI_ALL if len(t) >= 2], key=len, reverse=True)
SINGLE = sorted([t for t in MULTI_ALL if len(t) == 1])
SINGLE_EXCL = {
    "국": set("한국 중국 미국 외국 태국 영국 전국 애국 출국 입국 각국 본국 모국 조국 양국 맥국".split()),
    "탕": set("설탕 황설탕 흑설탕 백설탕 냉탕 온탕 목욕탕 탕탕".split()),
    "전": set("완전 사전 이전 안전 가전 뒷전 앞전 제전 행전 맞전 버전 도전 실전 성전 작전 결전 개전 진전 발전 고전 상전 수전 접전 혈전 농전 출전 입전 시전 전전 친전 명전 문전 서전 요전 기전 승전 패전 낙전".split()),
    "죽": set("반죽 죽죽".split()),
    "찜": set("찜찜".split()),
    "회": set("기회 사회 영화 회회 후회 교회 협회 조회".split()),
}
# 재료·부가어 안의 형태 글자 오탐 방지 (토큰 추출 전에 공백으로 마스킹)
A_COMPOUNDS = ["떡국떡", "만두피", "만두소", "김밥김", "라면사리", "라면스프", "부침가루", "튀김가루",
               "피자치즈", "파스타면", "샌드위치용", "설탕", "반죽", "버전", "도전", "국물",
               "국수사리", "소면사리", "당면사리", "우동사리", "어묵국물", "김치국물", "멸치육수",
               "그라탕", "떡만두국", "만두국", "한국인라면", "본죽", "구이집", "피자집", "조림집",
               "찜집", "전집", "분식집", "맛집"]
A_SIMILE = re.compile(r"(만큼|처럼|보다|급|스타일|느낌|대신|풍|아닌|아니라|말고|빼고|없이|없는)")
WORD_RE = re.compile(r"[가-힣A-Za-z0-9]+")

# 계열 동의어(같은 계열 오탐 허용)
FAMILY_GROUPS = [
    {"국", "탕", "전골"},
    {"파스타", "스파게티"},
    {"전", "부침", "지짐", "빈대떡", "전병"},
    {"볶음", "볶이"},
    {"나물", "무침", "겉절이", "생채", "냉채"},
    {"찜", "조림"},
    {"장아찌", "피클"},
    {"물회", "회"},
    {"만두", "만둣국"},
    {"볶음밥", "필라프"},
    {"국", "국밥"},
    {"떡국", "만둣국"},
    {"전", "파전"},
    {"구이", "튀김"} if False else {"구이"},
]
# 형태가 바뀌는 대표 접미사 (요리 종류 자체가 달라짐)
FORM_SHIFT = {
    "덮밥", "비빔밥", "볶음밥", "주먹밥", "김밥", "국밥", "솥밥", "초밥", "죽", "라면", "우동",
    "파스타", "스파게티", "국수", "칼국수", "소면", "냉면", "막국수", "쫄면", "수제비", "당면",
    "찌개", "전골", "만두", "샌드위치", "토스트", "버거", "피자", "핫도그", "샐러드", "파전",
    "튀김", "전", "부침", "오므라이스", "필라프", "떡국", "만둣국", "짬뽕", "케이크", "쿠키",
    "와플", "팬케이크", "도넛", "머핀", "파이", "마카롱", "스프", "물회", "냉채", "장아찌",
    "피클", "조림", "찜", "볶음", "무침", "나물", "회", "구이",
}
TYPE_CAT = {}
for t in ["덮밥", "비빔밥", "볶음밥", "주먹밥", "김밥", "국밥", "솥밥", "초밥", "오므라이스", "필라프"]:
    TYPE_CAT[t] = "밥"
for t in ["라면", "우동", "파스타", "스파게티", "국수", "칼국수", "소면", "냉면", "막국수", "쫄면", "수제비", "당면", "짬뽕"]:
    TYPE_CAT[t] = "면"
for t in ["찌개", "전골", "탕", "국", "스프", "죽", "떡국", "만둣국"]:
    TYPE_CAT[t] = "국물"
for t in ["구이", "튀김", "전", "부침", "지짐", "파전", "빈대떡", "전병"]:
    TYPE_CAT[t] = "구이튀김"
for t in ["만두", "샌드위치", "토스트", "버거", "피자", "핫도그", "와플", "팬케이크", "도넛", "머핀", "쿠키", "케이크", "파이", "마카롱"]:
    TYPE_CAT[t] = "빵"
for t in ["샐러드", "냉채", "물회", "회"]:
    TYPE_CAT[t] = "생채"
for t in ["조림", "찜", "볶음", "무침", "나물", "장아찌", "피클", "볶이", "겉절이"]:
    TYPE_CAT[t] = "반찬"


def _mask_compounds(t):
    for c in sorted(A_COMPOUNDS, key=len, reverse=True):
        t = t.replace(c, " " * len(c))
    return t


def split_title(title):
    """(본문, 해시태그문) 분리 — 공백 없이 붙은 #태그도 분리."""
    t = nfc(title)
    parts = re.split(r"(#\S+)", t)
    main, tags = [], []
    for p in parts:
        (tags if p.startswith("#") else main).append(p)
    return " ".join(main), " ".join(tags)


def _type_spans(seg, is_tag):
    seg = _mask_compounds(seg)
    out = []
    for m in WORD_RE.finditer(seg):
        w, ws, we = m.group(0), m.start(), m.end()
        if re.fullmatch(r"\d+회", w):
            continue
        for tok in MULTI:
            st = w.find(tok)
            while st != -1:
                out.append((tok, ws + st, ws + st + len(tok), is_tag))
                st = w.find(tok, st + 1)
        for tok in SINGLE:
            if w.endswith(tok) and len(w) > len(tok) and w not in SINGLE_EXCL[tok]:
                out.append((tok, we - 1, we, is_tag))
    out.sort(key=lambda x: (-(x[2] - x[1]), x[1]))
    kept = []
    for x in out:
        if any(not (x[2] <= k[1] or x[1] >= k[2]) for k in kept):
            continue
        kept.append(x)
    return kept


def type_spans(text, tags_are_tags=True):
    main, tags = split_title(text)
    if not tags_are_tags:
        return _type_spans(nfc(text), False)
    return _type_spans(main, False) + _type_spans(tags, True)


def type_set(text):
    return set(x[0] for x in type_spans(text))


def _adjacent(name, tok, title_main):
    """'X → X+tok' (이름 바로 뒤에 형태어) 패턴."""
    nn = squash(name)
    tt = squash(title_main)
    return re.search(re.escape(nn) + r"(?:의|은|는|이|가|도|까지|랑|과|와)?\s*" + re.escape(tok), tt) is not None


MENTION_AFTER = re.compile(r"^(?:으로|로도|로|에도|에|에는|랑|과|와|까지|도)\b")
MENTION_NEAR = re.compile(r"(토핑|재료|활용|추천|반찬|간식|술안주|안주|조합|곁들|만들어\s*드|드세요|곁들여)")


def _mention_context(tok, title_main):
    # 형태어 뒤 조사(으로/에도…) 또는 주변에 활용·곁들임 단어 → 부수 언급
    for m in re.finditer(re.escape(tok), title_main):
        after = title_main[m.end(): m.end() + 4]
        before = title_main[max(0, m.start() - 12): m.start()]
        after2 = title_main[m.end(): m.end() + 10]
        if re.match(r"(으로|로도|로|에도|에|에는|랑|과|와|까지)", after):
            return True
        if MENTION_NEAR.search(before) or MENTION_NEAR.search(after2):
            return True
    return False


def _simile_near(tok, title_main):
    for m in re.finditer(re.escape(tok), title_main):
        a = title_main[max(0, m.start() - 6): m.start()]
        b = title_main[m.end(): m.end() + 5]
        if A_SIMILE.search(a) or A_SIMILE.search(b):
            return True
    return False


def classify_a(row):
    """A 후보 판정 → dict or None.
    반환: {severity, extra: [...], detail}"""
    name, title = row["name"], row["title"]
    main, tags = split_title(title)
    nsp = type_spans(name, tags_are_tags=False)
    tsp = type_spans(title)
    nt = set(x[0] for x in nsp)
    tt = set(x[0] for x in tsp if not x[3])
    ht = set(x[0] for x in tsp if x[3])
    extra_main = tt - nt
    extra_tag = (ht - nt) - extra_main
    if not extra_main and not extra_tag:
        return None

    items = []
    for tok in sorted(extra_main | extra_tag,
                      key=lambda t: tuple(x[1] for x in tsp if x[0] == t)[0] if any(x[0] == t for x in tsp) else 0):
        if tok in nfc(name):
            # 이름 문자열 안에 이미 들어 있는 글자(예: 꼬치전김밥의 '전', 전복솥밥의 '전') → 제외
            continue
        tag_only = tok not in extra_main
        adj = (not tag_only) and _adjacent(name, tok, main)
        sim = (not tag_only) and _simile_near(tok, main)
        mention = (not tag_only) and _mention_context(tok, main)
        fam = any(tok in g and (nt & g) for g in FAMILY_GROUPS)
        no_type_name = len(nt) == 0
        ncat = {TYPE_CAT.get(x) for x in nt if TYPE_CAT.get(x)}
        tcat = TYPE_CAT.get(tok)

        if tag_only:
            sev, why = "LOW", f"해시태그에만 '{tok}'"
        elif sim:
            sev, why = "LOW", f"비유·수식 문맥('{tok} 만큼/처럼/보다…')"
        elif adj and tcat and ncat and tcat in ncat:
            sev, why = "MED", f"'{name} → {name} {tok}' 같은 계열 덧붙임"
        elif adj:
            sev, why = "HIGH", f"'{name} → {name} {tok}' 형태 변화(이름 바로 뒤 형태어)"
        elif mention:
            sev, why = "MED", f"부수 언급 문맥('{tok}' 활용·추천·곁들임)"
        elif fam:
            sev, why = "LOW", f"같은 계열 표현('{tok}' ↔ 이름의 계열어)"
        elif no_type_name:
            sev, why = "LOW", f"이름에 형태어 없음 — 제목에 '{tok}' 추가"
        elif tcat and ncat and tcat not in ncat:
            sev, why = "HIGH", f"형태 전환: 이름 {'/'.join(sorted(nt))}({','.join(c for c in ncat if c)}) ↔ 제목 '{tok}'({tcat})"
        elif tcat and ncat:
            sev, why = "MED", f"같은 계열 내 변형: 이름 {'/'.join(sorted(nt))} ↔ 제목 '{tok}'"
        elif nt:
            sev, why = "MED", f"이름에 없는 형태어 '{tok}'"
        else:
            sev, why = "LOW", f"이름에 없는 형태어 '{tok}'"
        items.append({"tok": tok, "severity": sev, "why": why, "tag_only": tag_only, "adj": adj})

    if not items:
        return None
    order = {"HIGH": 0, "MED": 1, "LOW": 2}
    items.sort(key=lambda x: order[x["severity"]])
    top = items[0]["severity"]
    return {"severity": top, "items": items,
            "detail": "; ".join(f"[{i['severity']}] {i['why']}" for i in items)}


# ═══════════════════════════════════════════════════════════════════════════
# B. NO_RECIPE_CLIP
# ═══════════════════════════════════════════════════════════════════════════
B_SIMILE_STRIP = re.compile(
    r"(?:맛집|식당|대박집|노포|호텔|레스토랑|백반집|분식집|시장|길거리)\s*(?:보다|부럽지\s*않|부럽|뺨|급|따라|처럼|수준|스타일|안\s*부럽)")
B_SAMEAK_STRIP = re.compile(r"사\s*먹(?:지\s*마|는\s*것\s*보다|는것보다|으면|을\s*바엔|으러)")

B_TITLE_STRONG = [
    (r"흑백요리사", "흑백요리사", "program"), (r"냉부|냉장고를\s*부탁해|냉장고를부탁해", "냉장고를 부탁해", "program"),
    (r"편스토랑", "편스토랑", "program"), (r"나혼산|나\s*혼자\s*산다", "나 혼자 산다", "program"),
    (r"전지적", "전지적 참견 시점", "program"), (r"알토란", "알토란", "program"),
    (r"수요미식회|한끼줍쇼|놀라운\s*토요일|놀토|아는\s*형님|라디오스타|유퀴즈", "방송 예능", "program"),
    (r"먹방|먹파|mukbang", "먹방", "clip"), (r"asmr", "ASMR", "clip"),
    (r"리뷰|후기|시식|먹어\s*봤|먹어\s*보니|먹어본|먹어보니|내돈내산", "먹어보기·리뷰", "clip"),
    (r"사\s*먹|시켜\s*먹", "사먹·배달", "clip"),
    (r"다녀왔|가\s*봤|가봤|핫플|웨이팅|투어", "맛집 방문", "clip"),
    (r"맛집|노포|대박집", "맛집·식당", "clip"),
    (r"챌린지|도전|대결|\bVS\b|vs\.?\s|비교|랭킹|순위|\bTOP\b|top\s*\d|모음|하이라이트|명장면", "랭킹·대결·모음", "clip"),
    (r"쇼츠\s*클립|쇼츠클립|예능|방송\s*클립|명장면|리액션|반응|드라마|애니|만화|개그|코미디", "예능·방송 클립", "clip"),
    (r"브이로그|vlog|다큐", "브이로그·다큐", "clip"),
    (r"협찬|광고|공구|제품\s*제공|유료광고|파트너스", "광고·협찬·공구", "ad"),
    (r"업소용|업장용|대용량|대량|공장", "업소·대량", "bulk"),
]
B_TITLE_WEAK = [
    (r"꼭\s*한\s*번", "방송 클립 문구 '꼭 한번'", "weak"),
    (r"신메뉴|출시|신상|커버|티저|교과서", "소개·신제품", "weak"),
    (r"일상|브이로그", "일상", "weak"),
]
B_CHANNEL_STRONG = [
    (r"예능내컷|쇼츠클립|딴짓|예능상회|예능|방송|스튜디오|미디어|엔터|뉴스|일보|다큐", "방송·미디어 채널", "ch_broadcast"),
    (r"MBN|KBS|SBS|MBC|JTBC|tvN|채널A|EBS|TV조선|tv-people|tvpp", "방송사 채널", "ch_broadcast"),
    (r"먹방|리뷰|투어|맛집|핫플|브이로그|vlog", "리뷰·먹방·일상 채널", "ch_review"),
    (r"애니|만화|코미디|개그", "예능·코미디 채널", "ch_comedy"),
    (r"공식|브랜드|코스트코|이마트|홈플러스|롯데|노브랜드", "브랜드·마트 채널", "ch_brand"),
]
B_CHANNEL_WEAK = [
    (r"정보|꿀팁|건강|상식|이슈|썰|이야기", "정보·이슈 채널", "ch_weak"),
    (r"[A-Za-z가-힣]+tv\b|TV\b", "TV 이름 채널", "ch_weak"),
    (r"일상", "일상 채널", "ch_weak"),
]
B_RECIPE_HINT = re.compile(
    r"(레시피|만드는|만들기|만들어|황금|초간단|비법|끓이|끓는|볶|굽|구워|조리|해먹|집에서|간단|쉽게|쉬운|방법|how to|recipe|소스|양념|꿀팁|비율)", re.I)


def clip_signals(row):
    title, chan = row["title"] or "", row["channel"] or ""
    t = nfc(title)
    # 비유·권유 문구 제거 후 판정
    t2 = B_SIMILE_STRIP.sub(" ", t)
    t2 = B_SAMEAK_STRIP.sub(" ", t2)
    hits = []
    for rx, lab, kind in B_TITLE_STRONG:
        if re.search(rx, t2, re.I):
            hits.append({"where": "title", "label": lab, "kind": kind})
    for rx, lab, kind in B_TITLE_WEAK:
        if re.search(rx, t2, re.I):
            hits.append({"where": "title", "label": lab, "kind": kind})
    for rx, lab, kind in B_CHANNEL_STRONG:
        if re.search(rx, chan, re.I):
            hits.append({"where": "channel", "label": lab, "kind": kind})
    for rx, lab, kind in B_CHANNEL_WEAK:
        if re.search(rx, chan, re.I):
            hits.append({"where": "channel", "label": lab, "kind": kind})
    return hits


# ═══════════════════════════════════════════════════════════════════════════
# C. 설명란 레시피 텍스트 신호
# ═══════════════════════════════════════════════════════════════════════════
AMT_RE = re.compile(
    r"(?<![0-9A-Za-z])(\d+(?:\.\d+)?)\s*(?:g|kg|ml|mL|L|큰술|작은술|스푼|컵|개|알|쪽|장|대|줄|꼬집|줌|모|봉지|봉|마리|포기|팩|단|토막|조각|방울|송이|공기|T|t)(?![A-Za-z])")
NUM_LINE = re.compile(r"(?m)^\s*(?:\d{1,2}\s*[.)．]|[①②③④⑤⑥⑦⑧⑨⑩]|[1-9]️⃣)")
ACT_RE = re.compile(r"(볶|끓|넣|썰|섞|굽|구워|튀|데치|무치|비비|조리|만들|올리|뿌리|찌|삶|담|붓|졸|절이|버무|재워|간하)")
KW_RE = re.compile(r"(재료|양념|레시피|조리|만드는\s*법|만드는법|순서|비율|분량|준비물|소스)")


def recipe_signals(desc):
    d = nfc(desc)
    amt = len(AMT_RE.findall(d))
    steps = len(NUM_LINE.findall(d))
    act = len(ACT_RE.findall(d))
    kw = bool(KW_RE.search(d))
    has_recipe = (amt >= 1) or (steps >= 2) or (kw and act >= 3)
    return {"amt": amt, "steps": steps, "act": act, "kw": kw, "has_recipe": has_recipe}


# ═══════════════════════════════════════════════════════════════════════════
# D. MISSING_CORE_WORD
# ═══════════════════════════════════════════════════════════════════════════
# 이름에서 형태어·수식어를 빼고 남은 '핵심 어근'을 뽑는다.
MODIFIERS = sorted(set("""
매운 매콤 매콤달콤 간단 초간단 바삭 쫄깃 촉촉 부드러운 고소 달콤 새콤 담백 얼큰 시원 든든 가성비
옛날 정통 홈메이드 수제 우리집 집밥 한끼 쉬운 황금 최고 인기 진한 칼칼 깔끔 아삭 탱글 속편한
든든한 매콤한 달달 짭짤 노릇 고급 특제 비법 일품 대왕 미니 왕 찐 꿀맛 밥도둑 도시락 야식 술안주
안주 간식 아침 점심 저녁 브런치 반찬 밑반찬 별미 제철 명절 손님초대 초대 홈파티 캠핑 자취 자취생
1인분 혼밥 한그릇 뚝딱 후다닥 초스피드 간편 쉽게 실패없는 실패없이 누구나 5분 10분 15분 20분
30분 1분 3분 매콤한 고소한 달콤한 새콤한 얼큰한 시원한 진한 매운맛 순한 맛있는 맛있게 최애
인생 찐득 꾸덕 크리미 매콤달콤 토핑 가득 듬뿍 푸짐 든든하게 간단하게 쉽고 빠르게
""".split()), key=len, reverse=True)
# 이름에 남는 조리·재료 일반어(핵심어로 쓰면 오탐이 큰 것)
CORE_STOP = set("""
가득 넣은 넣고 만든 만들기 레시피 클래식 기본 간단식단 저녁상 차림 상 한상 세트 정식 코스
""".split())

SYN_GROUPS = [
    {"계란", "달걀", "에그", "알"}, {"돼지고기", "돼지", "제육", "삼겹살", "목살", "앞다리", "뒷다리",
                                 "등갈비", "항정살", "대패", "오겹살"},
    {"소고기", "쇠고기", "소", "차돌", "불고기", "소갈비", "한우", "양지", "사태", "우둔"},
    {"닭", "닭고기", "치킨", "계"}, {"무", "무우"}, {"김치", "묵은지", "신김치", "배추김치", "총각김치"},
    {"대파", "파"}, {"쪽파", "실파", "파"}, {"애호박", "호박"}, {"표고버섯", "표고"},
    {"새송이버섯", "새송이"}, {"팽이버섯", "팽이"}, {"느타리버섯", "느타리"}, {"버섯", "표고", "새송이", "팽이", "느타리", "양송이", "만가닥"},
    {"순두부", "두부"}, {"참치", "참치캔"}, {"멸치", "잔멸치"}, {"오징어", "한치"}, {"낙지", "주꾸미", "쭈꾸미"},
    {"조개", "바지락", "홍합", "꼬막", "가리비", "모시조개", "동죽"}, {"꽃게", "게", "대게"},
    {"숙주", "숙주나물"}, {"알배추", "알배기", "배추"}, {"브로콜리", "브로컬리"}, {"치즈", "모차렐라", "모짜렐라"},
    {"햄", "스팸", "리챔"}, {"소시지", "소세지", "비엔나", "후랑크", "프랑크"}, {"고추", "청양고추", "꽈리고추", "고춧가루"},
    {"청양고추", "청양"}, {"꽈리고추", "꽈리"}, {"떡", "가래떡", "떡국떡", "떡볶이떡"},
    {"동태", "명태"}, {"조기", "굴비"}, {"닭가슴살", "닭가슴"}, {"닭다리살", "닭다리"},
    {"삼겹살", "대패", "오겹살"}, {"차돌박이", "차돌"}, {"등갈비", "갈비"}, {"돼지갈비", "등갈비", "갈비"},
    {"국수", "면", "소면", "칼국수"}, {"파스타", "스파게티"}, {"쌀밥", "밥"}, {"고구마", "고구마"}, {"감자", "감자"},
    {"양파", "양파"}, {"마늘", "다진마늘", "간마늘"}, {"생강", "간생강"}, {"당근", "당근"}, {"양배추", "양배추", "캐베츠"},
    {"연어", "연어"}, {"고등어", "고등어"}, {"갈치", "갈치"}, {"꽁치", "꽁치"}, {"아귀", "아귀"}, {"장어", "장어"},
    {"전복", "전복"}, {"굴", "굴"}, {"두부", "두부"}, {"유부", "유부"}, {"새우", "새우"}, {"문어", "문어"},
    {"시금치", "시금치"}, {"미역", "미역"}, {"다시마", "다시마"}, {"상추", "상추"}, {"깻잎", "깻잎"},
    {"오이", "오이"}, {"부추", "부추"}, {"콩나물", "콩나물"}, {"토마토", "토마토"}, {"베이컨", "베이컨"},
    {"떡볶이", "떡볶이"}, {"만두", "만두"}, {"라면", "라면"}, {"우동", "우동"}, {"카레", "카레"},
    {"짜장", "짜장", "자장"}, {"짬뽕", "짬뽕"}, {"탕수육", "탕수육"}, {"마라", "마라"}, {"쌀", "쌀", "밥"},
    {"밀가루", "밀가루", "박력분", "강력분", "부침가루"}, {"당면", "당면"}, {"어묵", "어묵", "오뎅"},
    {"떡국", "떡국", "떡만두국"}, {"비빔밥", "비빔밥"}, {"보리", "보리"}, {"흑미", "흑미"}, {"현미", "현미"},
    {"녹두", "녹두", "빈대떡"}, {"팥", "팥", "단팥"}, {"인절미", "인절미"}, {"콩", "콩", "서리태", "검은콩"},
    {"호두", "호두"}, {"아몬드", "아몬드"}, {"바나나", "바나나"}, {"딸기", "딸기"}, {"망고", "망고"},
    {"수박", "수박"}, {"귤", "귤", "오렌지"}, {"사과", "사과"}, {"레몬", "레몬"}, {"블루베리", "블루베리"},
    {"초코", "초코", "초콜릿"}, {"커피", "커피"}, {"녹차", "녹차", "말차"}, {"우유", "우유"}, {"두유", "두유"},
    {"요거트", "요거트", "그릭요거트"}, {"생크림", "생크림", "휘핑"}, {"크림치즈", "크림치즈"},
    {"버터", "버터"}, {"꿀", "꿀"}, {"잣", "잣"}, {"대추", "대추"}, {"밤", "밤"}, {"은행", "은행"},
    {"오징어채", "진미채"}, {"북어채", "황태채", "북어"}, {"모시조개", "백합"}, {"깐쇼새우", "깐쇼", "새우"},
    {"브로콜리", "브로컬리"}, {"양송이", "양송이버섯"}, {"마늘종", "마늘쫑"}, {"소시지", "소세지", "쏘세지"},
    {"돈가스", "돈까스"}, {"카스테라", "카스텔라"}, {"아귀", "아구"}, {"수프", "스프"},
    {"메밀", "메밀면"}, {"데리야끼", "데리야키"}, {"찹스테이크", "찹스테끼"}, {"엽기떡볶이", "엽떡", "엽기떡"},
    {"야채", "채소"}, {"무김치", "무절임"},
]


def _spell_norm(s):
    """표기 변이 정규화(매칭용)."""
    s = nfc(s)
    for a, b in (("까스", "가스"), ("수프", "스프"), ("카스텔라", "카스테라"), ("브로컬리", "브로콜리"),
                 ("아구", "아귀"), ("마늘쫑", "마늘종"), ("쏘세지", "소시지"), ("소세지", "소시지"),
                 ("까르보", "카르보"), ("데리야키", "데리야끼"), ("무수비", "무스비")):
        s = s.replace(a, b)
    return s


def _subs(c, minlen=2):
    out = set()
    base = {c} | _syns(c)
    if len(squash(_spell_norm(c))) <= 1:
        minlen = 1
    for s in base:
        s2 = squash(_spell_norm(s))
        if len(s2) < minlen:
            continue
        for L in range(len(s2), minlen - 1, -1):
            for i in range(0, len(s2) - L + 1):
                out.add(s2[i:i + L])
    return out


def _syns(term):
    t = squash(term)
    out = {t}
    for g in SYN_GROUPS:
        gg = {squash(x) for x in g}
        if t in gg:
            out |= gg
    return out


def core_terms(name):
    """요리명에서 형태어·수식어를 뺀 핵심 어근 목록."""
    s = nfc(name)
    # 형태어 제거(긴 토큰부터, 단일 글자 토큰은 어절 끝에서만)
    spans = _type_spans(s, False)
    chars = list(s)
    for tok, st, en, _ in spans:
        for i in range(st, en):
            chars[i] = " "
    s2 = "".join(chars)
    toks = [w for w in re.split(r"[\s/,·+]+", s2) if w]
    out = []
    for w in toks:
        w = w.strip("()[]{}'\"")
        if not w:
            continue
        if w in MODIFIERS or w in CORE_STOP:
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?(?:분|인분|개|g|ml)?", w):
            continue
        out.append(w)
    return out


def core_presence(row):
    """핵심 어근이 (제목, 설명란) 에 나타나는지 — 어근의 2자+ 부분문자열·동의어까지 인정."""
    title_n = squash(_spell_norm(row["title"]))
    desc_n = squash(_spell_norm(row.get("desc") or ""))
    name_n = squash(_spell_norm(row["name"]))
    cands = []
    for c in core_terms(row["name"]):
        cands.append(c)
    for m in (row.get("main") or []) + (row.get("ing") or []):
        ms = squash(_spell_norm(m))
        if ms and len(ms) >= 2 and ms in name_n and ms not in [squash(x) for x in cands]:
            cands.append(m)
    # 너무 긴 복합어는 main/ing 로 쪼개진 경우 그대로 두고, 부분문자열 매칭으로 흡수
    if not cands:
        cands = [row["name"]]
    res = []
    for c in cands:
        ss = _subs(c)
        in_t = any(x in title_n for x in ss)
        in_d = any(x in desc_n for x in ss)
        res.append({"core": c, "in_title": in_t, "in_desc": in_d})
    return res


# ═══════════════════════════════════════════════════════════════════════════
# E. RESIDUAL_VARIANT_OR_NONHOME  (data31/data32 통과 후 잔여 신호)
# ═══════════════════════════════════════════════════════════════════════════
E_TITLE = [
    (r"업소용|업장용|대량\s*조리|대량\s*생산|대용량|공장|프랜차이즈|창업|납품|도매|벌크|식당용|판매용", "업소·대용량", "HIGH", "nonhome"),
    (r"(?:10|20|30|50|100)\s*인분|하루\s*\d+\s*(?:그릇|인분|판|박스)|\d{2,}\s*년\s*(?:전통|노포|달인)", "대량·전통", "HIGH", "nonhome"),
    (r"당뇨|인슐린|저속노화|간헐적|단식|고단백|단백질|헬스|근육|벌크업|클린식|저탄수|저지방|저염|저당|혈당|다이어트|저칼로리|무설탕|알룰로스|제로|키토|비건|채식|글루텐|노밀가루|밀가루", "식단·건강 변형", "MED", "health"),
    (r"밥솥|에어프라이어|전자레인지|전자렌지|오븐|튀기지\s*않고|기름\s*없이|기름없이|불\s*없이|불없이", "조리기기·방식 변형", "MED", "device"),
    (r"대신|대체|활용|응용|변형|버전|리메이크|재해석|퓨전|업그레이드|꿀조합|섞어|말아|얹어", "대체·퓨전·조합", "MED", "variant"),
    (r"내돈내산|협찬|광고|공구|제품\s*제공|파트너스|쿠팡|구매\s*링크|구매링크", "광고·제휴", "MED", "ad"),
    (r"식당|가게|사장님|호텔식|레스토랑|파인다이닝|한정식|코스요리|뷔페|무한리필|리필|노포|백반집|술집|포차|분식집|중식당|와인바|양식집", "외식·업소 스타일 표현", "LOW", "style"),
    (r"1위|최고|인생|극찬|대박|화제|역대급|역대|미쳤다|난리|줄서는", "화제·홍보 문구", "LOW", "hype"),
]
E_DESC = [
    (r"업소용|업장용|식당용|대량\s*조리|대용량|공장|납품", "설명란 업소·대용량", "HIGH", "nonhome"),
    (r"당뇨|인슐린|저속노화|간헐적\s*단식|고단백|헬스|근육|벌크업|클린식|저탄수|키토|비건|채식|글루텐프리|알룰로스|무설탕|저당|혈당", "설명란 식단·건강 변형", "MED", "health"),
    (r"대신\s*[가-힣]{2,}|대체[해하]|응용|활용한|변형|리메이크|퓨전", "설명란 대체·변형", "MED", "variant"),
    (r"협찬|광고|공구|제품\s*제공|파트너스|쿠팡파트너스", "설명란 광고·제휴", "MED", "ad"),
]


def residual_signals(row):
    title, desc, name = row["title"] or "", row.get("desc") or "", row["name"] or ""
    name_n = squash(name)
    hits = []
    for rx, lab, sev, kind in E_TITLE:
        for m in re.finditer(rx, title, re.I):
            w = m.group(0)
            if kind in ("health", "device", "variant") and squash(w) in name_n:
                continue  # 이름 자체에 들어 있는 표현은 잔여 신호 아님
            hits.append({"where": "title", "label": lab, "word": w, "severity": sev, "kind": kind})
            break
    if desc:
        for rx, lab, sev, kind in E_DESC:
            m = re.search(rx, desc, re.I)
            if m:
                hits.append({"where": "desc", "label": lab, "word": m.group(0),
                             "severity": (sev if sev == "HIGH" else "LOW"), "kind": kind})
    return hits

# ═══════════════════════════════════════════════════════════════════════════
# data33 guard interface
# ═══════════════════════════════════════════════════════════════════════════
import argparse

# 2026-12-26 수동 검토 반영(사람이 오탐/동의어로 확인한 A·D 판정) — audit-work/a_overrides.json·d_overrides.json
A_OVERRIDES = {
    "dalkdoritang": ("LOW", "닭도리탕=닭볶음탕 같은 음식(동의어)"),
    "haembeogeo": ("MED", "햄버거 세트 준비 제목(감자튀김은 곁들임)"),
    "jeyukdeopbap": ("LOW", "제목에 제육덮밥(이름) 포함 — '제육볶음 달인'은 수식어"),
    "caesar-salad-yt": ("LOW", "백종원 쿡킹로그 특별방송 멀티 메뉴(시저샐러드 포함)"),
    "ganjangmujorim": ("LOW", "'40년 어묵탕 이모님'은 채널 인물 수식 — 무조림이 본체"),
    "chonggakgimchibokeum": ("MED", "지짐↔볶음 유사 조리법"),
    "jeonbok-sotbap-yt": ("LOW", "'전복죽 3배 농축'은 비유 — 본체는 전복솥밥"),
    "bibimmandu": ("MED", "비빔만두에 곁들이는 양배추무침 언급"),
    "haruhankki-bansuk-gyeryanjang-yt": ("MED", "계란장=계란장조림 같은 음식(표기 차이)"),
    "gimchigukbap": ("MED", "제목에 김치국밥(이름) 포함 — 갱시기죽은 별칭"),
    "kapeureje": ("LOW", "카프레제는 샐러드 계열(동의어적 표현)"),
    "yakgochujangbokeum": ("MED", "약고추장의 활용 예시(김밥) 언급"),
    "sagolramyeon": ("LOW", "사골곰탕+라면 조합 = 사골라면(같은 음식)"),
    "gyeranbapjeon": ("LOW", "'볶음밥 지겨울 때' 맥락 언급 — 본체 계란밥전"),
    "buchuyangpamuchim": ("LOW", "구이부채살=곁들인 고기 재료명"),
    "ggorigomtang": ("MED", "꼬리찜&곰탕 — 영상이 두 요리 모두 다룸"),
    "kkwarigochuhaembokeum": ("MED", "제목에 다른 요리(소고기미역국) 병기"),
    "cheonggukjang-yt": ("MED", "청국장↔청국장찌개 — 같은 장·찌개 계열"),
    "odeng": ("MED", "오뎅↔오뎅탕 — 어묵 탕 계열"),
    "padal": ("MED", "파닭↔파닭전 — 같은 재료의 전 변형"),
    "haetyangpabokeum": ("HIGH", "양파볶음 덮밥 — 볶음→덮밥 형태 변화(유지)"),
}
D_OVERRIDES = {
    "roltoseuteu": ("LOW", "'돌돌 말아보세요' — 롤 토스트(같은 음식)"),
    "gilgeoritteokboki": ("LOW", "'길거리'는 수식어 — 떡볶이 레시피와 같은 음식"),
    "naengmyeonmugimchi": ("LOW", "냉면무절임=냉면무김치(표기 차이)"),
    "kaosoi": ("LOW", "제목 영문 표기 khao soi — 같은 음식"),
}

STRICT_ENV = "BABGAP_DATA33_STRICT"
DEFAULT_BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data33_baseline.json")
SEV_RANK = {"HIGH": 0, "MED": 1, "LOW": 2}


def _b_eval(title, channel, has_recipe):
    """has_recipe: True/False/None(설명란 미확인) — None이면 약한 신호는 LOW로만."""
    sig = clip_signals({"title": title, "channel": channel})
    if not sig:
        return None, ""
    kinds = {s["kind"] for s in sig}
    recipe_hint = bool(B_RECIPE_HINT.search(title or ""))
    bsev = None
    if has_recipe is None:
        # 설명란 미확인 모드: 레시피 유무를 볼 수 없으므로 B는 MED 상한(오류로 올리지 않음)
        if "clip" in kinds or "bulk" in kinds or (kinds & {"ch_broadcast", "ch_review", "ch_comedy", "ch_brand"}) or "ad" in kinds:
            bsev = "MED"
        else:
            bsev = "LOW"
    elif not has_recipe:
        if "clip" in kinds or "bulk" in kinds or (kinds & {"ch_broadcast", "ch_review", "ch_comedy", "ch_brand"}):
            bsev = "HIGH"
        elif "ad" in kinds or "program" in kinds or "weak" in kinds or "ch_weak" in kinds:
            bsev = "MED"
    else:
        if "clip" in kinds or "ad" in kinds or "bulk" in kinds:
            bsev = "MED"
        elif "program" in kinds:
            bsev = "LOW"
        elif "weak" in kinds:
            bsev = None
        elif kinds & {"ch_broadcast", "ch_review", "ch_comedy", "ch_brand"}:
            bsev = "LOW"
    detail = "; ".join(f"{s['where']}:{s['label']}({s['kind']})" for s in sig)
    if has_recipe:
        detail += " · 설명란에 레시피 텍스트 있음"
    return bsev, detail


def evaluate_dish(k, name, title, channel, desc=None, main=None, ing=None, desc_state=None, skip_e=False):
    """한 요리 평가 → list[{pattern, severity, detail}]"""
    row = {"k": k, "name": name or "", "title": title or "", "channel": channel or "",
           "desc": desc or "", "main": main or [], "ing": ing or []}
    out = []
    a = classify_a(row)
    if a:
        sev, det = a["severity"], a["detail"]
        if k in A_OVERRIDES:
            sev, why = A_OVERRIDES[k]
            det = f"[검토] {why} (원판정: {det})"
        out.append({"pattern": "A_TYPE_SUFFIX", "severity": sev, "detail": det})
    has_recipe = None
    if desc is not None:
        has_recipe = recipe_signals(desc)["has_recipe"]
    bsev, bdetail = _b_eval(title, channel, has_recipe)
    if bsev and bsev != "LOW":
        out.append({"pattern": "B_NO_RECIPE_CLIP", "severity": bsev, "detail": bdetail})
    if desc is not None:
        ds = desc_state
        if ds is None:
            ds = "HAS_DESC" if (desc or "").strip() else "EMPTY_DESC"
        if ds == "EMPTY_DESC":
            out.append({"pattern": "C_NO_DESC_RECIPE:EMPTY_DESC", "severity": "HIGH", "detail": "설명란 비어 있음(실측)"})
        elif ds == "HAS_DESC" and not has_recipe:
            out.append({"pattern": "C_NO_DESC_RECIPE:NO_RECIPE_TEXT", "severity": "MED",
                        "detail": f"설명란 {len(desc)}자, 계량·단계 단서 없음"})
        cp = core_presence(row)
        if cp and all(not c["in_title"] and not c["in_desc"] for c in cp):
            dsev, ddet = ("HIGH" if ds != "UNVERIFIED_DESC" else "MED"), "핵심어 " + ",".join(c["core"] for c in cp) + " 제목·설명란 모두 없음"
            if k in D_OVERRIDES:
                dsev, why = D_OVERRIDES[k]
                ddet = f"[검토] {why} (원판정: {ddet})"
            out.append({"pattern": "D_MISSING_CORE_WORD", "severity": dsev, "detail": ddet})
    if not skip_e:
        e = residual_signals(row)
        if e:
            e.sort(key=lambda x: SEV_RANK[x["severity"]])
            top = e[0]["severity"]
            detail = "; ".join(f"{x['where']}:{x['label']}('{x['word']}')" for x in e)
            out.append({"pattern": "E_RESIDUAL_VARIANT_OR_NONHOME", "severity": top, "detail": detail})
    return out


def load_baseline(path=None):
    p = path or DEFAULT_BASELINE
    if p and os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        return d.get("items") or d
    return {}


def load_baseline_doc(path=None):
    p = path or DEFAULT_BASELINE
    if p and os.path.exists(p):
        return json.load(open(p, encoding="utf-8"))
    return {}


def check(shorts_items, names, descs=None, meta=None, desc_states=None, baseline_path=None,
          compat_approved=None, skip_e_keys=None, strict=None):
    """shorts_items: shorts.json['items'] / names: {k: 요리명}
    descs: {sid|k: 설명란 원문} (선택 — 없으면 C/D 규칙 건너뜀)
    desc_states: {sid|k: 'EMPTY_DESC'} — 설명란 없음이 이미 실측 확인된 것(선택)
    meta: {k: {'main':[...], 'ing':[...]}} (선택 — D 정확도↑)
    compat_approved: {k: sid} — data31 approved / data32 APPROVED(기존 가드 승인 존중)
    strict: None → 환경변수 BABGAP_DATA33_STRICT
    반환: (errors, warnings, stats) — errors 가 비어 있어야 배포 가능."""
    doc = load_baseline_doc(baseline_path)
    baseline = doc.get("items") or {}
    compat = compat_approved or {}
    if skip_e_keys is None:
        skip_e_keys = set(doc.get("skip_e_keys") or [])
    if strict is None:
        strict = os.environ.get(STRICT_ENV, "0") == "1"
    errors, warnings = [], []
    st = {"dishes": 0, "high": 0, "med": 0, "low": 0, "baseline": 0, "compat": 0, "new_high": 0, "new_med": 0}
    for k, v in (shorts_items or {}).items():
        v = v or {}
        sid = v.get("sid") or ""
        name = names.get(k) or k
        title = v.get("title") or ""
        channel = v.get("channel") or ""
        desc = None
        if descs is not None:
            if sid in descs:
                desc = descs[sid]
            elif k in descs:
                desc = descs[k]
            # 미확인(캐시 없음)이면 desc None → C/D 건너뜀
        ds = None
        if desc_states is not None:
            ds = desc_states.get(sid) or desc_states.get(k)
        m = (meta or {}).get(k) or {}
        st["dishes"] += 1
        finds = evaluate_dish(k, name, title, channel, desc=desc, main=m.get("main"), ing=m.get("ing"),
                              desc_state=ds, skip_e=(bool(skip_e_keys) and k in skip_e_keys))
        if not finds:
            continue
        top = min(SEV_RANK[f["severity"]] for f in finds)
        if top == 0:
            st["high"] += 1
        elif top == 1:
            st["med"] += 1
        else:
            st["low"] += 1
        bl = baseline.get(k)
        bl_match = bool(bl and bl.get("sid") == sid)
        cm_match = bool(compat.get(k) and compat.get(k) == sid)
        detail_txt = " | ".join(f"[{f['severity']}]{f['pattern']} {f['detail'][:90]}"
                                for f in finds if f["severity"] in ("HIGH", "MED"))
        if bl_match:
            st["baseline"] += 1
            if strict and top <= 1:
                errors.append(f"[data33 보류] {k}({name}) {sid} — {detail_txt}")
            elif top <= 1:
                warnings.append(f"[기준선·검토대상] {k}({name}) {sid} — {detail_txt}")
            continue
        if cm_match:
            st["compat"] += 1
            warnings.append(f"[기존 가드 승인] {k}({name}) {sid} — {detail_txt}")
            continue
        if top == 0:
            st["new_high"] += 1
            errors.append(f"[data33 신규 HIGH] {k}({name}) sid={sid} 제목='{title[:50]}' — {detail_txt}")
        elif top == 1:
            st["new_med"] += 1
            if strict:
                errors.append(f"[data33 신규 MED] {k}({name}) sid={sid} 제목='{title[:50]}' — {detail_txt}")
            else:
                warnings.append(f"[data33 신규 MED] {k}({name}) sid={sid} — {detail_txt}")
    for k, bl in baseline.items():
        cur = (shorts_items.get(k) or {}).get("sid")
        if not cur:
            warnings.append(f"기준선에만 있음(노출 아님 → 정리): {k}")
        elif cur != bl.get("sid"):
            warnings.append(f"기준선 sid 불일치(영상 교체됨 → 재검사 대상): {k}")
    return errors, warnings, st


def _selftest():
    names = {"galchijorim": "갈치조림", "abokadodeopbap": "아보카도덮밥"}
    items = {
        "galchijorim": {"sid": "TEST_GALCHI", "title": "꼭 한번 먹어 보고 싶은 최강록의 갈치조림 덮밥 #냉장고를부탁해", "channel": "예능내컷"},
        "abokadodeopbap": {"sid": "TEST_AVO", "title": "오늘도 간단하게 든든하게! 아보카도 덮밥", "channel": "신마미"},
    }
    e, w, st = check(items, names, descs=None, baseline_path="/nonexistent.json")
    print("[selftest] errors", len(e), "stats", st)
    assert len(e) == 1 and "galchijorim" in e[0], e
    print("  OK — 갈치조림 덮밥/예능내컷 → HIGH 검출, 아보카도덮밥 → 통과")


def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipes-web", default=None)
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--descs", default=None)
    ap.add_argument("--meta", default=None)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        _selftest()
        return
    rw = a.recipes_web or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "recipes-web")
    sh = json.load(open(os.path.join(rw, "data", "shorts.json"), encoding="utf-8"))["items"]
    cat = json.load(open(os.path.join(rw, "data", "catalog.json"), encoding="utf-8"))["items"]
    names = {x["k"]: x.get("name") for x in cat}
    descs = json.load(open(a.descs, encoding="utf-8")) if a.descs else None
    meta = json.load(open(a.meta, encoding="utf-8")) if a.meta else None
    errors, warnings, st = check(sh, names, descs=descs, meta=meta, baseline_path=a.baseline,
                                 strict=(True if a.strict else None))
    print(f"[data33] 노출 {st['dishes']}종 · HIGH {st['high']} · MED {st['med']} · LOW {st['low']} · 기준선 {st['baseline']} · 기존승인 {st['compat']} · 신규HIGH {st['new_high']} · 신규MED {st['new_med']}")
    for w in warnings[:20]:
        print("  [경고]", w[:220])
    for e in errors[:20]:
        print("  [오류]", e[:220])
    print("오류", len(errors), "건")
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    _main()
