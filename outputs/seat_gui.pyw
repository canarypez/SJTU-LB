import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from datetime import date,datetime,timedelta
from threading import Event,Thread
from queue import Queue,Empty
import json
import re
import sqlite3
import calendar_rules
import sys
import gui_booking as booking
from seat_policy import WEEKDAY_START

SAVE=booking.r.DATA/'gui_seats.json'


class Window:
    def __init__(self,root):
        self.root=root
        root.title('交大图书馆 · 座位预约')
        root.geometry('900x640')
        panel=ttk.Frame(root,padding=18)
        panel.pack(fill='both',expand=True)
        self.events=Queue()
        self.worker=None
        self.stop=Event()
        self.plan=[]
        if SAVE.exists():
            try:
                saved=json.loads(SAVE.read_text(encoding='utf8'))
                self.plan=[(room,n) for room,n in saved if room in booking.ROOMS and (n=='*' or n in self.numbers(room))]
            except (ValueError,OSError,TypeError):pass
        self.day=tk.StringVar()
        self.start=tk.StringVar()
        self.end=tk.StringVar(value='22:30')
        self.mode=tk.StringVar(value=booking.MODES[1])
        self.room=tk.StringVar(value=next(iter(sorted(booking.ROOMS))))
        self.seat=tk.StringVar(value=self.numbers(self.room.get())[0])
        dates=ttk.Frame(panel);dates.pack(fill='x')
        def combo(parent,var,values,width):
            box=ttk.Combobox(parent,textvariable=var,values=values,state='readonly',width=width)
            box.pack(side='left',padx=(0,8))
            return box
        self.datebox=combo(dates,self.day,[],13)
        self.datebox.bind('<<ComboboxSelected>>',lambda _:self.default_time())
        self.datebox.bind('<Button-1>',lambda _:self.update_dates())
        self.update_dates()
        self.datebox.current(1)
        self.default_time()
        for label,var in [('开始',self.start),('结束',self.end)]:
            ttk.Label(dates,text=label).pack(side='left')
            ttk.Entry(dates,textvariable=var,width=7).pack(side='left',padx=5)
        combo(dates,self.mode,booking.MODES,18)
        self.presets=sqlite3.connect(booking.r.DATA/'presets.sqlite')
        self.presets.executescript("""CREATE TABLE IF NOT EXISTS presets(name TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS preference(id INTEGER PRIMARY KEY, name TEXT);""")
        row=ttk.Frame(panel)
        row.pack(fill='x',pady=(12,0))
        ttk.Label(row,text='我的预设').pack(side='left',padx=(0,8))
        self.preset=tk.StringVar()
        self.names=combo(row,self.preset,self.preset_names(),20)
        self.names.bind('<<ComboboxSelected>>',lambda _:self.load_preset())
        ttk.Button(row,text='另存预设',command=self.save_as).pack(side='left')
        ttk.Button(row,text='更新所选预设',command=self.update_preset).pack(side='left',padx=5)
        ttk.Button(row,text='删除所选预设',command=self.delete_preset).pack(side='left')
        ttk.Label(panel,text='首选与备选 · 按从上到下的顺序尝试',font=('Microsoft YaHei UI',12,'bold')).pack(anchor='w',pady=(20,8))
        controls=ttk.Frame(panel);controls.pack(fill='x')
        self.library=tk.StringVar(value=booking.LIBRARIES[self.room.get()])
        library_box=combo(controls,self.library,list(dict.fromkeys(booking.LIBRARIES.values())),13)
        self.region=combo(controls,self.room,self.regions(),18)
        self.pick=combo(controls,self.seat,self.numbers(self.room.get()),17)
        library_box.bind('<<ComboboxSelected>>',lambda _:self.new_library())
        self.region.bind('<<ComboboxSelected>>',lambda _:self.new_room())
        for title,cmd in [('设为首选',lambda:self.add(True)),('添加备选',lambda:self.add(False)),('添加整个区域',lambda:self.add(False,True))]:
            ttk.Button(controls,text=title,command=cmd).pack(side='left',padx=2)
        shortcuts=ttk.Frame(panel)
        shortcuts.pack(fill='x',pady=(6,0))
        ttk.Button(shortcuts,text='首选此座＋同区兜底',command=self.seat_and_room).pack(side='left')
        ttk.Label(shortcuts,text='批量座号').pack(side='left',padx=(16,4))
        self.batch=tk.StringVar()
        entry=ttk.Entry(shortcuts,textvariable=self.batch,width=22)
        entry.pack(side='left')
        entry.bind('<Return>',lambda _:self.add_batch())
        ttk.Button(shortcuts,text='加入备选',command=self.add_batch).pack(side='left',padx=4)
        ttk.Label(shortcuts,text='例：5，12-16，8').pack(side='left')
        body=ttk.Frame(panel);body.pack(fill='both',expand=True,pady=8)
        self.list=tk.Listbox(body,exportselection=False,font=('Microsoft YaHei UI',10))
        self.list.pack(side='left',fill='both',expand=True)
        bar=ttk.Scrollbar(body,command=self.list.yview);bar.pack(side='left',fill='y')
        self.list.config(yscrollcommand=bar.set)
        side=ttk.Frame(body);side.pack(side='right',fill='y',padx=8)
        for label,cmd in [('上移',lambda:self.move(-1)),('下移',lambda:self.move(1)),('移除',self.remove),('清空列表',lambda:self.replace([]))]:
            ttk.Button(side,text=label,command=cmd).pack(pady=3)
        self.refresh()
        active=self.presets.execute('SELECT name FROM preference WHERE id=1').fetchone()
        if active and active[0] in self.preset_names():
            self.preset.set(active[0])
            self.load_preset()
        row=ttk.Frame(panel);row.pack(fill='x')
        self.go=ttk.Button(row,text='启动预约任务',command=self.launch);self.go.pack(side='left')
        ttk.Button(row,text='自动预约规则',command=lambda:calendar_rules.editor(self,booking)).pack(side='right',padx=4)
        ttk.Button(row,text='jAccount 自动填充',command=self.account_settings).pack(side='right')
        ttk.Button(row,text='停止任务',command=self.stop.set).pack(side='left',padx=8)
        ttk.Label(panel,text='盯座每两分钟检查一次。当天已过开始时间时，按当前时间顺延。').pack(anchor='w',pady=6)
        self.log=tk.Text(panel,height=5,wrap='word',state='disabled');self.log.pack(fill='x')
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(200,self.tick)
    def numbers(self,room):return booking.SEAT_NUMBERS[room]
    def preset_names(self):
        return [row[0] for row in self.presets.execute('SELECT name FROM presets ORDER BY name')]
    def save_as(self):
        name=simpledialog.askstring('另存预设','预设名称（例如：周末全媒体）',parent=self.root)
        if name and name.strip():
            self.store_preset(name.strip())
    def update_preset(self):
        if self.preset.get():self.store_preset(self.preset.get())
        else:self.save_as()
    def store_preset(self,name):
        if not self.plan:
            messagebox.showerror('保存预设','请先选择座位或区域。');return
        try:
            start,end=self.start.get(),self.end.get()
            a,b=(datetime.strptime(t,'%H:%M') for t in (start,end))
            if [a.strftime('%H:%M'),b.strftime('%H:%M')]!=[start,end] or start<'08:00' or end>'22:30' or b-a<timedelta(hours=1):raise ValueError
        except ValueError:
            messagebox.showerror('保存预设','请选择 08:00–22:30 内至少一小时的有效时段。');return
        if name in self.preset_names() and not messagebox.askyesno('更新预设',f'用当前设置覆盖「{name}」？'):return
        offset=(date.fromisoformat(self.day.get())-booking.r.now_bj().date()).days
        if offset not in (0,1):
            messagebox.showerror('保存预设','请重新选择今天或明天。');return
        if self.mode.get()==booking.MODES[1] and offset!=1:
            messagebox.showerror('保存预设','22:00 放号模式请选择明天。');return
        data=dict(plan=self.plan,start=start,end=end,mode=self.mode.get(),offset=offset)
        with self.presets:
            self.presets.execute('INSERT OR REPLACE INTO presets VALUES(?,?)',(name,json.dumps(data)))
            self.presets.execute('INSERT OR REPLACE INTO preference VALUES(1,?)',(name,))
        self.names['values']=self.preset_names()
        self.preset.set(name)
    def load_preset(self):
        name=self.preset.get()
        row=self.presets.execute('SELECT data FROM presets WHERE name=?',(name,)).fetchone()
        if not row:return
        data=json.loads(row[0])
        self.update_dates()
        self.datebox.current(data['offset'])
        self.start.set(data['start']);self.end.set(data['end']);self.mode.set(data['mode'])
        self.plan=[(room,n) for room,n in data['plan'] if room in booking.ROOMS and (n=='*' or n in self.numbers(room))]
        self.refresh()
        with self.presets:self.presets.execute('INSERT OR REPLACE INTO preference VALUES(1,?)',(name,))
    def delete_preset(self):
        name=self.preset.get()
        if not name or not messagebox.askyesno('删除预设',f'删除「{name}」？'):return
        with self.presets:
            self.presets.execute('DELETE FROM presets WHERE name=?',(name,))
            self.presets.execute('DELETE FROM preference WHERE id=1 AND name=?',(name,))
        self.names['values']=self.preset_names()
        self.preset.set('')
    def regions(self):
        return [room for room,library in booking.LIBRARIES.items() if library==self.library.get()]
    def new_library(self):
        self.region['values']=self.regions()
        self.region.current(0)
        self.new_room()
    def update_dates(self):
        today=booking.r.now_bj().date()
        self.datebox['values']=[str(today),str(today+timedelta(days=1))]
    def default_time(self):
        d=date.fromisoformat(self.day.get())
        if booking.r.PUBLIC:
            if not self.start.get():self.start.set('10:00')
        else:self.start.set(WEEKDAY_START[d.weekday()] or '10:00')
    def new_room(self):
        self.pick['values']=self.numbers(self.room.get())
        self.pick.current(0)
    def refresh(self):
        self.list.delete(0,'end')
        for i,(room,n) in enumerate(self.plan,1):
            label='整个区域 · 任一空座' if n=='*' else booking.ROOMS[room][0]+n
            self.list.insert('end',f'{i:>3}     {booking.LIBRARIES[room]}   {room}     {label}')
    def replace(self,plan):
        self.plan=list(plan)
        self.refresh()
        tmp=SAVE.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.plan,ensure_ascii=False),encoding='utf8');tmp.replace(SAVE)
    def add(self,first,whole=False):
        item=(self.room.get(),'*' if whole else self.seat.get())
        plan=[s for s in self.plan if s!=item]
        self.replace([item]+plan if first else plan+[item])
    def seat_and_room(self):
        room=self.room.get()
        first=[(room,self.seat.get()),(room,'*')]
        self.replace(first+[item for item in self.plan if item not in first])
        self.list.selection_set(0)
        self.list.see(0)
    def add_batch(self):
        room=self.room.get()
        tokens=re.split(r'[，,、；;\s]+',self.batch.get().strip())
        by_number={int(re.search(r'\d+$',seat).group()):seat for seat in self.numbers(room)}
        chosen=[]
        for token in tokens:
            match=re.fullmatch(r'(\d{1,4})(?:[-–—~～至](\d{1,4}))?',token)
            if not match:
                messagebox.showerror('批量座号','请输入座号或连续范围，例如 5，12-16，8。')
                return
            low=int(match[1]);high=int(match[2] or match[1])
            if low>high or low not in by_number or high not in by_number:
                messagebox.showerror('批量座号',f'「{token}」不在当前区域的有效座号范围内。')
                return
            chosen.extend((room,by_number[n]) for n in sorted(by_number) if low<=n<=high)
        additions=[item for item in dict.fromkeys(chosen) if item not in self.plan]
        wildcard=(room,'*')
        pos=self.plan.index(wildcard) if wildcard in self.plan else len(self.plan)
        self.replace(self.plan[:pos]+additions+self.plan[pos:])
        self.batch.set('')
        idx=self.plan.index(chosen[0])
        self.list.selection_set(idx)
        self.list.see(idx)
    def remove(self):
        for i in reversed(self.list.curselection()):self.plan.pop(i)
        self.replace(self.plan)
    def move(self,delta):
        if not self.list.curselection():return
        i=self.list.curselection()[0]; j=i+delta
        if 0<=j<len(self.plan):
            self.plan[i],self.plan[j]=self.plan[j],self.plan[i]
            self.replace(self.plan);self.list.selection_set(j);self.list.see(j)
    def account_settings(self):
        import jaccount_fill as auth
        win=tk.Toplevel(self.root)
        win.title('jAccount 自动填充')
        win.transient(self.root)
        win.grab_set()
        panel=ttk.Frame(win,padding=16)
        panel.pack()
        ttk.Label(panel,text='凭据由当前 Windows 账户加密保存。').pack(anchor='w')
        ttk.Label(panel,text='jAccount 账号').pack(anchor='w',pady=(10,0))
        user=ttk.Entry(panel,width=34)
        user.pack()
        saved=auth.load()
        if saved:user.insert(0,saved[0])
        ttk.Label(panel,text='密码').pack(anchor='w')
        password=ttk.Entry(panel,width=34,show='●')
        password.pack()
        def store():
            if not user.get().strip() or not password.get():
                messagebox.showerror('自动填充','请输入账号和密码。',parent=win)
                return
            try:auth.save(user.get(),password.get())
            except OSError:
                messagebox.showerror('自动填充','无法保存到本机，请检查当前账户权限。',parent=win)
                return
            win.destroy()
        def forget():
            auth.STORE.unlink(missing_ok=True)
            win.destroy()
        row=ttk.Frame(panel)
        row.pack(fill='x',pady=(12,0))
        ttk.Button(row,text='保存',command=store).pack(side='right')
        ttk.Button(row,text='清除已存凭据',command=forget).pack(side='left')
    def launch(self):
        try:
            day=date.fromisoformat(self.day.get())
            now=booking.r.now_bj()
            mode=self.mode.get()
            if day not in (now.date(),now.date()+timedelta(days=1)):raise ValueError('请选择今天或明天。')
            if mode==booking.MODES[1] and (day==now.date() or now.strftime('%H:%M')>'22:00'):raise ValueError('请选择明日放号，或改用立即预约、持续盯座。')
            if not self.plan:raise ValueError('请至少添加一个座位或区域。')
            start,end=self.start.get(),self.end.get()
            a,b=[datetime.strptime(t,'%H:%M') for t in (start,end)]
            if not ('08:00'<=start<end<='22:30' and a.strftime('%H:%M')==start and b.strftime('%H:%M')==end and (b-a).total_seconds()>=3600):raise ValueError('请输入 08:00–22:30 内至少一小时的时段。')
        except ValueError as exc:
            messagebox.showerror('预约设置',str(exc));return
        self.stop.clear()
        args=(day,start,end,list(self.plan),mode,self.stop,self.events.put)
        def task():
            try:booking.run(*args)
            except Exception as exc:self.events.put(str(exc).splitlines()[0])
            finally:self.events.put('任务已结束。')
        self.go.state(['disabled'])
        self.events.put(f'{day}  {start}–{end}  {mode}')
        self.worker=Thread(target=task,daemon=False);self.worker.start()
    def tick(self):
        try:
            while True:
                msg=self.events.get_nowait()
                self.log.config(state='normal');self.log.insert('end',msg+'\n');self.log.see('end');self.log.config(state='disabled')
        except Empty:pass
        if not self.worker or not self.worker.is_alive():self.go.state(['!disabled'])
        self.root.after(200,self.tick)
    def close(self):
        if self.worker and self.worker.is_alive():
            self.stop.set()
            self.events.put('正在停止；已提交的请求会先核对结果。')
            self.root.after(500,self.finish_close)
        else:self.root.destroy()
    def finish_close(self):
        if self.worker.is_alive():self.root.after(500,self.finish_close)
        else:self.root.destroy()


if __name__=='__main__':
    if '--auto-release' in sys.argv:
        calendar_rules.nightly(booking)
    else:
        root=tk.Tk();Window(root);root.mainloop()
