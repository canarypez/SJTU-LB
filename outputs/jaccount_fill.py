"""Local jAccount form filling for the library browser sessions."""
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit
import urllib.request
import uuid

STORE = Path(os.environ["LOCALAPPDATA"]) / "SJTUSeatGUI-settings" / "account.dpapi"
if getattr(__import__('sys'), 'frozen', False):
    STORE = Path(os.environ["LOCALAPPDATA"]) / "SJTUSeatPlanner" / "account.dpapi"

# Online ResNet captcha solver used by canarypez/SJTU-jAccount-quicklylogin.
SOLVER = "https://geek.sjtu.edu.cn/captcha-solver/"
CAPTCHA_TRIES = 3
SOLVER_TIMEOUT = 6
AUTO_SUBMIT = True  # False: 只填验证码，由用户自己点登录
_solver_retry_after = 0.0


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def protect(data, decrypt=False):
    buf = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buf))
    result = Blob()
    api = ctypes.windll.crypt32
    call = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def save(user, password):
    encrypted = protect(json.dumps([user.strip(), password]).encode())
    STORE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=STORE.parent, delete=False) as tmp:
        tmp.write(encrypted)
    try:
        os.replace(tmp.name, STORE)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def load():
    try:
        return json.loads(protect(STORE.read_bytes(), decrypt=True))
    except (OSError, ValueError):
        return None


FILL_CREDENTIALS = """([user,password])=>{
    if (location.origin !== 'https://jaccount.sjtu.edu.cn' ||
        !location.pathname.startsWith('/jaccount/jalogin') || window !== top) return;
    const u=document.querySelector('#input-login-user'), p=document.querySelector('#input-login-pass');
    if (!u || !p || p.type!=='password' || p.dataset.libraryFilled) return;
    if ((u.value && u.value!==user) || p.value) return;
    p.dataset.libraryFilled='1';
    for (const [field,value] of [[u,user],[p,password]]) {
        field.value=value;
        field.dispatchEvent(new Event('input',{bubbles:true}));
        field.dispatchEvent(new Event('change',{bubbles:true}));
    }
}"""

# Extract the captcha image only when it is safe to solve again. A wrong code
# makes jAccount refresh the image and clear the input, so the next poll picks
# up a fresh captcha. The counter lives on `window` and survives those
# refreshes but not a successful navigation.
READ_CAPTCHA = """()=>{
    const warn=document.querySelector('#div_warn');
    if (warn && getComputedStyle(warn).display!=='none' &&
        /密码|password|锁定|lock/i.test(warn.innerText||'')) return {state:'blocked'};
    if ((window.__sjtuCaptchaTries||0) >= %d) return {state:'limit'};
    const img=document.querySelector('#captcha-img'), input=document.querySelector('#input-login-captcha');
    if (!img || !input) return {state:'none'};
    if (input.value && input.value.trim().length>=4) return {state:'filled'};
    if (!img.complete || !img.naturalWidth) return {state:'loading'};
    const canvas=document.createElement('canvas');
    canvas.width=110; canvas.height=40;
    try { canvas.getContext('2d').drawImage(img,0,0); }
    catch (e) { return {state:'tainted'}; }
    return {state:'ok', image:canvas.toDataURL('image/jpeg')};
}""" % CAPTCHA_TRIES

SUBMIT_CAPTCHA = """([code,submit])=>{
    const input=document.querySelector('#input-login-captcha');
    if (!input) return false;
    input.value=code;
    input.dispatchEvent(new Event('input',{bubbles:true}));
    input.dispatchEvent(new Event('change',{bubbles:true}));
    window.__sjtuCaptchaTries=(window.__sjtuCaptchaTries||0)+1;
    if (submit && document.activeElement && document.activeElement.blur) document.activeElement.blur();
    const btn=submit && document.querySelector('#submit-password-button');
    if (btn) setTimeout(()=>btn.click(),350);
    return true;
}"""


def _decode_data_url(data_url):
    header, _, payload = data_url.partition(",")
    if not header.startswith("data:image/") or not payload:
        return None
    try:
        return base64.b64decode(payload)
    except (ValueError, TypeError):
        return None


def _solve_captcha(image):
    boundary = "----SJTUSeat" + uuid.uuid4().hex
    body = (
        f'--{boundary}\r\n'
        'Content-Disposition: form-data; name="image"; filename="captcha.jpg"\r\n'
        'Content-Type: image/jpeg\r\n\r\n'
    ).encode() + image + f'\r\n--{boundary}--\r\n'.encode()
    request = urllib.request.Request(SOLVER, data=body, method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": "Mozilla/5.0",
    })
    try:
        with urllib.request.urlopen(request, timeout=SOLVER_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    code = str(payload.get("result") or "").strip()
    return code if re.fullmatch(r"[0-9A-Za-z]{4,6}", code) else None


def fill_if_needed(page):
    global _solver_retry_after
    url = urlsplit(page.url)
    if url.scheme != 'https' or url.netloc != 'jaccount.sjtu.edu.cn' or not url.path.startswith('/jaccount/jalogin'):
        return
    credentials = load()
    if not credentials:
        return
    page.evaluate(FILL_CREDENTIALS, credentials)
    captcha = page.evaluate(READ_CAPTCHA)
    if not captcha or captcha.get("state") != "ok" or time.monotonic() < _solver_retry_after:
        return
    image = _decode_data_url(captcha.get("image") or "")
    if not image:
        return
    code = _solve_captcha(image)
    if not code:
        _solver_retry_after = time.monotonic() + 10
        return
    page.evaluate(SUBMIT_CAPTCHA, [code, AUTO_SUBMIT])
