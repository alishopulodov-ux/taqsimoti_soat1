"""Unified workload and weekly scheduling; original scheduling implementation."""
import csv
import hashlib
import json
import sqlite3
import sys
import tkinter as tk
from decimal import Decimal
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from load_data import Database, database_path, safe_text, hours
from main import App, self_test as workload_test

DAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота")
KINDS = ("Обычный", "Практика (6 часов)", "Лабораторный")
PERIODS = 10  # 45-minute academic periods per day; no bell times assumed.

def target(row, sem, week):
    """Allocate assigned annual hours to semester I then II, earliest weeks first."""
    weekly, weeks = (row.weekly1, row.weeks1) if sem == 1 else (row.weekly2, row.weeks2)
    if not 1 <= week <= weeks:
        return Decimal(0)
    left = row.assigned - (row.half1 if sem == 2 else 0) - weekly * (week - 1)
    return max(Decimal(0), min(weekly, left))

class Scheduler:
    def __init__(self, db):
        self.db = db
        self.conn = db.conn
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS unified_settings (
            load_id INTEGER PRIMARY KEY REFERENCES loads(id) ON DELETE CASCADE,
            kind INTEGER NOT NULL CHECK(kind BETWEEN 0 AND 2), room TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS unified_week (
            semester INTEGER, week INTEGER, fingerprint TEXT NOT NULL,
            PRIMARY KEY(semester, week));
        CREATE TABLE IF NOT EXISTS unified_slots (
            semester INTEGER NOT NULL, week INTEGER NOT NULL,
            day INTEGER NOT NULL, period INTEGER NOT NULL,
            load_id INTEGER NOT NULL, teacher TEXT NOT NULL, subject TEXT NOT NULL,
            student_group TEXT NOT NULL, room TEXT NOT NULL,
            PRIMARY KEY(semester, week, day, period, student_group),
            UNIQUE(semester, week, day, period, teacher));
        CREATE UNIQUE INDEX IF NOT EXISTS unified_room_unique
        ON unified_slots(semester, week, day, period, room) WHERE room <> '';
        """)
    def rows(self):
        return {r.id: r for r in self.db.loads()}

    def settings(self):
        return {i: (k, room) for i, k, room in self.conn.execute(
            "SELECT load_id, kind, room FROM unified_settings")}

    def configure(self, rid, kind, room):
        if rid not in self.rows() or kind not in range(3):
            raise ValueError("Неверная строка или тип занятия.")
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO unified_settings VALUES (?,?,?)",
                              (rid, kind, " ".join(room.split()).casefold()))

    def fingerprint(self):
        values = [(r.id, r.teacher, r.subject, r.group, str(r.weekly1), str(r.weekly2),
                   r.weeks1, r.weeks2, str(r.assigned)) for r in self.rows().values()]
        data = (values, sorted(self.settings().items()), DAYS, PERIODS)
        return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()

    def stale(self, sem, week):
        stored = self.conn.execute("SELECT fingerprint FROM unified_week WHERE semester=? AND week=?",
                                   (sem, week)).fetchone()
        return stored is not None and stored[0] != self.fingerprint()

    def slots(self, sem, week):
        return self.conn.execute("""SELECT day, period, load_id, student_group, subject, teacher, room
          FROM unified_slots WHERE semester=? AND week=? ORDER BY day, period, student_group""",
                                 (sem, week)).fetchall()

    def _save_fingerprint(self, sem, week):
        self.conn.execute("INSERT OR REPLACE INTO unified_week VALUES (?,?,?)",
                          (sem, week, self.fingerprint()))

    def _place(self, sem, week, row, room, day, start, length):
        if not 0 <= day < len(DAYS) or not 1 <= start <= PERIODS or start+length-1 > PERIODS:
            raise ValueError("Занятие выходит за границы учебного дня.")
        self.conn.executemany("INSERT INTO unified_slots VALUES (?,?,?,?,?,?,?,?,?)",
            [(sem, week, day, p, row.id, row.teacher, row.subject, row.group, room)
             for p in range(start, start+length)])

    def rebuild(self, sem, week):
        if sem not in (1, 2) or not 1 <= week <= 52:
            raise ValueError("Некорректное полугодие или неделя.")
        rows, settings = self.rows(), self.settings()
        busy_g, busy_t, busy_r = set(), set(), set()
        counts = {}
        missed = []
        jobs = []
        for rid, row in rows.items():
            demand = target(row, sem, week)
            kind, room = settings.get(rid, (0, ""))
            if not demand:
                continue
            if demand != demand.to_integral_value():
                missed.append((rid, row.group, row.subject, str(demand), "Дробные часы: требуется ручное распределение нагрузки"))
                continue
            n = int(demand)
            if kind == 1 and n % 6:
                missed.append((rid, row.group, row.subject, str(n), "Практика должна быть кратна 6 часам"))
                continue
            if kind == 2 and n > PERIODS:
                missed.append((rid, row.group, row.subject, str(n), "Лабораторный блок превышает длину дня"))
                continue
            # A group can have no more than 60 periods in one week.
            if n > len(DAYS)*PERIODS:
                missed.append((rid, row.group, row.subject, str(n), "Нагрузка больше недельной сетки"))
                continue
            blocks = [6]*(n//6) if kind == 1 else [n] if kind == 2 else [1]*n
            for length in blocks:
                jobs.append((kind, length, rid, room))
        # Long, constrained blocks first. Single periods are spread across days.
        jobs.sort(key=lambda j: (-j[1], -j[0], j[2]))
        with self.conn:
            self.conn.execute("DELETE FROM unified_slots WHERE semester=? AND week=?", (sem, week))
            for kind, length, rid, room in jobs:
                r = rows[rid]
                days = sorted(range(len(DAYS)), key=lambda d: (
                    counts.get((rid, d), 0),
                    sum((r.group, d, p) in busy_g for p in range(1, PERIODS+1)), d))
                found = False
                for d in days:
                    if kind == 1 and counts.get((rid, d), 0):
                        continue
                    for p in range(1, PERIODS-length+2):
                        span = range(p, p+length)
                        if any((r.group,d,q) in busy_g or (r.teacher,d,q) in busy_t
                               or (room and (room,d,q) in busy_r) for q in span):
                            continue
                        self._place(sem, week, r, room, d, p, length)
                        for q in span:
                            busy_g.add((r.group,d,q))
                            busy_t.add((r.teacher,d,q))
                            if room:
                                busy_r.add((room,d,q))
                        counts[rid,d] = counts.get((rid,d),0)+length
                        found = True
                        break
                    if found:
                        break
                if not found:
                    missed.append((rid,r.group,r.subject,str(length),"Нет свободного места без конфликта"))
            self._save_fingerprint(sem, week)
        return missed

    def manual_add(self, sem, week, rid, day, start):
        if self.stale(sem, week):
            raise ValueError("Нагрузка изменилась. Пересоберите неделю.")
        if sem not in (1, 2) or not 1 <= week <= 52:
            raise ValueError("Некорректное полугодие или неделя.")
        row = self.rows()[rid]
        kind, room = self.settings().get(rid, (0, ""))
        demand = target(row, sem, week)
        existing = [s for s in self.slots(sem,week) if s[2] == rid]
        if demand != demand.to_integral_value():
            raise ValueError("Сначала уточните дробные часы в нагрузке.")
        length = 6 if kind == 1 else int(demand) if kind == 2 else 1
        if length < 1 or len(existing)+length > demand:
            raise ValueError("Превышена назначенная недельная нагрузка.")
        if kind == 1 and (demand % 6 or any(s[0] == day for s in existing)):
            raise ValueError("Практика: один 6-часовой блок в день, нагрузка кратна 6.")
        with self.conn:
            self._place(sem, week, row, room, day, start, length)
            self._save_fingerprint(sem, week)

    def remove(self, sem, week, day, period, rid):
        if self.stale(sem,week):
            raise ValueError("Нагрузка изменилась. Пересоберите неделю.")
        kind, _ = self.settings().get(rid, (0, ""))
        with self.conn:
            if kind:
                self.conn.execute("""DELETE FROM unified_slots
                 WHERE semester=? AND week=? AND day=? AND load_id=?""",(sem,week,day,rid))
            else:
                self.conn.execute("""DELETE FROM unified_slots
                 WHERE semester=? AND week=? AND day=? AND period=? AND load_id=?""",
                                  (sem,week,day,period,rid))

    def report(self, sem, week):
        slots = self.slots(sem,week)
        counts = {}
        for s in slots:
            counts[s[2]] = counts.get(s[2],0)+1
        return [(r.id,r.group,r.subject,r.teacher,hours(target(r,sem,week)),
                 counts.get(r.id,0),hours(max(Decimal(0),target(r,sem,week)-counts.get(r.id,0))))
                for r in self.rows().values() if target(r,sem,week) or counts.get(r.id)]

class ScheduleWindow:
    def __init__(self, root, db):
        self.win = tk.Toplevel(root)
        self.win.title("Тақсимоти соатҳо — Ҷадвали дарсӣ")
        self.win.geometry("1160x690")
        self.win.transient(root)
        self.win.grab_set()
        self.s = Scheduler(db)
        self.sem = tk.StringVar(value="1")
        self.week = tk.StringVar(value="1")
        self.group = tk.StringVar(value="Все")
        self.status = tk.StringVar()
        bar = ttk.Frame(self.win,padding=10)
        bar.pack(fill="x")
        for label,var,values in (("Полугодие",self.sem,("1","2")),
             ("Неделя",self.week,tuple(str(i) for i in range(1,max(1,max(max(w) for w in db.groups().values()))+1))),
             ("Группа",self.group,("Все",*db.groups()))):
            ttk.Label(bar,text=label).pack(side="left",padx=3)
            c=ttk.Combobox(bar,textvariable=var,values=values,state="readonly",width=9)
            c.pack(side="left",padx=3)
            c.bind("<<ComboboxSelected>>",lambda e:self.refresh())
        actions=ttk.Frame(self.win,padding=8); actions.pack(fill="x")
        for label,fn in (("Тип / кабинет",self.configure),("Пересобрать неделю",self.rebuild),
                ("Добавить вручную",self.add),("Удалить занятие",self.delete),
                ("Отчёт",self.report),("Экспорт CSV",self.export)):
            ttk.Button(actions,text=label,command=lambda f=fn:self.guard(f)).pack(side="left",padx=3)
        frame=ttk.Frame(self.win,padding=8); frame.pack(fill="both",expand=True)
        names=("День","Урок","ID нагрузки","Группа","Предмет","Преподаватель","Кабинет")
        self.tree=ttk.Treeview(frame,columns=names,show="headings",selectmode="browse")
        for name,width in zip(names,(120,55,85,80,220,240,100)):
            self.tree.heading(name,text=name); self.tree.column(name,width=width)
        scroll=ttk.Scrollbar(frame,orient="vertical",command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set); scroll.pack(side="right",fill="y")
        self.tree.pack(side="left",fill="both",expand=True)
        ttk.Label(self.win,textvariable=self.status,wraplength=1000,padding=10).pack(fill="x")
        self.refresh()

    def period(self):
        return int(self.sem.get()),int(self.week.get())

    def guard(self, fn):
        try:
            fn()
        except (ValueError,KeyError,sqlite3.Error,OSError) as exc:
            messagebox.showerror("Ошибка",str(exc),parent=self.win)

    def refresh(self):
        sem,week=self.period()
        self.tree.delete(*self.tree.get_children())
        for day,p,rid,g,sub,t,room in self.s.slots(sem,week):
            if self.group.get() in ("Все",g):
                self.tree.insert("","end",values=(DAYS[day] if day < len(DAYS) else "Старый день",p,rid,g,sub,t,room))
        self.status.set("Нагрузка изменилась: расписание устарело, пересоберите неделю."
            if self.s.stale(sem,week) else "Сетка: 6 дней × 10 академических уроков. Пустой кабинет не проверяется на занятость.")

    def choose_load(self):
        rows=self.s.rows()
        if not rows:
            raise ValueError("Сначала добавьте учебную нагрузку в главном окне.")
        dialog=tk.Toplevel(self.win); dialog.title("Выберите назначение"); dialog.geometry("850x450")
        dialog.transient(self.win); dialog.grab_set()
        result=[]
        table=ttk.Treeview(dialog,columns=("id","group","subject","teacher"),show="headings",selectmode="browse")
        for key,label,w in (("id","ID",60),("group","Группа",80),("subject","Предмет",300),("teacher","Преподаватель",300)):
            table.heading(key,text=label); table.column(key,width=w)
        for r in rows.values():
            table.insert("","end",values=(r.id,r.group,r.subject,r.teacher))
        table.pack(fill="both",expand=True)
        def pick():
            if table.selection():
                result.append(int(table.item(table.selection()[0],"values")[0])); dialog.destroy()
        ttk.Button(dialog,text="Выбрать",command=pick).pack(pady=8)
        table.bind("<Double-1>",lambda e:pick())
        self.win.wait_window(dialog); self.win.grab_set()
        return result[0] if result else None

    def configure(self):
        rid=self.choose_load()
        if rid is None: return
        kind,room=self.s.settings().get(rid,(0,""))
        k=simpledialog.askinteger("Тип","0 — обычный; 1 — практика; 2 — лабораторный",
                                  initialvalue=kind,minvalue=0,maxvalue=2,parent=self.win)
        if k is None:return
        r=simpledialog.askstring("Кабинет","Номер кабинета или пустое поле",initialvalue=room,parent=self.win)
        if r is None:return
        self.s.configure(rid,k,r); self.refresh()

    def rebuild(self):
        if not messagebox.askyesno("Пересборка","Заменить расписание всех групп выбранной недели?",parent=self.win):
            return
        missed=self.s.rebuild(*self.period()); self.refresh()
        self.status.set(f"Неделя построена. Неразмещённых блоков/строк: {len(missed)}. Откройте «Отчёт».")
        if missed:
            messagebox.showwarning("Не всё размещено","\n".join(f"{g}: {s} — {n} ч. ({why})" for _,g,s,n,why in missed[:12]),parent=self.win)

    def add(self):
        rid=self.choose_load()
        if rid is None:return
        d=simpledialog.askinteger("День","1 — понедельник, …, 6 — суббота",minvalue=1,maxvalue=6,parent=self.win)
        if d is None:return
        p=simpledialog.askinteger("Урок","Номер первого урока",minvalue=1,maxvalue=PERIODS,parent=self.win)
        if p is None:return
        self.s.manual_add(*self.period(),rid,d-1,p); self.refresh()

    def delete(self):
        if self.s.stale(*self.period()): raise ValueError("Сначала пересоберите устаревшее расписание.")
        sel=self.tree.selection()
        if not sel:return
        day,p,rid,*_=self.tree.item(sel[0],"values")
        if messagebox.askyesno("Удаление","Удалить урок (для практики и лабораторных — весь дневной блок)?",parent=self.win):
            self.s.remove(*self.period(),DAYS.index(day),int(p),int(rid));self.refresh()

    def report(self):
        if self.s.stale(*self.period()): raise ValueError("Сначала пересоберите устаревшее расписание.")
        window=tk.Toplevel(self.win);window.title("План / расписание / остаток");window.geometry("1050x480")
        window.transient(self.win);window.grab_set()
        cols=("ID","Группа","Предмет","Преподаватель","Назначено","В расписании","Остаток")
        table=ttk.Treeview(window,columns=cols,show="headings")
        for col,w in zip(cols,(55,70,250,230,90,90,90)):
            table.heading(col,text=col);table.column(col,width=w)
        for r in self.s.report(*self.period()):table.insert("","end",values=r)
        table.pack(fill="both",expand=True)
        def close():window.destroy();self.win.grab_set()
        window.protocol("WM_DELETE_WINDOW",close)
        ttk.Button(window,text="Закрыть",command=close).pack(pady=5)

    def export(self):
        if self.s.stale(*self.period()):raise ValueError("Сначала пересоберите устаревшее расписание.")
        path=filedialog.asksaveasfilename(parent=self.win,defaultextension=".csv",filetypes=[("CSV для Excel","*.csv")])
        if not path:return
        with open(path,"w",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f,delimiter=";")
            writer.writerow(("Полугодие","Неделя","День","Урок","Группа","Предмет","Преподаватель","Кабинет"))
            for day,p,rid,g,s,t,r in self.s.slots(*self.period()):
                if self.group.get() in ("Все",g):
                    writer.writerow((*self.period(),DAYS[day],p,*map(safe_text,(g,s,t,r))))
        self.status.set("Экспорт завершён: "+path)

def unified_path():
    return database_path().with_name("unified-2026-2027.sqlite3")

def run():
    root=tk.Tk()
    db=Database(unified_path())
    try:
        app=App(root,db)
        root.title("Тақсимоти соатҳо + Ҷадвали дарсӣ | Unified 0.1")
        menu=root.nametowidget(root.cget("menu"))
        menu.add_command(label="Ҷадвали дарсӣ / Расписание",command=lambda:ScheduleWindow(root,db))
        root.mainloop()
    finally:
        db.conn.close()

def test():
    import tempfile
    workload_test()
    with tempfile.TemporaryDirectory() as d:
        db=Database(Path(d)/"test.sqlite")
        a=db.save_load("Учитель A","Практика","101",6,6)
        b=db.save_load("Учитель A","Теория","102",3,3)
        c=db.save_load("Учитель B","Лаборатория","102",4,4)
        db.save_load("Учитель C","Дробные часы","103","2.5",0)
        s=Scheduler(db);s.configure(a,1,"мастерская");s.configure(c,2,"мастерская")
        missed=s.rebuild(1,1);slots=s.slots(1,1)
        assert len(slots)==13 and len(missed)==1
        assert len({(x[0],x[1],x[5]) for x in slots})==len(slots)
        assert len({(x[0],x[1],x[3]) for x in slots})==len(slots)
        practice=[x for x in slots if x[2]==a]
        assert len({x[0] for x in practice})==1 and [x[1] for x in practice]==list(range(practice[0][1],practice[0][1]+6))
        room=[(x[0],x[1],x[6]) for x in slots if x[6]]
        assert len(room)==len(set(room))
        s.remove(1,1,practice[0][0],practice[0][1],a)
        assert not any(x[2]==a for x in s.slots(1,1))
        s.manual_add(1,1,a,practice[0][0],practice[0][1])
        assert len(s.slots(1,1))==13
        assert target(db.loads()[0],1,19)==0
        db.save_load("Учитель A","Теория","102",4,3,row_id=b)
        assert s.stale(1,1)
        db.conn.close()
        db=Database(Path(d)/"test.sqlite");assert Scheduler(db).stale(1,1);db.conn.close()
    print("Unified scheduling tests passed.")

if __name__=="__main__":
    if "--self-test" in sys.argv:
        test()
    elif "--import-old" in sys.argv:
        source,dest=database_path(),unified_path()
        if not source.is_file() or dest.exists():
            raise SystemExit("Исходная база отсутствует или новая уже существует. Импорт отменён.")
        with sqlite3.connect(source.as_uri()+"?mode=ro",uri=True) as old:
            with sqlite3.connect(dest) as new:
                old.backup(new)
        print("Копия базы создана:",dest)
    else:
        run()
