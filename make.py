"""잠금화면 이미지 생성: 종이 노트(1주일=1페이지, 세로줄=하루, 0~24시)의 축소판.

data.json 구조
  exam    {"name", "date"}                       머리말의 -N주 계산용
  days    {"YYYY-MM-DD": {"sleep": [[시작, 끝]], "blocks": [[시작, 끝, 종류, 글자]]}}
          종류: study(파랑) / other(빨강). 자정을 넘는 수면은 날짜별로 나눠 적는다.
  weekly  [{"dow": "월", "s", "e", "t"}]         매주 반복 일정 (지나지 않은 날에 흐리게)
  plan    [{"d": "YYYY-MM-DD", "s", "e", "t"}]   특정 날짜 일정 (지나지 않은 날에 흐리게)
  notes   {"YYYY-MM-DD": ["글자"]}               시각 없는 일정 (날짜 아래 빨간 글자)
  exam가 null이면 머리말을 비운다(시험이 끝난 기간).
"""
import datetime
import json
import os
import re

from PIL import Image, ImageDraw, ImageFont

# 디자인은 이 블록만 바꾸면 전체에 반영된다.
# 시안 '라': 흰 바탕, 글자는 모두 검정, 색은 칸 칠에만 쓴다.
PAPER = (255, 255, 255)
RULE = (230, 230, 230)
RULE_STRONG = (160, 160, 160)
INK = (28, 28, 28)
INK_SOFT = (105, 105, 105)
BLUE = INK    # 글자색 (파랑 글자 쓰지 않음)
RED = INK     # 글자색 (빨강 글자 쓰지 않음)
HEAD_BLUE = (208, 222, 246)    # 토요일 머리칸
HEAD_RED = (249, 214, 208)     # 일요일 머리칸
BLUE_FILL = (150, 182, 238)    # 한 공부 (진하게)
RED_FILL = (240, 160, 148)     # 한 공부 외 (진하게)
SLEEP_FILL = (165, 165, 165)   # 수면
BLUE_PLAN = (244, 248, 254)    # 해야 할 공부
RED_PLAN = (254, 245, 243)     # 해야 할 운동·일정
SCHOOL_PLAN = (238, 238, 238)  # 학교 수업
TOP_EMPTY = 0.30      # 위쪽 시계 자리
BOTTOM_EMPTY = 0.115  # 아래쪽 잠금화면 단축 아이콘 자리
BACKDROP = None       # 바탕 무늬를 그리는 함수(선택)
SS = 2                # 2배로 그린 뒤 줄여 선을 매끄럽게 한다

# 글꼴: 고운돋움 (저장소 fonts 폴더에 함께 둔다, SIL OFL)
GOWUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "GowunDodum-Regular.ttf")
SANS = BOLD = SERIF = GOWUN
WD = ["월", "화", "수", "목", "금", "토", "일"]
KST = datetime.timezone(datetime.timedelta(hours=9))


def font(path, size):
    for i in range(10):
        try:
            f = ImageFont.truetype(path, size, index=i)
        except OSError:
            break
        if "KR" in "".join(f.getname()):
            return f
    return ImageFont.truetype(path, size)


def hours(t):
    h, m = t.split(":")
    return int(h) + int(m) / 60


def early_study(rec):
    """그날 0시부터 첫 잠 시작 전까지의 공부 시간(첫 잠이 6시 이전일 때만)."""
    sleeps = sorted(hours(s) for s, _ in rec.get("sleep", []))
    if not sleeps or not 0 < sleeps[0] <= 6:
        return 0
    cut = sleeps[0]
    return sum(max(0, min(hours(e), cut) - hours(s)) for s, e, kind, _ in rec.get("blocks", []) if kind == "study")


def tail_sleep(rec):
    """밤 12시까지 이어진 잠의 시간."""
    return sum(hours(e) - hours(s) for s, e in rec.get("sleep", []) if e == "24:00")


def starts_at_midnight(rec):
    return any(s == "00:00" for s, _ in rec.get("sleep", []))


def label(n):
    """시간을 4:45처럼 시:분으로 적는다."""
    m = round(n * 60)
    return f"{m // 60}:{m % 60:02d}" if m % 60 else str(m // 60)   # 딱 떨어지면 정수로


def text_w(g, s, f):
    return g.textlength(s, font=f)


def box_text(g, box, s, color, u):
    """칸 높이에 맞춰 글자 크기를 줄이고, 너무 작아지면 생략한다."""
    h = box[3] - box[1]
    size = min(26 * u, h * 0.8)
    # 칸 너비에 맞을 때까지 글자를 줄인다 (이름은 줄여 쓰지 않는다).
    while size >= 12 * u and text_w(g, s, font(BOLD, int(size))) >= box[2] - box[0] - 4 * u:
        size -= u
    if size < 12 * u:
        return
    f = font(BOLD, int(size))
    if True:
        g.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), s, font=f, fill=color, anchor="mm")


def header(g, data, today, W, L, R, y, u):
    """머리말: 남은 기간을 주 단위 대분수로 (-5 5/7 = 5주 5일)."""
    exam = data.get("exam")
    if not exam:
        return y + 136 * u, L
    left = (datetime.date.fromisoformat(exam["date"]) - today).days
    fs, fb = font(SANS, int(36 * u)), font(SERIF, int(104 * u))
    base = y + 98 * u
    name = exam["name"]
    g.text((L, base), name, font=fs, fill=INK_SOFT, anchor="ls")
    x = L + text_w(g, name, fs) + 22 * u
    dday = f"D-{max(left, 0)}"
    g.text((x, base), dday, font=fb, fill=INK, anchor="ls")
    return y + 136 * u, x + text_w(g, dday, fb)


def footer(g, stats, L, R, y, u):
    """stats: [(이름, 값)]"""
    fs, fb = font(SANS, int(28 * u)), font(BOLD, int(40 * u))
    g.line((L, y, R, y), fill=RULE_STRONG, width=max(2, int(2 * u)))
    y += 16 * u
    x = L
    for name, value in stats:
        g.text((x, y + 34 * u), name, font=fs, fill=INK_SOFT, anchor="ls")
        x += text_w(g, name, fs) + 10 * u
        if not name:   # 이름 없는 값은 앞 값에 붙여 작고 연하게 (괄호 숫자)
            x -= 40 * u - 10 * u
            g.text((x, y + 34 * u), value, font=fs, fill=INK_SOFT, anchor="ls")
            x += text_w(g, value, fs) + 30 * u
            continue
        g.text((x, y + 34 * u), value, font=fb, fill=INK, anchor="ls")
        x += text_w(g, value, fb) + 30 * u


def todo_list(g, data, today, x0, R, y, u, scale=1.0):
    """머리말 줄 오른쪽 빈 자리(D-day 옆)에 해야 할 일을 모두 적는다.
    맨 아래 줄 자리는 고정하고, 많아지면 위쪽 빈 공간으로 늘린다. 많을수록 글자와 간격이 줄어든다.
    날짜 있는 것은 지난 뒤 사라진다."""
    items = [t for t in data.get("todos", []) if not t["d"] or t["d"] >= today.isoformat()]
    if not items:
        return y + 200 * u
    MAXN = 14
    more, items = len(items) - MAXN, items[:MAXN]
    n = len(items)
    k = (1.0 if n <= 4 else max(0.62, 1 - 0.07 * (n - 4))) * scale   # 많을수록 작게, scale은 기기별 확대
    fd, gap, box = font(SANS, int(27 * u * k)), 38 * u * k, 22 * u * k
    last = y + 102 * u                 # 맨 아래 줄의 글자 밑선 (3개일 때와 같은 자리)
    left = x0 + 40 * u
    right = R - 24 * u   # 오른쪽 끝에 닿지 않을 만큼만 남긴다
    # 모든 줄이 같은 글자 크기가 되게, 가장 긴 줄이 들어가는 크기로 통일한다.
    def start_x(t):
        x = left + box + 14 * u * k
        if t["d"]:
            d = datetime.date.fromisoformat(t["d"])
            x += text_w(g, f"{d.month}/{d.day}", fd) + 14 * u * k
        return x
    size = 32 * k
    for t in items:
        sx = start_x(t)
        while size > 14 and sx + text_w(g, t["t"], font(SANS, int(size * u))) > right:
            size -= 1
    for i, t in enumerate(items):
        b = last - gap * (n - 1 - i)
        g.rectangle((left, b - box, left + box, b), outline=INK_SOFT, width=max(2, int(2 * u)))
        x = left + box + 14 * u * k
        if t["d"]:
            d = datetime.date.fromisoformat(t["d"])
            ds = f"{d.month}/{d.day}"
            g.text((x, b), ds, font=fd, fill=INK_SOFT, anchor="ls")
        g.text((start_x(t), b), t["t"], font=font(SANS, int(size * u)), fill=INK, anchor="ls")
    if more > 0:
        g.text((R, last + gap * 0.9), f"+{more}", font=fd, fill=INK_SOFT, anchor="rs")
    return last - gap * (n - 1) - box   # 맨 윗줄 위쪽 (원그래프가 이보다 위에서 끝나게)


PIE_COLORS = [(150, 182, 238), (240, 160, 148), (165, 165, 165), (205, 220, 246), (226, 200, 140), (172, 204, 170), (110, 110, 110)]


def subject_pie(g, data, x0, x1, y0, y1, u):
    """과목별 공부 시간 원그래프 (기록 처음부터 전체). 작은 과목은 '기타'로 묶는다."""
    subj = sorted(((v, k) for k, v in (data.get("subj") or {}).items() if v > 0), reverse=True)
    total = sum(v for v, _ in subj)
    if not total:
        return
    main = [(v, k) for v, k in subj if v / total >= 0.03][:7]   # 3%가 안 되는 과목은 그리지 않는다 ("기타" 없음)
    shown = sum(v for v, _ in main)
    f_t, f_l = font(SANS, int(24 * u)), font(SANS, int(26 * u))
    # 크기는 정해 두고, 아래쪽 끝(y1)에 붙여 놓는다. 위쪽 한계(y0)에 닿으면 그만큼 작아진다.
    d = min((x1 - x0) * 0.42, y1 - y0 - 44 * u)
    top = y1 - d
    box = (x0, top, x0 + d, top + d)
    a = -90.0
    for i, (v, k) in enumerate(main):
        b = a + v / shown * 360
        g.pieslice(box, a, b, fill=PIE_COLORS[i % len(PIE_COLORS)], outline=PAPER, width=max(2, int(2 * u)))
        a = b
    lx, lh = x0 + d + 26 * u, min(42 * u, d / max(len(main), 1))
    ly = top + (d - lh * len(main)) / 2
    for i, (v, k) in enumerate(main):
        cy = ly + lh * (i + 0.5)
        g.rectangle((lx, cy - 9 * u, lx + 18 * u, cy + 9 * u), fill=PIE_COLORS[i % len(PIE_COLORS)])
        g.text((lx + 28 * u, cy), k, font=f_l, fill=INK, anchor="lm")


def lectures(today):
    """앱(app/index.html)의 방학 강의 일정표를 읽어 [(날짜, 과목, 번호)] 로 돌려준다. 일정표는 앱 한 곳에만 둔다."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "index.html")
    with open(path, encoding="utf-8") as f:
        block = re.search(r"const LEC_PLAN = \{(.*?)\n\};", f.read(), re.S).group(1)
    out = []
    for m, d, a, b, c in re.findall(r"'(\d+)/(\d+)':\['([^']*)','([^']*)','([^']*)'\]", block):
        day = datetime.date(2026 if int(m) == 12 else 2027, int(m), int(d))
        out += [(day, s, n) for s, nums in zip(("확통", "미적Ⅱ", "화학"), (a, b, c)) for n in nums.split()]
    return out


def today_table(g, data, today, L, y, u):
    """오늘 시간표(학교 수업은 빼고 공부·학원·운동만)."""
    dow = "월화수목금토일"[today.weekday()]
    rows = [p for p in data.get("weekly", []) if p["dow"] == dow and p["k"] != "school"]
    rows += [p for p in data.get("plan", []) if p["d"] == today.isoformat()]
    if not rows:
        return y
    fh, fi = font(SANS, int(34 * u)), font(SERIF, int(42 * u))
    y += 62 * u
    g.text((L, y), "오늘 시간표", font=fh, fill=INK_SOFT, anchor="ls")
    for p in sorted(rows, key=lambda p: p["s"]):
        y += 62 * u
        g.text((L, y), f'{p["s"]}~{p["e"]}', font=fi, fill=INK_SOFT, anchor="ls")
        g.text((L + 270 * u, y), p["t"], font=fi, fill=INK, anchor="ls")
    return y + 24 * u


def today_study(g, data, today, L, R, y, u):
    """오늘 들을 강의와 이번 주에 밀린 강의. 끝낸 것은 흐리게 줄을 긋는다."""
    done = set(data.get("lec_done") or [])
    monday = today - datetime.timedelta(days=today.weekday())
    all_ = lectures(today)
    now = [x for x in all_ if x[0] == today]
    late = [x for x in all_ if x[0] < today and f"{x[1]}:{x[2]}" not in done]
    fh, fi = font(SANS, int(34 * u)), font(SERIF, int(52 * u))
    for title, rows in (("오늘 공부", now), ("밀린 강의", [x for x in late if x[0] >= monday] or late[-4:])):
        if not rows:
            continue
        y += 62 * u
        g.text((L, y), title, font=fh, fill=INK_SOFT, anchor="ls")
        for day, subj, n in rows:
            y += 74 * u
            text = f"{subj} {n}강"
            over = f"{subj}:{n}" in done
            g.text((L, y), text, font=fi, fill=INK_SOFT if over else INK, anchor="ls")
            if over:
                g.line([(L, y - 18 * u), (L + text_w(g, text, fi), y - 18 * u)], fill=INK_SOFT, width=max(1, int(3 * u)))
        y += 24 * u
    return y


def draw(data, today, W, H, out, todo_scale=1.0, top_empty=TOP_EMPTY, bottom_empty=BOTTOM_EMPTY, pie_top=0.05):
    # 저장소에 PAUSE 파일이 있으면 아무것도 그리지 않은 빈 화면을 만든다 (잠시 쉬고 싶을 때). 지우면 다시 그린다.
    paused = os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "PAUSE"))
    u = W / 1080
    im = Image.new("RGB", (W * SS, H * SS), PAPER)
    g = ImageDraw.Draw(im)
    u *= SS
    if paused:   # 쉬는 중에는 D-day와 오늘 공부만 그린다
        margin = 48 * u
        y, _ = header(g, data, today, W * SS, margin, W * SS - margin, H * SS * top_empty, u)
        y = today_study(g, data, today, margin, W * SS - margin, y, u)
        today_table(g, data, today, margin, y, u)
        im.resize((W, H), Image.LANCZOS).save(out)
        return
    if BACKDROP:
        BACKDROP(g, W * SS, H * SS, u)
    W, H = W * SS, H * SS

    margin, axis = 46 * u, 50 * u
    L, R = margin, W - margin
    grid_l = L + axis
    col = (R - grid_l) / 7
    y0 = H * top_empty
    y, dday_end = header(g, data, today, W, L, R, y0, u)
    # 오늘 강의와 이번 주 밀린 강의도 할 일 칸에 함께 적는다.
    done_l = set(data.get("lec_done") or [])
    monday_l = today - datetime.timedelta(days=today.weekday())
    lec = [{"d": "", "t": f"{s} {n}강"} for d, s, n in lectures(today) if monday_l <= d <= today and f"{s}:{n}" not in done_l]
    data = dict(data, todos=lec + data.get("todos", []))
    todo_top = todo_list(g, data, today, dday_end, R, y0, u, todo_scale)

    _n = datetime.datetime.now(KST)
    now_h = _n.hour + _n.minute / 60
    monday = today - datetime.timedelta(days=today.weekday())
    dates = [monday + datetime.timedelta(days=i) for i in range(7)]
    f_head, f_date = font(BOLD, int(32 * u)), font(SANS, int(23 * u))
    for i, d in enumerate(dates):
        cx = grid_l + col * (i + 0.5)
        name, md_ = WD[i], f" {d.month}/{d.day}"
        color = (40, 80, 170) if i == 5 else (196, 52, 44) if i == 6 else INK  # 달력처럼 토 파랑, 일 빨강
        f_md = font(SANS, int(24 * u))
        tw = text_w(g, name, f_head) + text_w(g, md_, f_md)
        if i >= 5:  # 주말 머리칸에 연한 색
            g.rectangle((grid_l + col * i + 2 * u, y - 14 * u, grid_l + col * (i + 1) - 2 * u, y + 104 * u),
                        fill=HEAD_BLUE if i == 5 else HEAD_RED)
        g.text((cx - tw / 2, y - 6 * u), name, font=f_head, fill=color)
        g.text((cx - tw / 2 + text_w(g, name, f_head), y + 2 * u), md_, font=f_md, fill=INK_SOFT)
        # 날짜 대신 그날 기준 시험까지 남은 기간을 대분수(-5 5/7)로 적는다.
        exam = data.get("exam")
        left = (datetime.date.fromisoformat(exam["date"]) - d).days if exam else -1
        if left >= 0:
            w, r = divmod(left, 7)
            whole = f"-{w}" if w or not r else "-"
            fw_ = font(SERIF, int(40 * u))
            ww = text_w(g, whole, fw_)
            frac_w = max(text_w(g, str(r), f_date), text_w(g, "7", f_date)) + 6 * u if r else 0
            x0 = cx - (ww + (6 * u + frac_w if r else 0)) / 2
            mid = y + 70 * u
            g.text((x0, mid), whole, font=fw_, fill=INK_SOFT, anchor="lm")
            if r:
                fx = x0 + ww + 6 * u
                g.text((fx + frac_w / 2, mid - 4 * u), str(r), font=f_date, fill=INK_SOFT, anchor="md")
                g.line((fx, mid, fx + frac_w, mid), fill=INK_SOFT, width=max(2, int(2 * u)))
                g.text((fx + frac_w / 2, mid + 2 * u), "7", font=f_date, fill=INK_SOFT, anchor="ma")
        if d == today:
            # 오늘은 대분수 밑에 빨간 선
            g.line((grid_l + col * i + 8 * u, y + 108 * u, grid_l + col * (i + 1) - 8 * u, y + 108 * u),
                   fill=(196, 52, 44), width=max(3, int(5 * u)))
    top = y + 118 * u

    foot_h = 96 * u
    total_h = 50 * u
    bottom = H * (1 - bottom_empty) - foot_h - total_h
    hour = (bottom - top) / 24
    Y = lambda h: top + hour * h
    X = lambda i: grid_l + col * i

    # 눈금: 1시간 얇게, 6시간 진하게
    f_axis = font(SANS, int(22 * u))
    for h in range(25):
        strong = h % 12 == 0  # 위아래 테두리와 낮 12시만 진하게
        g.line((grid_l, Y(h), R, Y(h)), fill=RULE_STRONG if strong else RULE,
               width=max(1, int((2 if strong else 1) * u)))
        if True:  # 모든 시각을 적는다 (12 1 2 ... 11 12 ... 12)
            # 시각 글자는 해당 줄 높이의 가운데에 맞춘다.
            g.text((grid_l - 10 * u, Y(h)), str(h % 12 or 12), font=f_axis, fill=INK_SOFT, anchor="rm")
            if True:  # 오른쪽도 1시간 단위로 적는다
                g.text((R + 10 * u, Y(h)), str(h % 12 or 12), font=f_axis, fill=INK_SOFT, anchor="lm")
    for i in range(8):
        g.line((X(i), top, X(i), bottom), fill=RULE_STRONG, width=max(1, int(2 * u)))

    # 기록과 일정
    pad = 1.2 * u   # 칸 칠은 세로줄 안쪽까지 꽉 채운다 (줄이 보일 만큼만 비움)
    gap = 0         # 기록 칸은 위아래도 붙여서 칠한다. 이어진 칸은 아래 얇은 선으로 구분
    gap_plan = 1 * u  # 연한 계획 칸은 서로 붙어 보이지 않게 살짝만 띄운다
    week_study, sleep_hours, sleep_days = 0, 0, 0
    totals = []
    for i, d in enumerate(dates):
        rec = data["days"].get(d.isoformat(), {})
        spent = 0
        for s, e in rec.get("sleep", []):
            box = (X(i) + pad, Y(hours(s)) + gap, X(i + 1) - pad, Y(hours(e)) - gap)
            g.rectangle(box, fill=SLEEP_FILL)
        # 잠이 자정을 넘어 다음 날까지 이어지면, 이어진 잠 전부를 깬 날(다음 날)의 수면으로 센다.
        prev_rec = data["days"].get((d - datetime.timedelta(days=1)).isoformat(), {})
        next_rec = data["days"].get((d + datetime.timedelta(days=1)).isoformat(), {})
        night = sum(hours(e) - hours(s) for s, e in rec.get("sleep", []))
        if starts_at_midnight(next_rec):
            night -= tail_sleep(rec)
        if starts_at_midnight(rec):
            night += tail_sleep(prev_rec)
        sleep_hours += night
        if night > 0:
            sleep_days += 1
        for s, e, kind, name in rec.get("blocks", []):
            a, b = hours(s), hours(e)
            fill, ink = (BLUE_FILL, BLUE) if kind == "study" else (RED_FILL, RED)
            box = (X(i) + pad, Y(a) + gap, X(i + 1) - pad, Y(b) - gap)
            g.rectangle(box, fill=fill)
            box_text(g, box, name, ink, u)
            if kind == "study":
                spent += b - a
        # 이어 붙은 칸 사이에 구분선을 긋는다.
        ends = {e for _, e in rec.get("sleep", [])} | {e for _, e, _, _ in rec.get("blocks", [])}
        for s, _, _, _ in rec.get("blocks", []):
            if s in ends:
                g.line((X(i) + pad, Y(hours(s)), X(i + 1) - pad, Y(hours(s))), fill=(150, 150, 150), width=max(1, int(1 * u)))
        # 자기 전 새벽 공부(0시~첫 잠 시작, 첫 잠이 6시 이전)는 전날 공부 시간으로 센다.
        spent += early_study(data["days"].get((d + datetime.timedelta(days=1)).isoformat(), {})) - early_study(rec)
        totals.append(spent if d <= today else None)
        week_study += spent if d <= today else 0

        # 지나지 않은 날(오늘 포함)의 남은 일정만 흐리게
        if d >= today:
            off = any(a <= d.isoformat() <= b for a, b in data.get("noschool", []))   # 방학에는 학교 시간표를 그리지 않는다
            weekly = [p for p in data.get("weekly", []) if p["dow"] == WD[i] and not (off and p["k"] == "school")]
            dated = [p for p in data.get("plan", []) if p["d"] == d.isoformat()]
            done = [(hours(s), hours(e)) for s, e, _, _ in rec.get("blocks", [])]
            skips = [(hours(s), hours(e)) for s, e in rec.get("skips", [])]
            for p in weekly + dated:
                a0, b0 = hours(p["s"]), hours(p["e"])
                # 오늘은 이미 끝난 시간의 일정을 지운다.
                if d == today and b0 <= now_h:
                    continue
                # 이미 칠한 시간, 지우개로 지운 시간, (반복 일정이면) 그날 따로 칠한 할 일과 겹치는 부분은 빼고 남은 조각만 그린다.
                # 그래야 글자가 다른 칸에 덮여 잘리지 않는다.
                cut = sorted(done + skips + ([(hours(q["s"]), hours(q["e"])) for q in dated] if p in weekly else []))
                pieces, cur = [], a0
                for ss, se in cut:
                    if se <= cur or ss >= b0:
                        continue
                    if ss > cur:
                        pieces.append((cur, ss))
                    cur = max(cur, se)
                if cur < b0:
                    pieces.append((cur, b0))
                for a, b in pieces:
                    box = (X(i) + pad, Y(a) + gap_plan, X(i + 1) - pad, Y(b) - gap_plan)
                    g.rectangle(box, fill=BLUE_PLAN if p.get("k") == "study" else SCHOOL_PLAN if p.get("k") == "school" else RED_PLAN)
                    box_text(g, box, p["t"], INK_SOFT, u)

    # 각 날짜 아래 하루 공부 합계
    f_total = font(BOLD, int(32 * u))
    f_pavg = font(SANS, int(22 * u))
    def planned(d):
        """연한 할 일 칸 중 공부 칸 시간: 할 일로 칠한 칸 + 주간 시간표가 깔아 주는 칸(학원, 운동 뒤 공부).
        이미 칠한 칸과 지우개로 지운 칸은 빼고, 오늘은 지금 이후 남은 칸만 센다. 15분 칸 단위로 기록장과 같은 규칙."""
        slot = lambda t: round(hours(t) * 4)
        cells = [""] * 96
        rec = data["days"].get(d.isoformat(), {})
        for s_, e_ in rec.get("sleep", []):
            for k in range(slot(s_), slot(e_)): cells[k] = "done"
        for s_, e_, _, _ in rec.get("blocks", []):
            for k in range(slot(s_), slot(e_)): cells[k] = "done"
        for s_, e_ in rec.get("skips", []):
            for k in range(slot(s_), slot(e_)): cells[k] = "skip"
        for p in data.get("plan", []):
            if p["d"] == d.isoformat():
                for k in range(slot(p["s"]), slot(p["e"])):
                    if not cells[k]: cells[k] = p.get("k") or "other"
        for p in data.get("weekly", []):
            if p["dow"] == WD[d.weekday()]:
                for k in range(slot(p["s"]), slot(p["e"])):
                    if not cells[k]: cells[k] = p.get("k") or "other"
        start = int(now_h * 4) if d == today else 0
        return sum(1 for k in range(start, 96) if cells[k] == "study") / 4
    for i, t in enumerate(totals):
        d = dates[i]
        note = data.get("notes", {}).get(d.isoformat(), []) if d >= today else []
        plan_h = planned(d) if d >= today else 0
        if plan_h and not note:
            t = t or 0
        if note:
            s = note[0] + (f"+{len(note) - 1}" if len(note) > 1 else "")
            size = 28
            while text_w(g, s, font(BOLD, int(size * u))) > col - 8 * u and size > 16:
                size -= 2
            f_note = font(BOLD, int(size * u))
            g.text((X(i) + (col - text_w(g, s, f_note)) / 2, bottom + 8 * u), s, font=f_note, fill=RED)
        elif t is not None:
            s = label(t) if d <= today else ""   # 앞으로 올 날은 예정 시간만
            # 할 일로 공부를 칠해 두었으면 옆에 작게 "→다 하면 될 하루 공부 시간"
            pa = f"→{label(t + plan_h)}" if plan_h else ""
            if not s:
                s, pa = pa, ""   # 앞으로 올 날은 →시간만, 같은 작은 글씨로
            # 칸 폭을 넘으면 두 글자를 함께 줄인다
            k = 1.0
            while True:
                ft, fp = font(BOLD, int(32 * u * k)), font(SANS, int(22 * u * k))
                w1, w2 = text_w(g, s, ft), text_w(g, pa, fp) if pa else 0
                if w1 + (4 * u + w2 if pa else 0) <= col - 10 * u or k < 0.6:
                    break
                k -= 0.05
            x = X(i) + (col - (w1 + (4 * u + w2 if pa else 0))) / 2
            g.text((x, bottom + 34 * u), s, font=fp if s.startswith("→") else ft, fill=INK_SOFT if s.startswith("→") else BLUE, anchor="ls")
            if pa:
                g.text((x + w1 + 4 * u, bottom + 34 * u), pa, font=fp, fill=INK_SOFT, anchor="ls")

    # 하루 평균 공부는 전날까지의 평균이다 (오늘은 아직 끝나지 않았으므로 뺀다). 월요일에는 지난 날이 없어 '–'.
    prior = [t for t in totals[:today.weekday()] if t is not None]
    stats = [("주간 공부", label(week_study)),
             ("하루 평균 공부", label(sum(prior) / len(prior)) if prior else "–"),
             ("평균 수면", label(sleep_hours / sleep_days) if sleep_days else "–")]
    footer(g, stats, L, R, bottom + total_h, u)
    im.resize((W // SS, H // SS), Image.LANCZOS).save(out, optimize=True)


if __name__ == "__main__":
    base = os.path.dirname(os.path.abspath(__file__))
    # 환경변수 WALL_SUFFIX가 있으면 data_new.json -> phone_new.png처럼 이름을 구분한다(새 시스템 시험용).
    sfx = os.environ.get("WALL_SUFFIX", "")
    with open(os.path.join(base, f"data{sfx}.json"), encoding="utf-8") as f:
        data = json.load(f)
    today = datetime.datetime.now(KST).date()
    draw(data, today, 1080, 2340, os.path.join(base, f"phone{sfx}.png"), todo_scale=1.2,
         top_empty=0.28, bottom_empty=0.10,  # 폰만 위아래 여백을 줄여 세로로 늘림
         pie_top=0.19)  # 폰은 큰 날짜·시계가 위쪽 오른편까지 차지하므로 원그래프를 그 아래에만 그린다
    draw(data, today, 1200, 1920, os.path.join(base, f"tablet{sfx}.png"),
         top_empty=0.235, bottom_empty=0.07)  # 태블릿도 위아래 여백을 줄여 세로로 늘림
