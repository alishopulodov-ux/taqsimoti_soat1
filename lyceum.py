"""Integrated lyceum desktop edition. Uses the existing workload and scheduler."""
import hashlib
import hmac
import os
import sqlite3
import sys
import tkinter as tk
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import unified as u
from load_data import Database, NORM, LIMIT, hours
from main import App

VERSION = "1.0 RC1"
ITERATIONS = 600000

class Store:
    def __init__(self, db):
        self.db = db
        self.conn = db.conn
        self.conn.executescript("""
          CREATE TABLE IF NOT EXISTS final_config(key TEXT PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS final_auth(id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL, digest BLOB NOT NULL);
          CREATE TABLE IF NOT EXISTS final_programs(student_group TEXT PRIMARY KEY REFERENCES student_groups(name), specialty TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS final_plan(student_group TEXT NOT NULL REFERENCES student_groups(name), subject TEXT NOT NULL REFERENCES subjects(name),
             first TEXT NOT NULL, second TEXT NOT NULL, PRIMARY KEY(student_group,subject));
        """)
    def get(self,key,default):
        row=self.conn.execute("SELECT value FROM final_config WHERE key=?",(key,)).fetchone()
        return row[0] if row else default
    def set_grid(self,days,periods):
        if days not in (5,6) or not 6<=periods<=12:
            raise ValueError("5–6 дней, 6–12 уроков.")
        with self.conn:
            self.conn.executemany("INSERT OR REPLACE INTO final_config VALUES (?,?)",
                                 (("days",str(days)),("periods",str(periods))))
        self.apply_grid()
    def apply_grid(self):
        u.DAYS=("Понедельник","Вторник","Среда","Четверг","Пятница","Суббота")[:int(self.get("days","6"))]
        u.PERIODS=int(self.get("periods","10"))
    def configured(self):
        return self.conn.execute("SELECT 1 FROM final_auth").fetchone() is not None
    @staticmethod
    def digest(password,salt):
        return hashlib.pbkdf2_hmac("sha256",password.encode("utf-8"),salt,ITERATIONS)
    def password(self,new,old=None):
        if self.configured() and not self.verify(old or ""):
            raise ValueError("Неверный действующий пароль.")
        if len(new)<10:
            raise ValueError("Пароль должен содержать не менее 10 символов.")
        salt=os.urandom(32)
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO final_auth VALUES (1,?,?)",(salt,self.digest(new,salt)))
    def verify(self,password):
        row=self.conn.execute("SELECT salt,digest FROM final_auth").fetchone()
        return bool(row and hmac.compare_digest(self.digest(password,row[0]),row[1]))
    def plan(self,group,subject,first,second,specialty):
        if group not in self.db.groups():
            raise ValueError("Выберите существующую группу.")
        subject=" ".join(subject.split())
        if not subject:
            raise ValueError("Введите предмет.")
        try:
            a,b=(Decimal(str(x).replace(",",".")) for x in (first,second))
            if any(not x.is_finite() or x<0 or x>10000 for x in (a,b)):
                raise ValueError
        except (ArithmeticError,ValueError):
            raise ValueError("Введите неотрицательные часы за полугодие.") from None
        with self.conn:
            subject=self.db._store_name("subjects",subject)
            self.conn.execute("INSERT OR REPLACE INTO final_plan VALUES (?,?,?,?)",(group,subject,str(a),str(b)))
            self.conn.execute("INSERT OR REPLACE INTO final_programs VALUES (?,?)",(group,specialty.strip()))
    def plan_report(self):
        actual=defaultdict(lambda:[Decimal(0),Decimal(0)])
        for r in self.db.loads():
            actual[r.group,r.subject][0]+=r.half1
            actual[r.group,r.subject][1]+=r.half2
        rows=[]
        planned={(g,s):(Decimal(a),Decimal(b)) for g,s,a,b in self.conn.execute("SELECT * FROM final_plan")}
        specialties=dict(self.conn.execute("SELECT * FROM final_programs"))
        for g,s in sorted(set(actual)|set(planned)):
            a,b=actual[g,s]
            p,q=planned.get((g,s),(None,None))
            rows.append((g,specialties.get(g,""),s,p,q,a,b,None if p is None else p-a,None if q is None else q-b))
        return rows
    def backup(self,path):
        target=Path(path)
        if target.exists():
            raise ValueError("Выберите новый файл резервной копии.")
        with closing(sqlite3.connect(target)) as dest:
            self.conn.backup(dest)

def show_table(parent,title,headers,rows):
    window=tk.Toplevel(parent);window.title(title);window.geometry("1150x540")
    window.transient(parent)
    f=ttk.Frame(window,padding=8);f.pack(fill="both",expand=True)
    table=ttk.Treeview(f,columns=tuple(range(len(headers))),show="headings")
    for i,h in enumerate(headers):
        table.heading(str(i),text=h);table.column(str(i),width=150,minwidth=65)
    for row in rows:
        table.insert("","end",values=tuple("" if v is None else str(v) for v in row))
    v=ttk.Scrollbar(f,orient="vertical",command=table.yview)
    h=ttk.Scrollbar(f,orient="horizontal",command=table.xview)
    table.configure(yscrollcommand=v.set,xscrollcommand=h.set)
    f.rowconfigure(0,weight=1);f.columnconfigure(0,weight=1)
    table.grid(row=0,column=0,sticky="nsew");v.grid(row=0,column=1,sticky="ns");h.grid(row=1,column=0,sticky="ew")
    ttk.Button(window,text="Закрыть",command=window.destroy).pack(pady=6)
    return window

PLAN_HEADERS=("Группа","Специальность","Предмет","План I","План II","Нагрузка I","Нагрузка II","Остаток I","Остаток II")
def export_excel(store,scheduler,path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb=Workbook();wb.remove(wb.active)
    def sheet(name,headers,rows):
        ws=wb.create_sheet(name);ws.append(headers)
        for row in rows:
            ws.append([float(v) if isinstance(v,Decimal) else v for v in row])
            for cell in ws[ws.max_row]:
                if isinstance(cell.value,str):
                    cell.data_type="s"
        for c in ws[1]:
            c.fill=PatternFill("solid",fgColor="17365D");c.font=Font(color="FFFFFF",bold=True)
            c.alignment=Alignment(wrap_text=True)
        ws.freeze_panes="A2";ws.auto_filter.ref=ws.dimensions
        for col in ws.columns:
            width=max(len(str(c.value or "")) for c in col)+3
            ws.column_dimensions[get_column_letter(col[0].column)].width=min(55,max(13,width))
    rows=store.db.loads()
    sheet("Нагрузка",("Преподаватель","Предмет","Группа","I ч/нед","II ч/нед","I часы","II часы","Год","Ставки","Назначено","Вакансия"),
          ((r.teacher,r.subject,r.group,r.weekly1,r.weekly2,r.half1,r.half2,r.year,r.year/NORM,r.assigned,r.vacant) for r in rows))
    teachers=defaultdict(lambda:[Decimal(0)]*5)
    for r in rows:
        for i,v in enumerate((r.half1,r.half2,r.year,r.assigned,r.vacant)):
            teachers[r.teacher][i]+=v
    sheet("Сводка",("Преподаватель","I часы","II часы","Год","Назначено","Вакансия","Ставки"),
          ((t,*v,v[2]/NORM) for t,v in sorted(teachers.items())))
    sheet("Учебный план",PLAN_HEADERS,store.plan_report())
    schedule=[]
    for sem,week in scheduler.conn.execute("SELECT semester,week FROM unified_week ORDER BY semester,week"):
        if scheduler.stale(sem,week):
            raise ValueError(f"Устарело расписание: полугодие {sem}, неделя {week}. Пересоберите перед экспортом.")
        for day,p,rid,g,s,t,r in scheduler.slots(sem,week):
            schedule.append((sem,week,u.DAYS[day],p,g,s,t,r))
    sheet("Расписание",("Полугодие","Неделя","День","Урок","Группа","Предмет","Преподаватель","Кабинет"),schedule)
    wb.save(path)

class FinalSchedule(u.ScheduleWindow):
    def __init__(self,root,db):
        super().__init__(root,db)
        self.win.title("Ҷадвали дарсӣ — Расписание")
        bar=ttk.Frame(self.win,padding=5);bar.pack(fill="x")
        ttk.Button(bar,text="Построить всё полугодие",command=lambda:self.guard(self.semester)).pack(side="left")
    def refresh(self):
        super().refresh()
        if not self.s.stale(*self.period()):
            self.status.set(f"Сетка: {len(u.DAYS)} дней × {u.PERIODS} уроков. Пустой кабинет не проверяется.")
    def add(self):
        rid=self.choose_load()
        if rid is None:return
        d=simpledialog.askinteger("День",f"Номер дня (1–{len(u.DAYS)})",minvalue=1,maxvalue=len(u.DAYS),parent=self.win)
        if d is None:return
        p=simpledialog.askinteger("Урок","Номер первого урока",minvalue=1,maxvalue=u.PERIODS,parent=self.win)
        if p is None:return
        self.s.manual_add(*self.period(),rid,d-1,p);self.refresh()
    def semester(self):
        sem=int(self.sem.get())
        if not messagebox.askyesno("Полугодие","Перестроить все недели и заменить ручные правки?",parent=self.win):return
        count=0
        for week in range(1,max(w[sem-1] for w in self.s.db.groups().values())+1):
            count+=len(self.s.rebuild(sem,week))
        self.refresh()
        messagebox.showinfo("Результат",f"Неразмещённых блоков: {count}. Проверьте отчёты по неделям.",parent=self.win)

def login(root,store):
    if not store.configured():
        p=simpledialog.askstring("Первый запуск","Создайте пароль (от 10 символов)",show="*",parent=root)
        if p is None:return False
        q=simpledialog.askstring("Подтверждение","Повторите пароль",show="*",parent=root)
        if p!=q:
            messagebox.showerror("Ошибка","Пароли не совпадают.",parent=root);return False
        try:store.password(p)
        except ValueError as exc:messagebox.showerror("Ошибка",str(exc),parent=root);return False
        return True
    for _ in range(3):
        p=simpledialog.askstring("Вход","Пароль",show="*",parent=root)
        if p is None:return False
        if store.verify(p):return True
        messagebox.showerror("Вход","Неверный пароль",parent=root)
    return False

def run():
    root=tk.Tk();root.withdraw()
    db=Database(u.unified_path());store=Store(db);store.apply_grid()
    try:
        if not login(root,store):return
        app=App(root,db);scheduler=u.Scheduler(db)
        root.title("Тақсимоти соатҳо • Ҷадвали дарсӣ | "+VERSION)
        menu=root.nametowidget(root.cget("menu"))
        def guard(fn):
            def wrapped():
                try:fn()
                except (ValueError,sqlite3.Error,OSError,ImportError) as exc:messagebox.showerror("Ошибка",str(exc),parent=root)
            return wrapped
        def plan():
            group=app.fields["group"].get()
            subject=simpledialog.askstring("Учебный план",f"Предмет группы {group}",parent=root)
            if subject is None:return
            special=simpledialog.askstring("Специальность","Название специальности",initialvalue=dict(store.conn.execute("SELECT * FROM final_programs")).get(group,""),parent=root)
            if special is None:return
            a=simpledialog.askstring("План I","Часы за I полугодие",parent=root)
            if a is None:return
            b=simpledialog.askstring("План II","Часы за II полугодие",parent=root)
            if b is None:return
            store.plan(group,subject,a,b,special);app.refresh_catalogs();plans()
        def plans():show_table(root,"Нақшаи таълимӣ — План и распределение",PLAN_HEADERS,store.plan_report())
        def grid():
            d=simpledialog.askinteger("Учебная неделя","Дней в неделе",initialvalue=len(u.DAYS),minvalue=5,maxvalue=6,parent=root)
            if d is None:return
            p=simpledialog.askinteger("Учебный день","Уроков в день",initialvalue=u.PERIODS,minvalue=6,maxvalue=12,parent=root)
            if p is None:return
            store.set_grid(d,p)
            messagebox.showinfo("Сетка","Перестройте ранее составленные недели.",parent=root)
        def xlsx():
            p=filedialog.asksaveasfilename(parent=root,defaultextension=".xlsx",filetypes=[("Excel","*.xlsx")])
            if p:export_excel(store,scheduler,p);messagebox.showinfo("Экспорт","Файл сохранён.",parent=root)
        def backup():
            p=filedialog.asksaveasfilename(parent=root,defaultextension=".sqlite3",filetypes=[("SQLite","*.sqlite3")])
            if p:store.backup(p);messagebox.showinfo("Резервная копия","Копия создана.",parent=root)
        def change_password():
            old=simpledialog.askstring("Пароль","Действующий пароль",show="*",parent=root)
            if old is None:return
            new=simpledialog.askstring("Пароль","Новый пароль",show="*",parent=root)
            if new is None:return
            again=simpledialog.askstring("Пароль","Повторите новый пароль",show="*",parent=root)
            if new!=again:raise ValueError("Пароли не совпадают.")
            store.password(new,old)
        for title,items in (("Нақшаи таълимӣ",(("Добавить / изменить план выбранной группы",plan),("План и остатки",plans))),
              ("Ҳисоботҳо",(("Экспорт Excel (4 листа)",xlsx),)),
              ("Танзимот",(("Дни и уроки",grid),("Смена пароля",change_password),("Резервная копия",backup)))):
            m=tk.Menu(menu,tearoff=False)
            for label,fn in items:m.add_command(label=label,command=guard(fn))
            menu.add_cascade(label=title,menu=m)
        menu.add_command(label="Ҷадвали дарсӣ",command=guard(lambda:FinalSchedule(root,db)))
        root.deiconify();root.mainloop()
    finally:
        db.conn.close()
        try:root.destroy()
        except tk.TclError:pass

def test():
    import tempfile
    from openpyxl import load_workbook
    if sys.stdout is not None and hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    u.test()
    with tempfile.TemporaryDirectory() as d:
        db=Database(Path(d)/"test.sqlite3")
        s=Store(db);s.apply_grid()
        assert not s.configured()
        s.password("test-only-password")
        assert s.verify("test-only-password") and not s.verify("wrong")
        s.plan("101","Теория",36,40,"Тест")
        db.save_load("Учитель","Теория","101",2,2)
        assert s.plan_report()[0][-2:]==(0,0)
        scheduler=u.Scheduler(db);scheduler.rebuild(1,1)
        path=Path(d)/"report.xlsx";export_excel(s,scheduler,path)
        book=load_workbook(path);assert len(book.sheetnames)==4;book.close()
        s.set_grid(5,8);assert scheduler.stale(1,1)
        scheduler.rebuild(1,1);assert not scheduler.stale(1,1)
        s.backup(Path(d)/"backup.sqlite3")
        db.conn.close()
    print("Integrated tests passed.")

if __name__=="__main__":
    if "--self-test" in sys.argv:
        test()
    else:
        run()
