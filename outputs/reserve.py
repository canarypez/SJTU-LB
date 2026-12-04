"""Run one release and monitor that booking date if the release attempt fails."""
import logging
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timedelta

from seat_policy import BEIJING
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


