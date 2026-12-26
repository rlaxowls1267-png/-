# -*- coding: utf-8 -*-
"""data31 — 변형·대체·퓨전·저당·재활용 영상 오매칭 영구 차단 가드 (v89.29 초안)

배경(2026-12-26 태진님 적발 IMG_1145):
  `deulgireummakguksu`(들기름막국수) 에 "들기름 막국수를 파스타로 더 건강하고 맛있게"(`LDCsmkNMj2E`)
  — 요리명이 제목에 들어갔다는 이유만으로 자동 매칭이 변형(파스타) 영상을 물었다.

규칙(계획서 4원칙 중 1·4번을 코드로 강제):
  1) 원래 요리명(name)에 없는 '변형·대체 키워드'가 쇼츠 제목(title)에 있으면 **무조건 탈락(오류)**.
     - 예외: 이미 사람이 검토해 '같은 요리(조리법·식단 변형)' 또는 '오탐'으로 승인한 (k, sid) 쌍만 허용.
       → 승인은 **k+sid 쌍**으로만 유효하다. 영상이 바뀌면(sid 변경) 자동으로 다시 검사된다.
  2) 제목엔 없고 설명란에서만 드러난 재료 대체(라이스페이퍼·두부면·곤약면·만두피 등)는
     DESC_FLAG 의 (k, sid) 목록으로 차단한다(설명란은 validate 시점에 다시 받지 않으므로 sid 고정 목록).

사용(단독 실행):
  python3 data31_guard.py [--recipes-web PATH] [--strict]

validate.py 연결(초안):
  errors["data31"] = ... ; check(shorts_items, names, allow_path="data/variant_allowlist.json")
  ※ validate.py 쪽 연결 코드는 validate_data31_snippet.txt 참고.

환경변수:
  BABGAP_VARIANT_STRICT=1  → 'pending'(교체 보류로 등록한 HIGH_VARIANT) 도 오류로 처리.
  기본(0) → pending 은 경고 출력만(신규 충돌은 항상 오류).
"""
import json
import os
import re

# ── 제목 키워드 사전 (scan_variants.py 의 KW_GROUPS 와 동일) ──────────────────
KW_GROUPS = {
    "면·주재료 대체": ["파스타", "스파게티", "곤약", "두부면", "천사채", "라이스페이퍼", "오트밀", "양배추면",
                 "쌀국수", "우동", "소면", "메밀면", "메밀국수", "당면", "만두피", "두부피", "쌀종이",
                 "라면", "국수", "냉면", "막국수", "비빔국수", "칼국수", "잔치국수", "수제비"],
    "식단·방식 변형": ["저당", "혈당", "다이어트", "키토", "비건", "글루텐프리", "글루텐없이", "노밀가루",
                  "밀가루없이", "밀가루없는", "밀가루no", "밥없이", "면없이", "불없이", "전자레인지",
                  "전자렌지", "에어프라이어", "라이트", "저칼로리", "무설탕", "저탄수", "저탄고지",
                  "알룰로스", "저지방", "고단백", "제로", "채식", "저염"],
    "대체 표현": ["로만든", "으로만든", "로만들기", "로더", "대신", "재활용", "리폼", "버전", "변형",
              "치킨맛", "스테이크처럼", "피자처럼", "처럼", "응용", "활용", "변신", "업그레이드",
              "꿀조합", "퓨전", "대체"],
}

# ── 설명란에서만 드러난 HIGH_VARIANT (k → 현재 문제 sid) ─────────────────────
#   교체가 끝나면 이 목록에서 지운다(같은 k 에 새 sid 가 붙으면 자동으로 통과).
DESC_FLAG = {
    "marasyanggwo": {"sid": "a2O0ETFRTOI", "why": "'살 안 찌는 마라샹궈' — 컵누들+두부면+알룰로스(다이어트 변형)"},
    "aepeulpai": {"sid": "VK0vFiKNC_c", "why": "'합법적으로 건강한 애플파이' — 설명란 만두피 10~12장+에어프라이어(앱 재료는 식빵)"},
    "paengibeoseotgui": {"sid": "_20V58cgZxA", "why": "설명란 라이스페이퍼 2장에 싸서 구이(#vegan) — 앱 재료 버터·모차렐라 없음"},
    "sotbap": {"sid": "QZTA7b1YLIQ", "why": "설명란 소세지김치 토마토솥밥+곤약쌀 — 앱 재료(달래·표고버섯)와 다른 솥밥"},
    "gimchigukbap": {"sid": "E9LUA0a7Ft0", "why": "설명란 김치콩나물국밥(갱시기)+떡국떡 1줌 — 앱 재료에 떡국떡 없음(REVIEW)"},
    "sogogiyukjeon": {"sid": "uOuYnJ1AcTg", "why": "설명란 '밀가루 대신 찹쌀가루' — 앱 재료 부침가루(REVIEW)"},
}

STRICT_ENV = "BABGAP_VARIANT_STRICT"
DEFAULT_ALLOW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "variant_allowlist.json")


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def find_hits(name, title):
    """요리명에 없는 변형·대체 키워드가 제목에 있으면 [(group, kw), ...] 반환."""
    nm, tt = norm(name), norm(title)
    out = []
    for g, kws in KW_GROUPS.items():
        for w in kws:
            if w in tt and w not in nm:
                out.append((g, w))
    return out


def load_allow(path=None):
    p = path or DEFAULT_ALLOW
    if p and os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        return d.get("approved") or {}, d.get("pending") or {}
    return {}, {}


def check(shorts_items, names, allow_path=None, strict=None):
    """shorts_items: shorts.json['items'], names: {k: 요리명}
    반환 (errors, warnings, stats). errors 가 비어 있어야 배포 가능."""
    approved, pending = load_allow(allow_path)
    if strict is None:
        strict = os.environ.get(STRICT_ENV, "0") == "1"
    errors, warnings = [], []
    st = {"new": 0, "pending": 0, "approved": 0}
    for k, v in shorts_items.items():
        sid = (v or {}).get("sid") or ""
        title = (v or {}).get("title") or ""
        name = names.get(k) or ""
        hits = find_hits(name, title)
        df = DESC_FLAG.get(k)
        desc_bad = bool(df and df.get("sid") == sid)
        if not hits and not desc_bad:
            continue
        why = ", ".join(f"{g}:{w}" for g, w in hits)
        if desc_bad:
            why = (why + " / " if why else "") + "설명란 대체: " + df.get("why", "")
        a = approved.get(k)
        if a and a.get("sid") == sid:
            st["approved"] += 1
            continue
        p = pending.get(k)
        if p and p.get("sid") == sid:
            st["pending"] += 1
            msg = f"{k}({name}) {sid} — {why}"
            if strict:
                errors.append("[보류·교체필요] " + msg)
            else:
                warnings.append(msg)
            continue
        st["new"] += 1
        errors.append(f"[변형·대체 영상] {k}({name}) sid={sid} 제목='{title[:60]}' — {why}")
    # 승인목록 위생 점검: 현재 노출 목록에 없는 승인/보류 항목
    for k, a in approved.items():
        if k not in shorts_items:
            warnings.append(f"승인목록에만 있음(노출 아님): {k}")
        elif (shorts_items[k] or {}).get("sid") != a.get("sid"):
            warnings.append(f"승인 sid 불일치(교체됨 → 재검토): {k}")
    for k, p in pending.items():
        if k not in shorts_items or (shorts_items[k] or {}).get("sid") != p.get("sid"):
            warnings.append(f"보류 sid 불일치(해소·교체됨 → pending 제거): {k}")
    return errors, warnings, st


def _main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--recipes-web", default=None)
    ap.add_argument("--allow", default=None)
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    rw = a.recipes_web or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "recipes-web")
    sh = json.load(open(os.path.join(rw, "data", "shorts.json"), encoding="utf-8"))["items"]
    cat = json.load(open(os.path.join(rw, "data", "catalog.json"), encoding="utf-8"))["items"]
    names = {x["k"]: x.get("name") for x in cat}
    errors, warnings, st = check(sh, names, allow_path=a.allow, strict=(True if a.strict else None))
    print(f"[data31] 노출 {len(sh)}종 · 승인유지 {st['approved']} · 보류 {st['pending']} · 신규충돌 {st['new']}")
    for w in warnings[:30]:
        print("  [보류/경고]", w)
    for e in errors[:30]:
        print("  [오류]", e)
    print("오류", len(errors), "건")
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    _main()
