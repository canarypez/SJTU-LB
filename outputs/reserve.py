"""Run one release and monitor that booking date if the release attempt fails."""
import logging
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timedelta

from seat_policy import Attempts, BEIJING, END, PRIORITY, WEEKDAY_START, booking_date
from jaccount_fill import fill_if_needed

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "work" / "pw"))
from playwright.sync_api import expect, sync_playwright

HOME = "https://libseat.sjtu.edu.cn/#/ic/home"
ROOMS = [("中区M", "C200-中区（M）", "LC2-M-"), ("西区", "C200-西区（W）", "LC2-W-")]
PUBLIC = getattr(sys, "frozen", False)
DATA = Path(os.environ["LOCALAPPDATA"])/"SJTUSeatPlanner" if PUBLIC else ROOT/"work"
DATA.mkdir(parents=True, exist_ok=True)
STATE = DATA / "attempts.sqlite"


def enter(page, url):
    page.goto(url, wait_until="domcontentloaded")
    marker=page.get_by_text("上海交通大学图书馆座位预约系统", exact=True).filter(visible=True)
    deadline=time.monotonic()+300
    while not marker.first.is_visible():
        if time.monotonic() >= deadline:
            raise TimeoutError("等待登录超时")
        fill_if_needed(page)
        page.wait_for_timeout(500)


def set_time(page, field, value):
    if field.input_value() != value:
        field.click()
        page.get_by_text(value, exact=True).filter(visible=True).click(timeout=5000)
    if field.input_value() != value:
        raise ValueError("时段未生效")


def records(page, day):
    enter(page, HOME)
    page.get_by_text("个人中心", exact=True).filter(visible=True).click()
    page.get_by_text("预约编号", exact=True).filter(visible=True).wait_for()
    # The user's table has existing history. Wait for rows, not the header/loading state.
    page.locator("tr").filter(has_text="详细").first.wait_for()
    return [t for t in page.locator("tr:visible").all_inner_texts()
            if f"开始: {day}" in t and re.search(r"未开始|已开始|已暂离", t)]


GATE = re.compile(r"请.{0,12}22[:：]00.{0,4}后.{0,8}预约")
TAKEN = re.compile(r"座位已被预约|该座位已被抢|该时段已被预约|所选时段已被占用")


def now_bj():
    return datetime.now(BEIJING)


def sleep_until(when):
    time.sleep(max(0, (when-now_bj()).total_seconds()))


def select_day(page, day):
    field = page.locator(".seatOperation .el-date-editor--date input:visible")
    expect(field).to_have_value(re.compile(r"^\d{4}-\d{2}-\d{2}$"))
    if field.input_value() != str(day):
        field.click()
        panel = page.locator(".el-date-picker:visible")
        labels = panel.locator(".el-date-picker__header-label")
        year, month = (int(re.search(r"\d+", label).group()) for label in labels.all_inner_texts())
        offset = (day.year-year)*12 + day.month-month
        if abs(offset) > 1:
            raise ValueError("日历月份与目标相距超过一个月")
        if offset:
            panel.get_by_role("button", name="下个月" if offset > 0 else "上个月", exact=True).click()
        expect(labels.nth(0)).to_have_text(re.compile(rf"^{day.year}\s*年$"))
        expect(labels.nth(1)).to_have_text(re.compile(rf"^{day.month}\s*月$"))
        cell = panel.locator("td:not(.disabled):not(.prev-month):not(.next-month)").get_by_text(str(day.day), exact=True)
        cell.click(timeout=1500)
        expect(field).to_have_value(str(day))
        expect(panel).to_be_hidden()
        logging.info("座位图日期已切换至 %s", day)
    return field


def prepare(page, day, start, excluded, middle_only=False):
    for region, label, prefix in ROOMS[:1] if middle_only else ROOMS:
        room_id = "39" if region == "中区M" else "40"
        url = HOME.replace("home", "seatPredetermine/" + room_id)
        if page.url == url:
            page.reload(wait_until="domcontentloaded")
        else:
            enter(page, url)
        page.get_by_placeholder("请选择开始时间").wait_for()
        page.get_by_text(label, exact=True).filter(visible=True).wait_for()
        date_field = select_day(page, day)
        set_time(page, page.get_by_placeholder("请选择开始时间"), start)
        set_time(page, page.get_by_placeholder("请选择结束时间"), END)
        page.locator(".draggable[title]").first.wait_for()
        page.wait_for_load_state("networkidle", timeout=12000)
        green = page.locator(".status_wrapper .free").evaluate("x=>getComputedStyle(x,'::before').backgroundColor")
        if green != "rgb(80, 172, 51)":
            raise ValueError("空闲图例已改变")
        available = page.locator(".draggable[title]:visible").evaluate_all(
            "(xs,color)=>xs.filter(x=>getComputedStyle(x).backgroundColor===color).map(x=>x.title)", green)
        seat = next((prefix+n for r,n in PRIORITY if r == region and prefix+n in available and prefix+n not in excluded), None)
        if seat is None:
            continue
        if date_field.input_value() != str(day):
            raise ValueError("座位图日期已改变")
        if middle_only and seat != "LC2-M-071":
            return None
        page.get_by_title(seat, exact=True).click()
        notice = page.get_by_role("dialog").filter(has_text="图书馆座位预约须知")
        form = page.locator(".el-dialog:visible").filter(has_text="申请预约")
        gate = page.get_by_text(GATE).filter(visible=True)
        notice.or_(form).or_(gate).first.wait_for()
        if gate.count():
            raise ValueError("网站尚未放号")
        if notice.is_visible():
            notice.get_by_role("button", name="确认", exact=True).click()
        form.wait_for()
        form.get_by_text("主馆二楼/"+seat, exact=True).wait_for()
        form.get_by_text(str(day), exact=True).wait_for()
        fields = form.locator("input:visible")
        if fields.count() != 2:
            raise ValueError("申请表时段结构变更")
        set_time(page, fields.first, start)
        set_time(page, fields.last, END)
        if [f.input_value() for f in fields.all()] != [start, END]:
            raise ValueError("提交前时段不符")
        return seat, form
    return None


def submit(page, db, day, start, prepared, deadline, excluded):
    seat, form = prepared
    if not form.is_visible() or not form.get_by_text(str(day), exact=True).is_visible():
        return False
    fields = form.locator("input:visible")
    if ([f.input_value() for f in fields.all()] != [start, END]
            or not form.get_by_text("主馆二楼/"+seat, exact=True).is_visible()):
        return False
    if now_bj() >= deadline or not db.begin_submit(day):
        return False
    form.get_by_text("提交", exact=True).click(timeout=1500)
    # Only explicit refusals release the submission lock. Ambiguous results keep it.
    for _ in range(12):
        taken = page.get_by_text(TAKEN).filter(visible=True).count()
        if taken or page.get_by_text(GATE).filter(visible=True).count():
            if taken:
                excluded.add(seat)
            db.reconcile(day, False, int(time.time()))
            page.reload(wait_until="domcontentloaded")
            return False
        page.wait_for_timeout(200)
    orders = page.context.new_page()
    try:
        for delay in (0, 5, 15, 60, 120):
            page.wait_for_timeout(delay * 1000)
            if any(seat in row and f"开始: {day} {start}" in row and f"结束: {day} {END}" in row
                   for row in records(orders, day)):
                db.reconcile(day, True, int(time.time()))
                logging.info("订单已核实 %s %s %s–%s", day, seat, start, END)
                return True
            page.bring_to_front()
            taken = page.get_by_text(TAKEN).filter(visible=True).count()
            if taken or page.get_by_text(GATE).filter(visible=True).count():
                if taken:
                    excluded.add(seat)
                db.reconcile(day, False, int(time.time()))
                page.reload(wait_until="domcontentloaded")
                return False
    finally:
        orders.close()
    logging.warning("提交结果待核对，停止重复提交")
    return True


def run(page, day=None):
    logging.basicConfig(filename=ROOT / "work" / "reservation.log", level=logging.INFO,
                        encoding="utf-8", format="%(asctime)s %(message)s")
    if day is None:
        day = booking_date(now_bj())
    planned_start = WEEKDAY_START[day.weekday()]
    if planned_start is None:
        return
    db = Attempts(STATE)
    midnight = datetime.combine(day, datetime.min.time(), tzinfo=BEIJING)
    release = midnight - timedelta(hours=2)
    cutoff = release + timedelta(minutes=1)
    excluded = set()
    prepared = None
    page.set_default_timeout(3500)
    if cutoff <= now_bj() < midnight:
        try:
            enter(page, HOME)
        except Exception as exc:
            logging.info("等待人工认证 %s", type(exc).__name__)
    if now_bj() < release:
        try:
            if records(page, day):
                return
            prepared = prepare(page, day, planned_start, excluded, middle_only=True)
        except Exception as exc:
            logging.info("预热等待放号 %s", type(exc).__name__)
        sleep_until(release)
    while True:
        now = now_bj()
        if cutoff <= now < midnight:
            sleep_until(midnight)
            excluded.clear()
            continue
        if now.date() > day or (now.date() == day and now.strftime("%H:%M") >= "21:29"):
            return
        burst = now < cutoff
        interval = 2 if burst else 120
        start = planned_start if burst else max(planned_start, (now+timedelta(minutes=2)).strftime("%H:%M"))
        status = db.db.execute("SELECT status FROM attempts WHERE day=?", (str(day),)).fetchone()
        if status and status[0] != "poll":
            return
        if db.claim_poll(day, int(now.timestamp()), interval):
            try:
                if not burst and records(page, day):
                    return
                candidate = prepared or prepare(page, day, start, excluded)
                prepared = None
                if candidate and submit(page, db, day, start, candidate,
                                        cutoff if burst else now+timedelta(minutes=2), excluded):
                    return
            except Exception as exc:
                prepared = None
                logging.warning("页面操作未完成 %s", type(exc).__name__)
        if burst:
            sleep_until(min(cutoff, now+timedelta(seconds=interval)))
        else:
            excluded.clear()
            sleep_until(now+timedelta(seconds=interval))


if __name__ == "__main__":
    # Once the local GUI calendar is configured, its worker owns nightly releases.
    if (DATA/'presets.sqlite').exists():
        from calendar_rules import connect
        calendar_db=connect(DATA)
        configured=calendar_db.execute('SELECT 1 FROM automation WHERE id=1').fetchone()
        calendar_db.close()
        if configured:sys.exit(0)
    target_day = booking_date(now_bj())
    if WEEKDAY_START[target_day.weekday()] is None:
        sys.exit(0)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(Path(os.environ["LOCALAPPDATA"]) / "SJTUSeatBrowser",
                                                     channel="chrome", headless=False)
        try:
            run(ctx.pages[0], target_day)
        finally:
            ctx.close()
