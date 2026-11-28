"""공공데이터포털에서 한국체육산업개발 스포츠센터 강좌 파일데이터 4종을 받아 docs/data.json으로 정리한다.
인증키 없이 동작한다(파일데이터 다운로드). GitHub Actions가 매월 실행한다.
사용: python3 build.py            (포털에서 새로 받기)
      python3 build.py --local DIR (DIR/<pk>_1.bin 을 사용)
"""
import csv, io, json, re, sys, urllib.request, datetime as dt

SOURCES = {  # 공공데이터포털 파일데이터 번호
    "올림픽수영장": "15101610",
    "올림픽스포츠센터": "15110953",
    "일산올림픽스포츠센터": "15114776",
    "분당올림픽스포츠센터": "15118652",
}
EXTRA = {"종목정보": "15144839", "강좌설명": "15147992", "주차혼잡": "15164156", "월별주차": "15131671"}
PARK = ["올림픽수영장", "올림픽스포츠센터"]  # 올림픽공원 안 센터
# 타 기관(대한장애인체육회) 파일데이터: 장애인스포츠강좌이용권 가맹점, 장애인전용체육시설
KPC = {"가맹점": "15110791", "전용시설": "15071029"}
# 센터 주소 기준 생활권(주소 문자열에 이 낱말이 모두 들어가면 같은 생활권)
AREA = {"올림픽수영장": ["송파구"], "올림픽스포츠센터": ["송파구"],
        "일산올림픽스포츠센터": ["고양시", "일산"], "분당올림픽스포츠센터": ["성남시", "분당구"]}
SELF = {"올림픽수영장": "올림픽수영장", "올림픽스포츠센터": "올림픽공원스포츠센터",
        "일산올림픽스포츠센터": "일산올림픽스포츠센터", "분당올림픽스포츠센터": "분당올림픽스포츠센터"}
SIGNUP = {  # 센터별 강좌 안내 페이지 (데이터의 링크주소 칸이 비거나 공통 주소인 경우 사용)
    "올림픽수영장": "https://www.ksponco.or.kr/sports/",
    "올림픽스포츠센터": "https://www.ksponco.or.kr/sports/",
    "일산올림픽스포츠센터": "https://www.ksponco.or.kr/sports/",
    "분당올림픽스포츠센터": "https://www.ksponco.or.kr/sports/",
}
UA = {"User-Agent": "Mozilla/5.0"}
# 관공서 공휴일(확정분). HOLIDAY_KEY가 있으면 한국천문연구원 특일정보 API(공공데이터포털 15012690)로 보는 달·다음 달을 새로 받는다.
HOLIDAYS = {"2026-12": ["2026-12-25"], "2027-01": ["2027-01-01"]}


def http(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def download(pk):
    page = http(f"https://www.data.go.kr/data/{pk}/fileData.do").decode("utf-8", "ignore")
    m = re.search(r"fn_fileDataDown\('(\d+)', '(uddi:[^']+)', '[^']*','(\d+)'", page)
    if not m:
        raise RuntimeError(f"{pk}: 다운로드 버튼을 찾지 못함")
    info = json.loads(http(
        "https://www.data.go.kr/tcs/dss/selectFileDataDownload.do?recommendDataYn=Y"
        f"&publicDataPk={m[1]}&publicDataDetailPk={m[2]}&fileDetailSn={m[3]}"))
    title = re.search(r"<title>([^<|]*)", page)
    return http(f"https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={info['atchFileId']}&fileDetailSn={m[3]}"), \
        (title[1].strip() if title else pk)


def rows(b):
    for enc in ("utf-8-sig", "cp949"):
        try:
            return list(csv.DictReader(io.StringIO(b.decode(enc))))
        except UnicodeDecodeError:
            pass
    raise RuntimeError("인코딩 판별 실패")


def g(r, *keys):
    for k in keys:
        v = r.get(k)
        if v not in (None, ""):
            return v.strip()
    return ""


DAYS = "월화수목금토일"
# 일반 시민이 신청할 수 없는 행: 폐강(강좌명에만 표시), 임직원 전용, 학교·단체 위탁
EXCLUDE = re.compile(r"폐강|임직원|직원전용|단체")


def parse_time(s):
    m = re.match(r"(\d\d):(\d\d)\s*[~-]\s*(\d\d):(\d\d)", s or "")
    if not m:
        return None
    a, b = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
    return (a, b) if b > a else None


def parse_days(s):
    """'월,수,금,(토)' → 확정 요일 [0,2,4], 괄호 요일 [5]"""
    fixed, opt = [], []
    for t in (s or "").split(","):
        t = t.strip()
        if not t:
            continue
        o = t.startswith("(")
        d = t.strip("()")
        if d in DAYS:
            (opt if o else fixed).append(DAYS.index(d))
    return sorted(set(fixed)), sorted(set(opt))


def age_groups(name, year):
    """강좌명의 나이 표기(6세, 3학년, 19~14년생, 13세이상)를 나이대 묶음으로 바꾼다."""
    out, ages = set(), []
    for a in re.findall(r"(\d{1,2})\s*세(?!\s*이상)", name): ages.append(int(a))
    for a in re.findall(r"(\d{1,2})\s*세\s*이상", name): ages += [int(a), 19]
    if re.search(r"초등|\d\s*학년", name) and not re.search(r"중학|고등|중\d|고\d", name): ages.append(9)
    for a, b in re.findall(r"(\d{2})\s*년생?\s*[~-]\s*(\d{2})\s*년생", name) + re.findall(r"\((\d{2})\s*[~-]\s*(\d{2})\s*년생", name):
        ages += [year - (2000 + int(a)), year - (2000 + int(b))]
    m = re.search(r"(\d{2})\s*년생\s*이상|\((\d{2})년생\)", name)
    if m and not ages:
        ages += [year - (2000 + int(m[1] or m[2])), 19]
    for a in ages:
        if 0 < a <= 12: out.add("어린이")
        elif 13 <= a <= 18: out.add("청소년")
        elif a >= 19: out.add("성인")
    if len(ages) >= 2 and min(ages) <= 12 and max(ages) >= 19: out.add("청소년")  # 범위가 걸치면 사이 묶음도
    return out


def groups(target, name, year=2026):
    """대상 칸과 강좌명에서 이용자 묶음을 뽑는다(여러 개 가능). 강좌명의 나이 표기가 있으면 대상 칸보다 우선."""
    s = f"{target} {name}"
    out = set()
    if re.search(r"실버|어르신|시니어|노인|경로|효도|6[05]세 ?이상", s): out.add("어르신")
    if re.search(r"어린이|유아|유치|쥬니어|주니어|키즈|초등|아동", s): out.add("어린이")
    if "청소년" in s: out.add("청소년")
    if re.search(r"여성|주부|여자|\(여\)", s): out.add("여성")
    if re.search(r"성인|전체", target) or not target: out.add("성인")
    if re.search(r"장애|재활|휠체어|발달", s): out.add("장애인")
    ag = age_groups(name, year) if "어르신" not in out else set()
    if ag:
        out = (out - {"성인", "청소년", "어린이"}) | ag
    return sorted(out)


def period(r):
    if r.get("시작종료일자"):
        a, _, b = r["시작종료일자"].partition("~")
    else:
        a, b = g(r, "수강시작일", "시작일"), g(r, "수강종료일", "종료일")
    return a.strip()[:10], b.strip()[:10]


def normalize(center, raw):
    out = []
    for r in raw:
        t = parse_time(g(r, "시작종료시간", "수강시간"))
        fixed, opt = parse_days(g(r, "요일", "수강요일"))
        a, b = period(r)
        if not t or not fixed or not a:
            continue
        price = g(r, "강좌금액", "수강금액", "금액")
        cap = g(r, "정원")
        name = re.sub(r"\s+", " ", g(r, "강좌명"))
        target = g(r, "강습반", "수강대상")
        # 횟수가 정해진 강좌(특강 6회, 월4회, 개인4회+그룹8회): 달력 대신 적힌 횟수로 단가를 낸다. 주N회는 요일 칸으로 셈
        k = sum(int(n) for n in re.findall(r"(?<!주)(\d{1,2})\s*회", name)) if not re.search(r"주\s*\d\s*회", name) else 0
        out.append({
            "k": k or None,
            "c": center, "s": g(r, "강좌코드명", "종목") or "기타", "n": name,
            "t0": t[0], "t1": t[1], "d": fixed, "o": opt,
            "cap": int(cap) if cap.isdigit() else None,
            "p": int(price) if price.isdigit() else None,
            "tg": target, "g": groups(target, name, int(a[:4]) if a[:4].isdigit() and a[:4] < "9999" else 2026),
            "a": a, "b": b,
            "u": g(r, "링크주소") or SIGNUP[center],
        })
    return out


def target_month(today):
    """센터 재등록이 매월 20일 무렵 시작하므로 20일부터는 다음 달 시간표를 본다."""
    m0 = today.replace(day=1)
    return (m0.replace(day=28) + dt.timedelta(days=4)).replace(day=1) if today.day >= 20 else m0


def current(items, today):
    """보는 달에 유효한 강좌만 남기고 같은 강좌(이름·시간·요일)는 최신 등록 1건으로."""
    m0 = target_month(today)
    m2 = (m0.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)  # 그 달 말일
    keep = {}
    for x in items:
        if x["a"] > m2.isoformat() or x["b"] < m0.isoformat():
            continue
        # 방학특강은 종료일이 9999로 남아 있는 경우가 많아 시작 후 2개월이 지나면 뺀다
        if re.search(r"방학|방특", x["n"] + x["s"]) and x["a"] < (m0 - dt.timedelta(days=62)).isoformat():
            continue
        if EXCLUDE.search(x["n"]):
            continue
        k = (x["c"], x["n"], x["t0"], x["t1"], tuple(x["d"]))
        if k not in keep or keep[k]["a"] < x["a"]:
            keep[k] = x
    return list(keep.values())


def collapse_slots(items):
    """20~40분짜리 1~2인 개인 레슨 칸(강사별 시간 슬롯)을 강좌명·요일 단위 1건으로 묶는다."""
    out, slots = [], {}
    for x in items:
        if (x["cap"] or 99) <= 2 and x["t1"] - x["t0"] <= 40:
            slots.setdefault((x["c"], x["n"], tuple(x["d"])), []).append(x)
        else:
            out.append(x)
    for xs in slots.values():
        y = dict(min(xs, key=lambda x: x["t0"]))
        y["t1"] = max(x["t1"] for x in xs)
        y["slots"] = len(xs)
        y["cap"] = sum(x["cap"] or 0 for x in xs)
        y["a"] = max(x["a"] for x in xs)
        out.append(y)
    return out


def quality(center, raw, items):
    n = len(raw)
    open_end = sum(1 for r in raw if period(r)[1].startswith("9999"))
    no_target = sum(1 for r in raw if not g(r, "강습반", "수강대상"))
    no_price = sum(1 for r in raw if not g(r, "강좌금액", "수강금액", "금액"))
    closed = sum(1 for x in items if "폐강" in x["n"])
    return {"c": center, "rows": n, "closed": closed, "cols": list(raw[0].keys()), "open_end": open_end,
            "no_target": no_target, "no_price": no_price, "parsed": len(items)}


def api_key():
    """인증키: 환경변수(GitHub secret) → 로컬 공용 파일 순서. 없으면 None(파일데이터만으로 동작)."""
    import os
    k = os.environ.get("DATA_GO_KR_KEY") or os.environ.get("HOLIDAY_KEY")
    if not k:
        try:
            for line in open(os.path.expanduser("~/.config/api-keys/data_go_kr.env")):
                if line.startswith("DATA_GO_KR_KEY="):
                    k = line.split("=", 1)[1].strip()
        except OSError:
            pass
    return k or None


def voucher_api(key):
    """국민체육진흥공단 장애인스포츠강좌이용권 등록시설 정보(15107874) 전체를 가맹점 파일과 같은 칸 이름으로 바꿔 돌려준다."""
    base = "https://apis.data.go.kr/B551014/SRVC_OD_API_FACIL_MNG_DVOUCHER/TODZ_API_MNG_DVOUCHER_I"
    out, page = [], 1
    PUB = re.compile(r"국민체육센터|복지관|시설관리공단|도시공사|곰두리|반다비|구민체육|시민체육|체육회")  # 공공 시설로 볼 이름(재활·PT 등 사설은 제외)
    while True:
        j = json.loads(http(f"{base}?serviceKey={key}&pageNo={page}&numOfRows=1000&resultType=json"))
        body = j["response"]["body"]; it = (body.get("items") or {}).get("item") or []
        it = [it] if isinstance(it, dict) else it
        for x in it:
            nm = (x.get("facil_nm") or "").strip()
            out.append({"시설명": nm, "주소": f"{x.get('road_addr') or ''} {x.get('faci_daddr') or ''}".strip(),
                        "시설종목": x.get("main_event_nm") or "", "전화": x.get("res_telno") or "",
                        "시설구분": "공공" if PUB.search(nm) else "사설"})
        if page * 1000 >= int(body.get("totalCount", 0)) or not it:
            break
        page += 1
    return out


def holidays(months):
    key = api_key()
    out = {m: HOLIDAYS[m] for m in months if m in HOLIDAYS}
    if not key:
        return out
    for m in months:
        y, mo = m.split("-")
        u = ("https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo"
             f"?serviceKey={key}&solYear={y}&solMonth={mo}&numOfRows=50&_type=json")
        try:
            body = json.loads(http(u))["response"]["body"]
            it = body.get("items") or {}
            it = it.get("item", []) if isinstance(it, dict) else []
            it = [it] if isinstance(it, dict) else it
            out[m] = sorted(f"{str(x['locdate'])[:4]}-{str(x['locdate'])[4:6]}-{str(x['locdate'])[6:]}"
                            for x in it if x.get("isHoliday") == "Y")
        except Exception as e:  # API 장애 시 기존 목록 유지
            print("공휴일 API 실패", m, e)
    return out


def main():
    local = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--local" else None
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    allx, qual, src = [], [], []
    for center, pk in SOURCES.items():
        if local:
            b, title = open(f"{local}/{pk}_1.bin", "rb").read(), pk
        else:
            b, title = download(pk)
        raw = rows(b)
        items = normalize(center, raw)
        cur = collapse_slots(current(items, today))
        allx += cur
        qual.append(quality(center, raw, items) | {"current": len(cur)})
        src.append({"c": center, "pk": pk, "title": title, "rows": len(raw),
                    "url": f"https://www.data.go.kr/data/{pk}/fileData.do"})
    # 같은 기관의 강좌 설명 데이터(15147992): 센터·종목별 쉬운 설명
    alias = {"올림픽공원스포츠센터": "올림픽스포츠센터", "올림픽테니스장": "올림픽스포츠센터"}
    if local:
        b = open(f"{local}/{EXTRA['강좌설명']}_1.bin", "rb").read()
    else:
        b, _ = download(EXTRA["강좌설명"])
    desc = {}
    for r in rows(b):
        c = alias.get(g(r, "스포츠센터"), g(r, "스포츠센터"))
        desc.setdefault(c, {})[re.sub(r"\s", "", g(r, "강좌명"))] = {"t": g(r, "강좌설명"), "u": g(r, "링크주소")}
    src.append({"c": "강좌 설명(4곳 공통)", "pk": EXTRA["강좌설명"], "title": "강좌 설명", "rows": sum(len(v) for v in desc.values()),
                "url": f"https://www.data.go.kr/data/{EXTRA['강좌설명']}/fileData.do"})
    # 올림픽공원 주차장 혼잡도(15164156): 혼잡·만차 기록을 요일×시각으로 센다. 월별주차현황(15131671): 달별 평년 대비
    if local:
        pb, mb = open(f"{local}/{EXTRA['주차혼잡']}_1.bin", "rb").read(), open(f"{local}/{EXTRA['월별주차']}_1.bin", "rb").read()
    else:
        pb, mb = download(EXTRA["주차혼잡"])[0], download(EXTRA["월별주차"])[0]
    prow = rows(pb); grid = [[0] * 24 for _ in range(7)]; dates = []
    for r in prow:
        try:
            dday = dt.date.fromisoformat(g(r, "등록일")); hh = int(g(r, "등록시간")[:2])
        except ValueError:
            continue
        dates.append(dday)
        if g(r, "혼잡도") in ("혼잡", "만차"):
            grid[dday.weekday()][hh] += 1
    mrow = [r for r in rows(mb) if g(r, "주차장소") == "올림픽공원"]
    bym = {}
    for r in mrow:
        bym.setdefault(int(re.sub(r"\D", "", g(r, "월"))), []).append(int(g(r, "주차대수") or 0))
    allavg = sum(sum(v) for v in bym.values()) / max(1, sum(len(v) for v in bym.values()))
    park = {"grid": grid, "n": sum(map(sum, grid)), "rows": len(prow), "from": min(dates).isoformat(), "to": max(dates).isoformat(),
            "month": {m: round(sum(v) / len(v)) for m, v in bym.items()}, "avg": round(allavg),
            "years": sorted({g(r, "연도") for r in mrow})}
    for k, pk, n in (("주차혼잡", EXTRA["주차혼잡"], len(prow)), ("월별주차", EXTRA["월별주차"], len(rows(mb)))):
        src.append({"c": "올림픽공원 " + ("주차장 혼잡도" if k == "주차혼잡" else "월별 주차현황"), "pk": pk, "title": k, "rows": n,
                    "url": f"https://www.data.go.kr/data/{pk}/fileData.do"})
    # 장애인 이용 안내: 센터의 바우처 가맹 여부와 같은 생활권의 공공·전용 시설
    get = (lambda pk: open(f"{local}/{pk}_1.bin", "rb").read()) if local else (lambda pk: download(pk)[0])
    key_ = None if local else api_key()
    vou = None
    if key_:
        try:
            vou = voucher_api(key_); vsrc = ("국민체육진흥공단 장애인스포츠강좌이용권 등록시설", "15107874", "openapi")
        except Exception as e:  # API 장애 시 파일데이터로
            print("등록시설 API 실패, 파일 사용:", e); vou = None
    if not vou:
        vou = rows(get(KPC["가맹점"])); vsrc = ("대한장애인체육회 장애인스포츠강좌이용권 가맹점", KPC["가맹점"], "fileData")
    dedi = rows(get(KPC["전용시설"]))
    dis = {}
    for c, words in AREA.items():
        mine = [r for r in vou if SELF[c].replace(" ", "") in g(r, "시설명").replace(" ", "") and words[0] in g(r, "주소")]
        near = []
        for r in dedi:  # 전용시설은 소재지가 시·구 이름
            if any(w in g(r, "소재지") for w in words):
                near.append({"n": g(r, "시설명"), "k": "장애인전용체육시설" + (" · 이용권 가맹" if g(r, "장애인스포츠강좌 바우처시설") == "Y" else ""),
                             "t": g(r, "전화번호"), "a": g(r, "시_도") + " " + g(r, "소재지"), "h": g(r, "홈페이지")})
        key = lambda n: re.sub(r"시립\)?|\s", "", n)
        seen = {key(x["n"]) for x in near}
        for r in vou:
            nm = g(r, "시설명")
            if g(r, "시설구분") == "공공" and all(w in g(r, "주소") for w in words) and key(nm) not in seen and "테스트" not in nm \
                    and SELF[c].replace(" ", "") not in nm.replace(" ", ""):
                seen.add(key(nm))
                near.append({"n": nm, "k": f"이용권 등록 공공시설({g(r, '시설종목')})", "t": g(r, "전화"), "a": g(r, "주소"), "h": ""})
        dis[c] = {"self": sorted({g(r, "시설종목") for r in mine}), "near": near[:8]}
    src.append({"c": vsrc[0], "pk": vsrc[1], "title": "가맹", "rows": len(vou), "url": f"https://www.data.go.kr/data/{vsrc[1]}/{vsrc[2]}.do"})
    src.append({"c": "대한장애인체육회 장애인전용체육시설", "pk": KPC["전용시설"], "title": "전용시설", "rows": len(dedi),
                "url": f"https://www.data.go.kr/data/{KPC['전용시설']}/fileData.do"})
    assert len(allx) > 200, f"현재 강좌가 너무 적다({len(allx)}) — 원본 형식이 바뀌었는지 확인"
    ym = target_month(today).strftime("%Y-%m")
    try:  # 원본 형식이 바뀌어 강좌가 크게 줄면 공개하지 않는다(직전 갱신의 절반 미만)
        prev = len(json.load(open("docs/data.json", encoding="utf-8"))["items"])
    except (OSError, ValueError, KeyError):
        prev = 0
    assert len(allx) >= prev / 2, f"유효 강좌가 직전 {prev}개의 절반 미만({len(allx)}) — 원본 형식 변경 확인"
    data = {"built": today.isoformat(), "ym": ym, "desc": desc, "dis": dis, "dism": {"src": vsrc[0], "pk": vsrc[1], "date": today.isoformat() if vsrc[2] == "openapi" else "2023-11-16"}, "park": park, "parkc": PARK, "hol": holidays([ym]), "src": src, "q": qual, "items": allx}
    with open("docs/data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(today, len(allx), [(q["c"], q["current"]) for q in qual])


if __name__ == "__main__":
    main()
