"""One-off seat plans selected in the desktop window."""
import itertools
import json
import os
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import reserve as r
from seat_policy import Attempts, PRIORITY

ROOMS = {
    'C200 中区': ('LC2-M-', 83, '39'), 'C200 西区': ('LC2-W-', 61, '40'),
    '全媒体 二楼': ('LB2-PC', 8, '二'), '全媒体 三楼': ('LB3-PC', 8, '三'),
    '全媒体 四楼': ('LB4-PC', 8, '四'),
}
LIBRARIES = {room: '闵行-主馆' for room in ROOMS}
SEAT_NUMBERS = {room: [f'{i:03}' for i in range(1, size+1)]
                for room, (_, size, _) in ROOMS.items()}
for entry in json.loads(Path(__file__).with_name('seat_catalog.json').read_text(encoding='utf8')):
    key = entry['key']
    room = {'39': 'C200 中区', '40': 'C200 西区'}.get(key, entry['label'])
    if room in LIBRARIES and LIBRARIES[room] != entry['library']:
        room = entry['library'] + ' · ' + room
    prefix = ROOMS[room][0] if key in ('39','40') else ''
    numbers = [seat.removeprefix(prefix) for seat in entry['seats']]
    SEAT_NUMBERS[room] = numbers
    LIBRARIES[room] = entry['library']
    ROOMS[room] = (prefix, len(numbers), key)
DEFAULT = [('C200 中区' if region=='中区M' else 'C200 西区', n) for region,n in PRIORITY]
MODES = ('立即尝试一次', '22:00 放号预约', '持续盯座')


def choose(page, day, start, end, plan, homes, stopped, excluded=()):
    for room, group in itertools.groupby(plan, key=lambda item:item[0]):
        if stopped.is_set():
            return
        prefix, _, key = ROOMS[room]
        media = room.startswith('全媒体')
        if media:
            page.goto(homes[True])
            floor=page.get_by_text(re.compile('^主馆'+key+'楼')).filter(visible=True).first
            menu=page.get_by_text('全媒体服务区',exact=True).filter(visible=True).first
            menu.wait_for()
            if not floor.is_visible():
                menu.click()
            floor.click()
            page.get_by_text(re.compile('^B'+prefix[2]+'00')).filter(visible=True).first.click()
            date = page.get_by_placeholder('选择日期')
            if date.input_value()!=str(day):
                date.fill(str(day))
                date.press('Enter')
            r.expect(date).to_have_value(str(day))
            for label, value in [('开始时间',start),('结束时间',end)]:
                field=page.get_by_placeholder(label)
                if field.input_value()!=value:
                    field.fill(value)
                    field.press('Enter')
                r.expect(field).to_have_value(value)
        else:
            page.goto(homes[False].replace('/ic/home','/ic/seatPredetermine/'+key))
            page.wait_for_url('**/#/ic/seatPredetermine/'+key)
            page.get_by_placeholder('请选择开始时间').wait_for()
            date=r.select_day(page, day)
            for label,value in [('请选择开始时间',start),('请选择结束时间',end)]:
                r.set_time(page,page.get_by_placeholder(label),value)
        seats=page.locator('.draggable[title]:visible')
        seats.first.wait_for()
        page.wait_for_load_state('networkidle', timeout=12000)
        available=seats.evaluate_all("""xs=>xs.filter(x=>x.classList.contains('green') ||
          getComputedStyle(x).backgroundColor==='rgb(80, 172, 51)').map(x=>x.title)""")
        catalog_seats={prefix+n for n in SEAT_NUMBERS[room]}
        available=[s for s in available if s in catalog_seats and s not in excluded]
        for _,n in group:
            seat=next((s for s in available if s.startswith(prefix)),None) if n=='*' else prefix+n
            if seat not in available:
                continue
            r.expect(date).to_have_value(str(day))
            page.get_by_title(seat,exact=True).click()
            form=page.locator('.el-dialog:visible').filter(has_text='申请预约')
            notice=page.locator('.el-dialog:visible').filter(has_text='预约须知')
            notice.or_(form).first.wait_for()
            if notice.is_visible():
                notice.get_by_text('确认',exact=True).click()
            form.wait_for()
            fields=form.locator('input:visible')
            if fields.count()!=2:
                raise ValueError('申请表字段发生变化')
            r.set_time(page,fields.first,start)
            r.set_time(page,fields.last,end)
            return form, seat, media
    return None


def records(page,home,day):
    page.goto(home)
    page.get_by_text('个人中心',exact=True).filter(visible=True).first.click()
    page.get_by_text('预约编号',exact=True).filter(visible=True).first.wait_for()
    page.wait_for_load_state('networkidle')
    return [row for row in page.locator('tr:visible').all_inner_texts()
            if '开始: '+str(day) in row and re.search('审核通过|未开始|已开始|已暂离',row)]


def run(day, start, end, plan, mode, stop, report):
    db=Attempts(r.STATE)
    token='gui-'+uuid.uuid4().hex
    with db.db:
        claimed=db.db.execute("""INSERT INTO attempts VALUES(?,?,0) ON CONFLICT(day)
            DO UPDATE SET status=excluded.status WHERE status='poll'""",(str(day),token))
    if not claimed.rowcount:
        db.db.close()
        raise ValueError('该日期已有任务、已约记录或待核实提交，请先查看个人预约。')
    release=datetime.combine(day,datetime.min.time(),tzinfo=r.BEIJING)-timedelta(hours=2)
    try:
        with r.sync_playwright() as pw:
            profile=r.DATA/'browser' if r.PUBLIC else Path(os.environ['LOCALAPPDATA'])/'SJTUSeatGUI'
            ctx=pw.chromium.launch_persistent_context(profile,channel='chrome',headless=False)
            try:
                p=ctx.pages[0]
                p.set_default_timeout(5000)
                homes={}
                for media in dict.fromkeys(room.startswith('全媒体') for room,_ in plan):
                    p.goto('http://libpc.lib.sjtu.edu.cn/' if media else r.HOME)
                    report('正在检查个人预约。如出现登录页，请在 Chrome 内完成认证。')
                    marker='全媒体服务区' if media else '座位预约'
                    for _ in range(300):
                        if stop.is_set():return
                        if p.get_by_text(marker,exact=True).filter(visible=True).count():break
                        r.fill_if_needed(p)
                        p.wait_for_timeout(1000)
                    homes[media]=p.url
                    if records(p,homes[media],day):
                        report('该日已有有效预约，已停止。')
                        return
                candidate=None
                excluded=set()
                if mode==MODES[1] and r.now_bj()<release:
                    report('等待 21:55 预选首选座位。')
                    if stop.wait(max(0,(release-r.now_bj()).total_seconds()-300)):return
                    try:candidate=choose(p,day,start,end,plan[:1],homes,stop)
                    except Exception:pass
                    report('等待北京时间 22:00。')
                    if stop.wait(max(0,(release-r.now_bj()).total_seconds())):return
                while not stop.is_set():
                    now=r.now_bj()
                    effective=max(start,(now+timedelta(minutes=2)).strftime('%H:%M')) if now.date()==day else start
                    if now.date()>day or (now.date()==day and now.hour>=23) or (datetime.strptime(end,'%H:%M')-datetime.strptime(effective,'%H:%M')).total_seconds()<3600:
                        report('剩余可约时长不足一小时，任务结束。')
                        return
                    try:
                        candidate=candidate or choose(p,day,effective,end,plan,homes,stop,excluded)
                        if candidate:
                            form,seat,media=candidate
                            fields=form.locator('input:visible')
                            if not (seat in form.inner_text() and str(day) in form.inner_text() and [f.input_value() for f in fields.all()]==[effective,end]):
                                raise ValueError('申请表日期、机位或时段不匹配')
                            if stop.is_set():return
                            with db.db:
                                if not db.db.execute("UPDATE attempts SET status='uncertain' WHERE day=? AND status=?",(str(day),token)).rowcount:return
                            form.get_by_text('提交',exact=True).click()
                            p.wait_for_timeout(500)
                            taken=p.get_by_text(r.TAKEN).filter(visible=True).count()
                            if taken or p.get_by_text(r.GATE).filter(visible=True).count():
                                with db.db:
                                    db.db.execute("UPDATE attempts SET status=? WHERE day=? AND status='uncertain'",(token,str(day)))
                                if taken:excluded.add(seat)
                                raise ValueError('机位刚被占用或网站尚未放号')
                            report('已提交 '+seat+'，正在核对订单；如有验证码请手动完成。')
                            verify=ctx.new_page()
                            p.bring_to_front()
                            for delay in (2,8,30,60):
                                p.wait_for_timeout(delay*1000)
                                if any(seat in row and f'{day} {effective}' in row and f'{day} {end}' in row for row in records(verify,homes[media],day)):
                                    db.reconcile(day,True,int(now.timestamp()))
                                    report(f'预约成功：{seat}  {day}  {effective}–{end}')
                                    return
                            report('提交结果待核实，请查看个人预约；已暂停重复提交。')
                            return
                        report('所选座位暂无全绿空位。')
                    except Exception as exc:
                        report('页面反馈：'+str(exc).splitlines()[0])
                        if db.db.execute('SELECT status FROM attempts WHERE day=?',(str(day),)).fetchone()[0]=='uncertain':
                            report('提交结果待核实，请查看个人预约。')
                            return
                    candidate=None
                    if mode==MODES[2]:excluded.clear()
                    if mode==MODES[0]:return
                    if mode==MODES[1] and r.now_bj()>=release+timedelta(minutes=1):return
                    stop.wait(2 if mode==MODES[1] else 120)
            finally:ctx.close()
    finally:
        with db.db:db.db.execute("UPDATE attempts SET status='poll',next_check=0 WHERE day=? AND status=?",(str(day),token))
        db.db.close()
