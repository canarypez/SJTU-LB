import ctypes
from ctypes import wintypes
import json,os,tempfile
from pathlib import Path
from urllib.parse import urlsplit
STORE=Path(os.environ['LOCALAPPDATA'])/'SJTUSeatPlanner'/'account.dpapi'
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


def fill_if_needed(page):
    url=urlsplit(page.url)
    if url.scheme=='https' and url.netloc=='jaccount.sjtu.edu.cn' and url.path.startswith('/jaccount/jalogin'):
        credentials=load()
        if credentials:page.evaluate(FILL_CREDENTIALS,credentials)
