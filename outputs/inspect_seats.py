"""Open the SJTU site in Chrome for manual authentication and inspect UI labels."""
from pathlib import Path
import os
import re
import sys
import time
from urllib.parse import urlsplit

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "work" / "pw"))
from playwright.sync_api import sync_playwright

url = "https://libseat.sjtu.edu.cn/#/ic/home"
with sync_playwright() as pw:
    context = pw.chromium.launch_persistent_context(
        Path(os.environ["LOCALAPPDATA"]) / "SJTUSeatBrowser",
        channel="chrome", headless=False,
    )
    page = context.pages[0]
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        previous = None
        for _ in range(600):
            if page.is_closed():
                break
            host = urlsplit(page.url).hostname
            labels = []
            if host == "libseat.sjtu.edu.cn":
                labels = page.get_by_text(
                    re.compile(r"^(主馆|登录|座位预约|预约管理|.*C200.*|统一身份认证)$")
                ).all_text_contents()
            state = (host, [label for label in labels if len(label) < 60])
            if state != previous:
                print(state, flush=True)
                previous = state
            time.sleep(2)
    finally:
        context.close()
