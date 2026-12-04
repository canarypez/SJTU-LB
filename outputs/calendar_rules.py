"""Per-user calendar for the nightly reservation release."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from xml.etree import ElementTree as ET
import tkinter as tk
from tkinter import ttk, messagebox


def connect(folder):
    db=sqlite3.connect(folder/'presets.sqlite',timeout=8)
    db.execute("CREATE TABLE IF NOT EXISTS automation(id INTEGER PRIMARY KEY, rules TEXT NOT NULL)")
    return db


def settings(db):
    row=db.execute("SELECT rules FROM automation WHERE id=1").fetchone()
    return json.loads(row[0]) if row else dict(enabled=False,week=[None]*7,exceptions={})


def resolve(config,day):
    if config['enabled']:
        return config['exceptions'].get(day.isoformat(),config['week'][day.weekday()])


def register(folder):
    # Include the data location in the name so separate Windows users and editions do not collide.
    name='SJTU Seat Planner '+hashlib.sha256(str(folder.resolve()).lower().encode()).hexdigest()[:16]
    task=ET.Element('Task',version='1.2',xmlns='http://schemas.microsoft.com/windows/2004/02/mit/task')
    trigger=ET.SubElement(ET.SubElement(task,'Triggers'),'CalendarTrigger')
    ET.SubElement(trigger,'StartBoundary').text='2026-01-01T21:55:00+08:00'
    ET.SubElement(ET.SubElement(trigger,'ScheduleByDay'),'DaysInterval').text='1'
    principal=ET.SubElement(ET.SubElement(task,'Principals'),'Principal',id='User')
    sid=subprocess.check_output(['whoami','/user','/fo','csv','/nh'],creationflags=subprocess.CREATE_NO_WINDOW)
    import re
    ET.SubElement(principal,'UserId').text=re.search(rb'S-1-[0-9-]+',sid).group().decode()
    ET.SubElement(principal,'LogonType').text='InteractiveToken'
    opts=ET.SubElement(task,'Settings')
    for key,val in [('MultipleInstancesPolicy','IgnoreNew'),('DisallowStartIfOnBatteries','false'),('StopIfGoingOnBatteries','false'),('StartWhenAvailable','true'),('ExecutionTimeLimit','PT1H')]:
        ET.SubElement(opts,key).text=val
    cmd=ET.SubElement(ET.SubElement(task,'Actions',Context='User'),'Exec')
    ET.SubElement(cmd,'Command').text=sys.executable
    args=['--auto-release'] if getattr(sys,'frozen',False) else [str(Path(__file__).with_name('seat_gui.pyw')),'--auto-release']
    ET.SubElement(cmd,'Arguments').text=subprocess.list2cmdline(args)
    with tempfile.NamedTemporaryFile(suffix='.xml',delete=False) as tmp:
        tmp.write(ET.tostring(task,encoding='utf-16',xml_declaration=True))
    try:
        result=subprocess.run(['schtasks','/Create','/TN',name,'/XML',tmp.name,'/F'],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:raise OSError(result.stderr.decode('mbcs',errors='replace').strip() or 'Windows 未能注册定时任务')
    finally:Path(tmp.name).unlink(missing_ok=True)


def nightly(booking):
    now=booking.r.now_bj()
    if not '21:55' <= now.strftime('%H:%M') <= '22:00':return
    day=now.date()+timedelta(days=1)
    db=connect(booking.r.DATA)
    def log(msg):
        with (booking.r.DATA/'auto-release.log').open('a',encoding='utf8') as f:
            f.write(f'{booking.r.now_bj():%Y-%m-%d %H:%M:%S}  {day}  {msg}\n')
    try:
        name=resolve(settings(db),day)
        if not name:return
        row=db.execute('SELECT data FROM presets WHERE name=?',(name,)).fetchone()
        if not row:
            log('预设已删除，跳过');return
        data=json.loads(row[0])
        class Stop:
            def is_set(self):
                return resolve(settings(db),day)!=name or db.execute('SELECT data FROM presets WHERE name=?',(name,)).fetchone()!=row
            def wait(self,seconds):
                until=time.monotonic()+seconds
                while not self.is_set():
                    left=until-time.monotonic()
                    if left<=0:return False
                    time.sleep(min(1,left))
                return True
        log('启动预设 '+name)
        booking.run(day,data['start'],data['end'],[tuple(x) for x in data['plan']],booking.MODES[1],Stop(),log)
    except Exception as exc:log('运行结束：'+str(exc).splitlines()[0])
    finally:db.close()


def editor(app,booking):
    db=connect(booking.r.DATA)
    config=settings(db)
    win=tk.Toplevel(app.root)
    win.title('自动预约规则')
    win.transient(app.root);win.grab_set()
    panel=ttk.Frame(win,padding=16);panel.pack(fill='both',expand=True)
    enabled=tk.BooleanVar(value=config['enabled'])
    ttk.Checkbutton(panel,text='启用自动预约',variable=enabled).pack(anchor='w')
    ttk.Label(panel,text='按用座日选择预设。前一晚北京时间 21:55 启动，22:00 尝试预约。\n使用预设的时段和座位顺序；关闭面板后也能运行，电脑需开机且 Windows 账户已登录。').pack(anchor='w',pady=6)
    skip='（跳过预约）'
    names=app.preset_names()
    # Encode skip as index 0, including when a user named a preset identically.
    choices=[skip]+['预设 · '+n for n in names]
    def pick(frame,name=None):
        box=ttk.Combobox(frame,state='readonly',values=choices,width=24)
        box.current(names.index(name)+1 if name in names else 0)
        return box
    week=[]
    for i,weekday in enumerate('一二三四五六日'):
        row=ttk.Frame(panel);row.pack(anchor='w')
        ttk.Label(row,text='周'+weekday,width=6).pack(side='left')
        box=pick(row,config['week'][i]);box.pack(side='left');week.append(box)
    ttk.Label(panel,text='指定日期优先于每周规则').pack(anchor='w',pady=(10,3))
    row=ttk.Frame(panel);row.pack(fill='x')
    day=tk.StringVar(value=(booking.r.now_bj().date()+timedelta(days=1)).isoformat())
    ttk.Entry(row,textvariable=day,width=14).pack(side='left')
    ex=pick(row);ex.pack(side='left',padx=3)
    exceptions=dict(config['exceptions'])
    listing=tk.Listbox(panel,height=4,exportselection=False)
    def refresh():
        listing.delete(0,'end')
        for key,value in sorted(exceptions.items()):listing.insert('end',key+'    '+(value or skip))
    def set_date():
        try:key=date.fromisoformat(day.get().strip()).isoformat()
        except ValueError:
            messagebox.showerror('日期','请输入 YYYY-MM-DD 格式的用座日期。',parent=win);return
        exceptions[key]=names[ex.current()-1] if ex.current() else None;refresh()
    def remove():
        if listing.curselection():
            exceptions.pop(sorted(exceptions)[listing.curselection()[0]]);refresh()
    ttk.Button(row,text='添加/更新',command=set_date).pack(side='left')
    ttk.Button(row,text='移除例外',command=remove).pack(side='left')
    listing.pack(fill='x');refresh()
    def close():db.close();win.destroy()
    def save():
        cfg=dict(enabled=enabled.get(),week=[names[b.current()-1] if b.current() else None for b in week],exceptions=exceptions)
        if cfg['enabled'] and not any(cfg['week']) and not any(exceptions.values()):
            messagebox.showerror('自动预约','请先保存一个座位预设，并为至少一天选用它。',parent=win);return
        try:
            with db:
                db.execute('INSERT OR REPLACE INTO automation VALUES(1,?)',(json.dumps(cfg),))
                if cfg['enabled']:register(booking.r.DATA)
        except (OSError,sqlite3.Error) as exc:
            messagebox.showerror('未能保存',str(exc),parent=win);return
        app.events.put('自动预约已开启。' if cfg['enabled'] else '自动预约已关闭。')
        close()
    ttk.Button(panel,text='保存规则',command=save).pack(anchor='e',pady=8)
    win.protocol('WM_DELETE_WINDOW',close)
