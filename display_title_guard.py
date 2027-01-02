# -*- coding: utf-8 -*-
"""v89.65 — display_titles.json 전수 검사 (자체 display_title 가드).

노출 전체요리 1,251종(편의점 레시피 제외)의 화면 표시 제목(data/display_titles.json)이
① 빠짐없이 있는지 ② 편의점 레시피가 섞이지 않았는지 ③ 길이(10~24자)·중복·빈값이 없는지
④ 금지어(배달비·가짜 별점/리뷰/할인/순위·과장어)가 없는지 ⑤ 원본 name 핵심어를 포함하는지
⑥ 제목에 쓴 재료가 그 요리 재료·조리법에 실제로 있는지(미포함 재료 0)
⑦ 묘사어(매콤·바삭·촉촉·시원 등)가 실제 조리법 근거를 갖는지
를 전수 확인한다. 오류가 하나라도 있으면 종료코드 1.

사용: python3 display_title_guard.py
"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

BANNED = ["배달비", "배달", "식당 가격", "식당 비교", "가격", "별점", "리뷰", "할인", "1위", "순위",
          "인생", "마약", "미친", "최고", "끝판왕", "죽여", "환상", "폭탄", "로또", "존맛", "JMT",
          "핵맛", "미쳤", "역대급", "역대", "미슐랭", "베스트", "추천", "강추", "명물", "노포",
          "원조", "정통", "본격", "무조건", "누구나", "완벽", "신메뉴", "신상", "특가", "세일",
          "쿠폰", "무료"]

SYN = [
    ("달걀", "계란"), ("계란", "달걀"), ("쇠고기", "소고기"), ("소고기", "쇠고기"),
    ("돼지고기", "돼지"), ("오뎅", "어묵"), ("어묵", "오뎅"),
    ("새송이버섯", "새송이"), ("새송이", "새송이버섯"), ("팽이버섯", "팽이"), ("표고버섯", "표고"),
    ("청양고추", "청양"), ("쪽파", "대파"), ("대파", "쪽파"), ("애호박", "호박"),
    ("모짜렐라치즈", "치즈"), ("모짜렐라 치즈", "치즈"), ("스트링치즈", "치즈"), ("피자치즈", "치즈"),
    ("체다치즈", "치즈"), ("크림치즈", "치즈"), ("마스카포네치즈", "치즈"),
    ("그릭요거트", "요거트"), ("생크림", "크림"), ("사워크림", "크림"),
    ("앞다리살", "돼지고기"), ("삼겹살", "돼지고기"), ("대패삼겹살", "삼겹살"),
    ("우삼겹", "소고기"), ("차돌박이", "소고기"), ("부채살", "소고기"), ("양지머리", "양지"),
    ("닭다리살", "닭고기"), ("닭가슴살", "닭고기"), ("불고기용소고기", "불고기"),
    ("비엔나소시지", "소시지"), ("비엔나소세지", "소시지"), ("비엔나 소세지", "소시지"),
    ("사각어묵", "어묵"), ("꽁치통조림", "꽁치"), ("참치캔", "참치"), ("참치 캔", "참치"),
    ("백태", "콩"), ("콩비지", "비지"), ("두부", "순두부"), ("순두부", "두부"),
    ("연두부", "두부"), ("만두피", "만두"), ("떡국떡", "떡"), ("떡볶이떡", "떡"), ("밀떡", "떡"),
    ("메밀국수", "메밀"), ("칼국수면", "칼국수"), ("미림", "맛술"), ("알룰로스", "올리고당"),
    ("올리고당", "알룰로스"), ("들깨가루", "들깨"), ("흑임자", "깨"), ("통깨", "깨"), ("깨소금", "깨"),
    ("참깨", "깨"), ("김칫국물", "김치"), ("묵은지", "김치"), ("쌈장", "된장"), ("막장", "된장"),
    ("고춧가루", "고추"), ("고추장", "고추"), ("청양고추", "고추"), ("풋고추", "고추"),
    ("홍고추", "고추"), ("꽈리고추", "고추"), ("페퍼론치노", "고추"), ("페페론치노", "고추"),
    ("레몬즙", "레몬"), ("레몬", "레몬즙"), ("생강청", "생강"), ("매실청", "매실"),
    ("천일염", "소금"), ("굵은소금", "소금"), ("맛소금", "소금"), ("꽃소금", "소금"),
    ("국간장", "간장"), ("진간장", "간장"), ("양조간장", "간장"), ("어간장", "간장"), ("맛간장", "간장"),
    ("멸치액젓", "액젓"), ("새우젓", "젓갈"), ("까나리액젓", "액젓"), ("참치액", "액젓"),
    ("코인육수", "육수"), ("사골육수", "육수"), ("멸치육수", "육수"), ("닭육수", "육수"),
    ("해물", "해산물"), ("해산물", "해물"), ("돼지 등뼈", "등뼈"), ("등갈비", "등뼈"),
    ("아롱사태", "소고기"),
]

DESC_RULES = {
    "매콤": r"고추|고춧가루|고추장|청양|매운|마라|매콤|얼큰|칼칼|페퍼|페페론치노|스리라차|두반장|라면|불닭|떡볶이",
    "매운": r"고추|고춧가루|고추장|청양|매운|마라|매콤|얼큰|칼칼|페퍼|페페론치노|스리라차|두반장|불닭",
    "얼큰": r"고추|고춧가루|고추장|청양|매운|매콤|얼큰|칼칼|페퍼|페페론치노|스리라차|두반장|불닭|김치",
    "칼칼": r"고추|고춧가루|고추장|청양|매운|매콤|얼큰|칼칼|페퍼|페페론치노|스리라차|두반장|불닭|김치|새우젓",
    "얼얼": r"마라|산초|마라탕소스|마라샹궈|화자오",
    "달콤": r"설탕|올리고당|물엿|꿀|조청|알룰로스|맛탕|달콤|단맛|딸기잼|케첩|연유",
    "달달": r"설탕|올리고당|물엿|꿀|조청|알룰로스|맛탕|달콤|단맛|딸기잼|케첩",
    "새콤": r"식초|레몬|라임|유자|매실|샤워|사워|새콤|동치미|피클|청주|미림|맛술|와사비|겨자",
    "상큼": r"식초|레몬|라임|유자|매실|샤워|사워|상큼|동치미|피클",
    "고소": r"참기름|들기름|통깨|깨소금|깨|버터|치즈|아몬드|땅콩|호박씨|흑임자|콩|두부|비지|들깨|견과|고소|참치|계란|달걀|닭|만두|전분|가루|밀가루|빵",
    "바삭": r"튀김|튀겨|빵가루|전분|부침|전\b|구이|구워|굽|에어프라이어|바삭|노릇|크래커|만두피|또띠아|식빵|밀떡",
    "겉바속촉": r"튀김|튀겨|빵가루",
    "촉촉": r"찜|스팀|버터|생크림|우유|촉촉|무수분|수분|계란|달걀",
    "부드러운": r"순두부|연두부|두부|크림|우유|생크림|안심|등심|아롱사태|감자|찜|삶|부드러|치즈|버터|닭다리|닭가슴살|계란|달걀|오믈렛|아보카도|연어",
    "보들보들": r"계란|달걀|순두부|연두부|아보카도|치즈|크림",
    "포슬포슬": r"감자",
    "시원": r"냉|차가|얼음|시원|청량|냉국|동치미|냉면|미역|오이|식초",
    "개운": r"무|콩나물|북어|냉국|미역|바지락|시원|개운|맑은|굴|오이|부추|식초|레몬|어묵|된장국|맑",
    "진한": r"된장|고추장|사골|곰탕|진한|육수|들깨|치즈|크림|버터|우유|다시다|미원|간장|진하게",
    "쫄깃": r"떡|당면|면|국수|어묵|우렁|낙지|오징어|쫄깃|곱창|등갈비|닭발|족발|버섯|새송이|표고|연근|치즈|감자",
    "아삭": r"오이|양배추|배추|무|당근|콩나물|숙주|청경채|아삭|애호박|피망|파프리카|샐러드",
    "향긋": r"달래|깻잎|쑥갓|미나리|바질|레몬그라스|향긋|들깨|참기름|들기름|버터|마늘|대파|표고|유자|계피|오레가노|파슬리|월계수|생강",
    "든든": r"밥|면|떡|고기|소고기|돼지고기|닭고기|계란|달걀|두부|만두|감자|빵|치즈|베이컨|스팸|소시지",
    "노릇": r"굽|구워|노릇|굽기|튀김|팬",
    "담백": r"소금|간장|무\b|맑은|담백|순두부|두부|닭가슴살|명태|동태|대구|우럭|북어|황태",
    "구수": r"된장|청국장|미역|들깨|멸치|북어|시래기|감자|우렁|쌈장|고소|구수|전복|닭|곰탕|사골",
}

EXTRA_WORDS = """치즈 버터 우유 크림 계란 달걀 소고기 돼지고기 닭고기 삼겹살 대패삼겹살 차돌박이 우삼겹
새우 오징어 조개 바지락 굴 꽃게 동태 대구 우럭 연어 참치 꽁치 고등어 갈치 명란 명란젓 스팸 소시지 햄 베이컨
두부 순두부 연두부 콩나물 숙주 시금치 배추 알배추 양배추 무 오이 애호박 호박 감자 고구마 양파 대파 쪽파 파
마늘 생강 고추 청양고추 홍고추 꽈리고추 깻잎 부추 미나리 쑥갓 달래 당근 피망 파프리카 토마토 방울토마토
표고버섯 새송이버섯 느타리버섯 팽이버섯 만가닥버섯 양송이버섯 버섯
떡 떡국떡 떡볶이떡 밀떡 당면 우동 국수 칼국수 소면 라면 짜장면 파스타 스파게티 메밀 막국수 쫄면
쌀밥 밥 김치 묵은지 깍두기 상추 쌈장 된장 고추장 간장 고춧가루 식초 설탕 꿀 물엿 올리고당 참기름 들기름
통깨 깨 들깨 들깨가루 참깨 소금 후추 마요네즈 케첩 머스터드 겨자 와사비 식용유 올리브오일
만두 만두피 또띠아 식빵 빵 밀가루 박력분 빵가루 전분 녹말 콩 비지 콩비지 검은콩
어묵 오뎅 낙지 문어 아보카도 레몬 라임 유자 매실 사과 딸기 바나나 망고 블루베리 복숭아
땅콩 아몬드 호두 잣 흑임자 밤 대추 건새우 멸치 북어 황태 매생이 미역 다시마 시래기
스테이크 돈가스 돈까스 카레 오믈렛 오므라이스 리조또 빠에야 피자 토스트 샌드위치 버거 햄버거
케이크 쿠키 와플 팬케이크 푸딩 티라미수 마카롱 도넛 식혜 수정과""".split()

ING_WORDS = sorted(set(EXTRA_WORDS), key=len, reverse=True)

# v89.71: 2026-12-29 카드뉴스 시안(cards_v5·carousel_4slides)에서 확정한 표시 제목 3종은 예외로 허용한다.
#   - 길이 10자 미만 2종: 참치계란볶음밥(7자) · 갈릭버터 새우덮밥(9자)
#   - 원본명 변형 1종: 만두·당면 얼큰 한 그릇 (원본명 '만두당면국'의 '국'이 '한 그릇'으로 바뀜)
#   나머지 1,258종은 종전 기준(10~24자·원본 핵심어 포함) 그대로.
APPROVED_TITLES = {
    "chamchi-gyran-bokkeumbap-yt": "참치계란볶음밥",
    "galrik-beoteo-saeu-deopbap-yt": "갈릭버터 새우덮밥",
    "mandu-dangmyeon-guk-yt": "만두·당면 얼큰 한 그릇",
    # v89.98: 태진님 확정 표시 이름 "대파 닭구이 덮밥"(9자) — 보내주신 3D 영상 제목·검색어와 1:1 일치(2027-01-02)
    "daepa-dalkgui-deopbap-yt": "대파 닭구이 덮밥",
    # v90.00: 태진님 확정 표시 이름 "자취생 1순위 참치덮밥" — 태진님 지시(2027-01-02 13:11 "우리앱에도 자취생1순위 참치덮밥으로 등록해둬")
    "jachwisaeng-1sunwi-chamchi-deopbap-yt": "자취생 1순위 참치덮밥",
}


def sq(s):
    return re.sub(r"[\s·,\-\.\(\)\[\]/~]+", "", str(s or "")).lower()


def build_dishes(extra_keys=None):
    cat = json.load(open(os.path.join(DATA, "catalog.json"), encoding="utf-8"))
    cat_items = cat.get("items") or []
    mi = {r["k"]: r for r in json.load(open(os.path.join(DATA, "menu_index.json"), encoding="utf-8"))}
    dd = json.load(open(os.path.join(DATA, "dish_desc.json"), encoding="utf-8")) if os.path.isfile(os.path.join(DATA, "dish_desc.json")) else {}
    if extra_keys is None:
        keys = [it["k"] for it in cat_items]
        items = [{"k": it["k"], "name": it.get("name") or "", "cat": it.get("cat") or ""} for it in cat_items]
    else:
        keys = list(extra_keys)
        items = [{"k": k, "name": (mi.get(k) or {}).get("name") or "", "cat": ""} for k in keys]
    menu = {}
    for f in sorted(glob.glob(os.path.join(DATA, "menu_[0-9]*.json"))):
        if "staging" in f or "excluded" in f:
            continue
        try:
            arr = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(arr, list):
            continue
        for x in arr:
            k = x.get("k")
            if k in mi and k not in menu:
                menu[k] = x
    out = []
    for it in items:
        k = it["k"]
        x = menu.get(k) or {}
        r = mi.get(k) or {}
        ev = " ".join([
            str(x.get("name") or it.get("name") or ""),
            " ".join(map(str, x.get("main") or r.get("main") or [])),
            " ".join(map(str, x.get("ing") or r.get("ing") or [])),
            " ".join(str(i.get("n") or "") for i in (x.get("items") or [])),
            " ".join(map(str, x.get("steps") or [])),
            str(x.get("tip") or ""),
            str((dd.get(k) or {}).get("card") or ""),
            str((dd.get(k) or {}).get("detail") or ""),
        ])
        words = set(ING_WORDS)
        for w in list(r.get("ing") or []) + list(r.get("main") or []):
            for t in re.findall(r"[가-힣]{2,}", str(w)):
                words.add(t)
        out.append({"k": k, "name": str(it.get("name") or r.get("name") or ""), "cat": it.get("cat") or "",
                    "ev": ev, "evs": sq(ev), "words": words})
    return out


def has_ev(evs, word):
    variants = {word}
    for a, b in SYN:
        if word == a:
            variants.add(b)
        if word == b:
            variants.add(a)
    return any(sq(v) in evs for v in variants)


def core_ok(d, t):
    nm = re.sub(r"\([^)]*\)", "", d["name"]).strip()
    toks = re.findall(r"[가-힣A-Za-z0-9]+", nm)
    core = toks[-1] if toks else nm
    tsq, csq = sq(t), sq(core)
    if csq in tsq or sq(nm) in tsq:
        return True
    if len(csq) >= 4:
        tail = csq[-2:] if len(csq) <= 3 else csq[-3:]
        if csq[:2] in tsq and tail in tsq:
            return True
    if len(csq) > 8 and csq[:2] in tsq and any(csq[-i:] in tsq for i in (2, 3, 4)):
        return True
    for a, b in SYN:
        if sq(core) == sq(a) and sq(b) in tsq:
            return True
    # 원본 이름 자체에 금지 과장어가 있어 display_title 에는 쓰지 않는 유일한 예외(마약토스트)
    if core == "마약토스트":
        return True
    return False


def _check_rows(rows, titles, seen, errs, lens):
    for d in rows:
        k = d["k"]
        t = str(titles.get(k) or "").strip()
        if not t:
            errs.append("빈 제목: " + k)
            continue
        lens.append(len(t))
        if len(t) > 24:
            errs.append("길이>24(%d) %s | %s" % (len(t), k, t))
        if len(t) < 10 and APPROVED_TITLES.get(k) != t:
            errs.append("길이<10(%d) %s | %s" % (len(t), k, t))
        if t in seen:
            errs.append("제목 중복: %s | %s == %s" % (t, k, seen[t]))
        seen[t] = k
        # v90.00: 태진님이 직접 정한 제품 이름(APPROVED_TITLES)은 금지어 예외 — '자취생 1순위 참치덮밥'의 '1순위'는
        #   홍보 과장어가 아니라 태진님이 지정한 요리 이름 자체다. 승인 목록에 없는 제목은 종전대로 검사한다.
        if APPROVED_TITLES.get(k) != t:
            for b in BANNED:
                if b in t:
                    errs.append("금지어 '%s': %s | %s" % (b, k, t))
        if not core_ok(d, t) and APPROVED_TITLES.get(k) != t:
            errs.append("원본 핵심어 누락: %s | %s" % (k, t))
        for w in d["words"]:
            if len(w) >= 2 and w in t and not has_ev(d["evs"], w):
                errs.append("미포함 재료 '%s': %s | %s" % (w, k, t))
        for w, pat in DESC_RULES.items():
            if w in t and not re.search(pat, d["ev"]):
                errs.append("근거 없는 묘사 '%s': %s | %s" % (w, k, t))


def check():
    dishes = build_dishes()
    doc = json.load(open(os.path.join(DATA, "display_titles.json"), encoding="utf-8"))
    items = doc.get("items") if isinstance(doc, dict) else doc
    extra = (doc.get("top100_extra") if isinstance(doc, dict) else None) or {}
    conv = json.load(open(os.path.join(DATA, "convenience.json"), encoding="utf-8"))
    conv_keys = {str(x.get("k")) for x in (conv.get("dishes") or [])}
    errs = []
    if not isinstance(items, dict):
        return ["display_titles.json items 형식 오류"], dishes, {}
    cat_keys = {d["k"] for d in dishes}
    if set(items) != cat_keys:
        miss = sorted(cat_keys - set(items))
        extra_k = sorted(set(items) - cat_keys)
        if miss:
            errs.append("누락 키 %d: %s" % (len(miss), miss[:5]))
        if extra_k:
            errs.append("카탈로그에 없는 키 %d: %s" % (len(extra_k), extra_k[:5]))
    bad_conv = sorted((set(items) | set(extra)) & conv_keys)
    if bad_conv:
        errs.append("편의점 레시피에 display_title 적용됨: %s" % bad_conv[:5])
    seen = {}
    lens = []
    _check_rows(dishes, items, seen, errs, lens)
    # 홈 TOP100 전용(카탈로그 밖) 18종 — viral.json 에 실제로 있는 키만 허용
    if extra:
        viral = json.load(open(os.path.join(DATA, "viral.json"), encoding="utf-8"))
        vkeys = {str(x.get("k")) for x in (viral.get("items") or [])}
        bad_x = sorted(set(extra) - vkeys)
        if bad_x:
            errs.append("TOP100 에 없는 extra 키: %s" % bad_x[:5])
        clash = sorted(set(extra) & cat_keys)
        if clash:
            errs.append("items 와 extra 중복 키: %s" % clash[:5])
        _check_rows(build_dishes(extra_keys=sorted(extra)), extra, seen, errs, lens)
    return errs, dishes, {"min": min(lens) if lens else 0, "max": max(lens) if lens else 0,
                          "avg": round(sum(lens) / len(lens), 1) if lens else 0,
                          "total": len(items), "extra": len(extra)}


if __name__ == "__main__":
    errs, dishes, stat = check()
    print("[display_title 가드] 노출 %d종 · 제목 %d종(+TOP100 전용 %d종) · 길이 %s~%s자(평균 %s) · 오류 %d건" % (
        len(dishes), stat.get("total", 0), stat.get("extra", 0), stat.get("min"), stat.get("max"), stat.get("avg", 0), len(errs)))
    for e in errs[:80]:
        print("  E", e)
    sys.exit(1 if errs else 0)
