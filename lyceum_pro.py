"""Professional 2.0: a single-window desktop interface for the lyceum."""
import sys
import sqlite3
import tkinter as tk
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from tkinter import ttk, messagebox, filedialog, simpledialog

import unified as u
import lyceum as core
from load_data import Database, NORM, LIMIT, calculate, clean_name, hours, totals

VERSION = "2.0"
NAVY = "#152b46"
BLUE = "#176b9a"
BG = "#edf2f7"
INK = "#213b55"
HEADERS = ("Преподаватель","Предмет","Группа","I ч/нед","II ч/нед")
DAY_NAMES = ("Пн","Вт","Ср","Чт","Пт","Сб")

def read_import(path, db):
    """Strict, previewable import; never guess arbitrary Excel column layouts."""
    from openpyxl import load_workbook
    book=load_workbook(path,read_only=True,data_only=False)
    try:
        ws=book.active
        lines=ws.iter_rows(values_only=False)
        header=next(lines,None)
        if header is None or tuple(str(c.value or "").strip() for c in header[:5])!=HEADERS:
            raise ValueError("Используйте шаблон импорта: "+", ".join(HEADERS))
        rows=[]
        known=db.groups()
        for i,cells in enumerate(lines,2):
            if i>20001:raise ValueError("Не более 20000 строк за один импорт.")
            values=[c.value for c in cells[:5]]
            if all(v is None for v in values):continue
            try:
                if len(values)!=5 or any(c.data_type=="f" for c in cells[:5]):
                    raise ValueError("Нужны пять полей без формул.")
                if any(v is None for v in values[:3]):raise ValueError("Не заполнено название.")
                t,s,g=(clean_name(str(v)) for v in values[:3])
                if g not in known:raise ValueError("Неизвестная группа "+g)
                a,b,*_=calculate(g,0 if values[3] is None else values[3],
                                   0 if values[4] is None else values[4],known)
                if max(a,b)>60:raise ValueError("Недельные часы больше 60.")
                rows.append((t,s,g,str(a),str(b)))
            except (ValueError,ArithmeticError) as exc:raise ValueError(f"Строка {i}: {exc}") from None
        if not rows:raise ValueError("Нет строк для импорта.")
        return rows
    finally:book.close()

def import_rows(db,rows):
    """Append only, reject duplicates, commit all rows together."""
    def key(t,s,g,a,b):
        return t.casefold(),s.casefold(),g,Decimal(a),Decimal(b)
    seen={key(r.teacher,r.subject,r.group,r.weekly1,r.weekly2) for r in db.loads()}
    with db.conn:
        for t,s,g,a,b in rows:
            k=key(t,s,g,a,b)
            if k in seen:raise ValueError(f"Дублирующаяся строка: {t} / {s} / {g}. Импорт отменён.")
            seen.add(k)
            teacher=db._store_name("teachers",t)
            subject=db._store_name("subjects",s)
            db.conn.execute("INSERT INTO loads (teacher,subject,student_group,weekly1,weekly2) VALUES (?,?,?,?,?)",
                            (teacher,subject,g,a,b))

def template(path):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill
    book=Workbook();ws=book.active;ws.title="Импорт нагрузки";ws.append(HEADERS)
    for c in ws[1]:c.font=Font(bold=True,color="FFFFFF");c.fill=PatternFill("solid",fgColor="17365D")
    for letter,width in zip("ABCDE",(34,34,15,15,15)):ws.column_dimensions[letter].width=width
    ws.freeze_panes="A2";book.save(path)

def summary(db):
    items=defaultdict(lambda:[Decimal(0)]*5)
    for r in db.loads():
        for i,v in enumerate((r.half1,r.half2,r.year,r.assigned,r.vacant)):items[r.teacher][i]+=v
    return [(t,*v,v[2]/NORM) for t,v in sorted(items.items())]

def fmt(v):
    return "" if v is None else hours(v) if isinstance(v,Decimal) else str(v)

class Pro:
    def __init__(self,root,db):
        self.root=root;self.db=db;self.store=core.Store(db);self.store.apply_grid();self.scheduler=u.Scheduler(db)
        self.edit_id=None;self.page=None;self.status=tk.StringVar(value="Готово к работе.")
        root.title("Тақсимоти соатҳо • Professional "+VERSION)
        root.geometry(f"{min(1380,root.winfo_screenwidth()-50)}x{min(820,root.winfo_screenheight()-100)}");root.minsize(1000,620);root.configure(bg=BG)
        style=ttk.Style(root);style.theme_use("clam")
        style.configure(".",font=("Segoe UI",10))
        style.configure("TFrame",background=BG);style.configure("TLabel",background=BG,foreground=INK)
        style.configure("TButton",padding=(9,7));style.configure("Accent.TButton",background=BLUE,foreground="white")
        style.map("Accent.TButton",background=[("active","#125675")])
        style.configure("Treeview",rowheight=29,background="white",fieldbackground="white",foreground=INK)
        style.configure("Treeview.Heading",background="#d9e5f0",foreground=NAVY,font=("Segoe UI",10,"bold"))
        style.map("Treeview",background=[("selected","#c7e3f6")],foreground=[("selected",NAVY)])
        side=tk.Frame(root,bg=NAVY,width=220);side.pack(side="left",fill="y");side.pack_propagate(False)
        tk.Label(side,text="ТАҚСИМОТИ\nСОАТҲО",justify="left",bg=NAVY,fg="white",font=("Segoe UI",19,"bold")).pack(anchor="w",padx=17,pady=(24,4))
        tk.Label(side,text="PROFESSIONAL 2.0",bg=NAVY,fg="#9dc7e2",font=("Segoe UI",10)).pack(anchor="w",padx=17,pady=(0,24))
        self.nav={}
        for label,fn in (("Обзор  /  Асосӣ",self.home),("Нагрузка  /  Сарборӣ",self.workload),
            ("Учебный план",self.plans),("Расписание  /  Ҷадвал",self.schedule),
            ("Преподаватели и группы",self.catalogs),("Отчёты  /  Ҳисобот",self.reports),
            ("Настройки  /  Танзимот",self.settings)):
            b=tk.Button(side,text=label,anchor="w",relief="flat",bd=0,padx=15,pady=12,
                 bg=NAVY,fg="white",activebackground=BLUE,activeforeground="white",
                 font=("Segoe UI",11),command=lambda f=fn,l=label:self.navigate(f,l))
            b.pack(fill="x",padx=4,pady=2);self.nav[label]=b
        tk.Label(side,text="Учебный год 2026–2027\nЛокальная база SQLite",bg=NAVY,fg="#b3cada",justify="left").pack(side="bottom",anchor="w",padx=17,pady=18)
        main=ttk.Frame(root,padding=16);main.pack(side="left",fill="both",expand=True)
        self.heading=tk.Label(main,bg=BG,fg=NAVY,font=("Segoe UI",23,"bold"),anchor="w");self.heading.pack(fill="x",pady=(0,12))
        self.body=ttk.Frame(main);self.body.pack(fill="both",expand=True)
        ttk.Label(main,textvariable=self.status,wraplength=900).pack(fill="x",pady=(8,0))
        self.navigate(self.home,next(iter(self.nav)))
    def guard(self,fn):
        def wrapped():
            try:fn()
            except (ValueError,KeyError,sqlite3.Error,OSError,ImportError,ArithmeticError) as exc:
                messagebox.showerror("Ошибка",str(exc),parent=self.root)
        return wrapped
    def navigate(self,fn,label):
        for b in self.nav.values():b.configure(bg=NAVY)
        self.nav[label].configure(bg=BLUE)
        for w in self.body.winfo_children():w.destroy()
        self.page=fn;self.edit_id=None;fn()
    def reset(self,title):
        self.heading.configure(text=title)
        for w in self.body.winfo_children():w.destroy()
    def button(self,parent,label,fn,accent=False):
        b=ttk.Button(parent,text=label,command=self.guard(fn),style="Accent.TButton" if accent else "TButton")
        b.pack(side="left",padx=(0,6),pady=4);return b
    def table(self,parent,headers,widths=None):
        f=ttk.Frame(parent);f.pack(fill="both",expand=True,pady=5)
        ids=tuple(str(i) for i in range(len(headers)))
        t=ttk.Treeview(f,columns=ids,show="headings",selectmode="browse")
        for i,h in enumerate(headers):
            t.heading(ids[i],text=h);t.column(ids[i],width=widths[i] if widths else 125,minwidth=55)
        y=ttk.Scrollbar(f,orient="vertical",command=t.yview);x=ttk.Scrollbar(f,orient="horizontal",command=t.xview)
        t.configure(yscrollcommand=y.set,xscrollcommand=x.set)
        f.rowconfigure(0,weight=1);f.columnconfigure(0,weight=1)
        t.grid(row=0,column=0,sticky="nsew");y.grid(row=0,column=1,sticky="ns");x.grid(row=1,column=0,sticky="ew")
        t.tag_configure("alt",background="#f3f7fb");t.tag_configure("warn",background="#fff0d5")
        return t
    def fill(self,t,rows):
        t.delete(*t.get_children())
        for i,row in enumerate(rows):t.insert("","end",values=tuple(map(fmt,row)),tags=("alt",) if i%2 else ())
    def cards(self,items):
        bar=ttk.Frame(self.body);bar.pack(fill="x",pady=(0,12))
        for i,(label,val) in enumerate(items):
            bar.columnconfigure(i,weight=1,uniform="card")
            f=tk.Frame(bar,bg="white",padx=14,pady=11);f.grid(row=0,column=i,sticky="nsew",padx=(0,7))
            tk.Label(f,text=label,bg="white",fg="#526c83",font=("Segoe UI",10)).pack(anchor="w")
            tk.Label(f,text=fmt(val),bg="white",fg=BLUE,font=("Segoe UI",21,"bold")).pack(anchor="w")
    def home(self):
        self.reset("Обзор учебного отдела")
        rows=self.db.loads();a,b,y,assigned,v=totals(rows)
        self.cards((("Преподаватели",len(self.db.names("teachers"))),("Группы",len(self.db.groups())),("Годовые часы",y),("Вакантные часы",v)))
        ttk.Label(self.body,text="Сводная нагрузка преподавателей",font=("Segoe UI",14,"bold")).pack(anchor="w")
        t=self.table(self.body,("Преподаватель","I полугодие","II полугодие","Год","Назначено","Вакансия","Ставки"),(250,110,110,100,100,100,85))
        self.fill(t,((name,a,b,y,c,d,round(rate,3)) for name,a,b,y,c,d,rate in summary(self.db)))
    def workload(self):
        self.reset("Тақсимоти соатҳо — Учебная нагрузка")
        form=ttk.Frame(self.body);form.pack(fill="x")
        self.vars=[tk.StringVar(value=v) for v in ("","","101","0","0")]
        self.inputs=[]
        for i,(label,var) in enumerate(zip(HEADERS,self.vars)):
            form.columnconfigure(i,weight=2 if i<2 else 1)
            f=ttk.Frame(form);f.grid(row=0,column=i,sticky="ew",padx=(0,6))
            ttk.Label(f,text=label).pack(anchor="w")
            if i<3:
                values=(self.db.names("teachers"),self.db.names("subjects"),tuple(self.db.groups()))[i]
                w=ttk.Combobox(f,textvariable=var,values=values,state="readonly" if i==2 else "normal",width=12)
            else:w=ttk.Entry(f,textvariable=var,width=10)
            w.pack(fill="x",pady=4);self.inputs.append(w)
        bar=ttk.Frame(self.body);bar.pack(fill="x")
        self.save_btn=self.button(bar,"Добавить",self.save_load,True)
        self.button(bar,"Изменить",self.edit_load);self.button(bar,"Отмена",self.clear_edit);self.button(bar,"Удалить",self.delete_load)
        self.button(bar,"Тип / кабинет",self.configure_load)
        filt=ttk.Frame(self.body);filt.pack(fill="x",pady=6)
        ttk.Label(filt,text="Поиск:").pack(side="left",padx=(0,7))
        self.search=tk.StringVar();ttk.Entry(filt,textvariable=self.search,width=34).pack(side="left")
        self.search.trace_add("write",lambda *_:self.refresh_loads())
        self.vac=tk.BooleanVar();ttk.Checkbutton(filt,text="Только вакансии",variable=self.vac,command=self.refresh_loads).pack(side="left",padx=12)
        self.load_table=self.table(self.body,("Ф.И.О.","Предмет","Группа","I ч/нед","II ч/нед","I часы","II часы","Год","Назначено","Вакансия"),
                        (200,200,75,75,75,80,80,80,90,90))
        self.load_table.bind("<Double-1>",lambda _:self.guard(self.edit_load)())
        self.load_total=tk.StringVar();ttk.Label(self.body,textvariable=self.load_total,font=("Segoe UI",11,"bold")).pack(anchor="w")
        self.refresh_loads()
    def refresh_loads(self):
        q=self.search.get().casefold().strip()
        rows=[r for r in self.db.loads() if (not q or q in (r.teacher+" "+r.subject+" "+r.group).casefold()) and (not self.vac.get() or r.vacant)]
        self.load_table.delete(*self.load_table.get_children())
        for i,r in enumerate(rows):
            self.load_table.insert("","end",iid=str(r.id),values=tuple(map(fmt,(r.teacher,r.subject,r.group,r.weekly1,r.weekly2,r.half1,r.half2,r.year,r.assigned,r.vacant))),
                 tags=("warn",) if r.vacant else ("alt",) if i%2 else ())
        a,b,y,c,d=totals(rows);self.load_total.set(f"Строк: {len(rows)}   |   I: {hours(a)}   II: {hours(b)}   Год: {hours(y)}   Назначено: {hours(c)}   Вакансия: {hours(d)}")
    def selected(self):
        s=self.load_table.selection()
        if not s:raise ValueError("Выберите строку нагрузки.")
        return self.scheduler.rows()[int(s[0])]
    def clear_edit(self):
        self.edit_id=None;self.save_btn.configure(text="Добавить")
    def save_load(self):
        t,s,g,a,b=[v.get() for v in self.vars]
        x,y,*_=calculate(g,a,b,self.db.groups())
        if max(x,y)>60:raise ValueError("Не более 60 часов в неделю по одной строке.")
        self.db.save_load(t,s,g,a,b,row_id=self.edit_id);self.clear_edit()
        self.inputs[0].configure(values=self.db.names("teachers"));self.inputs[1].configure(values=self.db.names("subjects"))
        self.refresh_loads();self.status.set("Нагрузка сохранена. Ранее построенное расписание может требовать пересборки.")
    def edit_load(self):
        r=self.selected();self.edit_id=r.id
        for v,x in zip(self.vars,(r.teacher,r.subject,r.group,r.weekly1,r.weekly2)):v.set(fmt(x))
        self.save_btn.configure(text="Сохранить")
    def delete_load(self):
        r=self.selected()
        if messagebox.askyesno("Удаление",f"Удалить {r.teacher} / {r.subject} / {r.group}?",parent=self.root):
            self.db.delete_loads([r.id]);self.clear_edit();self.refresh_loads()
    def configure_load(self):
        r=self.selected();kind,room=self.scheduler.settings().get(r.id,(0,""))
        k=simpledialog.askinteger("Вид занятия","0 — теория; 1 — практика (6 ч.); 2 — лабораторная",initialvalue=kind,minvalue=0,maxvalue=2,parent=self.root)
        if k is None:return
        value=simpledialog.askstring("Кабинет","Номер кабинета (пустой — без проверки кабинета)",initialvalue=room,parent=self.root)
        if value is not None:self.scheduler.configure(r.id,k,value);self.status.set("Тип занятия и кабинет сохранены.")
    def plans(self):
        self.reset("Нақшаи таълимӣ — Учебные планы")
        bar=ttk.Frame(self.body);bar.pack(fill="x")
        self.button(bar,"Добавить / изменить",self.plan_dialog,True);self.button(bar,"Удалить план",self.plan_delete)
        self.plan_table=self.table(self.body,core.PLAN_HEADERS,(80,200,200,90,90,90,90,90,90))
        self.fill(self.plan_table,self.store.plan_report())
        self.plan_table.bind("<Double-1>",lambda _:self.guard(self.plan_dialog)())
    def plan_dialog(self):
        selection=self.plan_table.selection();row=self.plan_table.item(selection[0],"values") if selection else ()
        group= simpledialog.askstring("Группа","Номер существующей учебной группы",initialvalue=row[0] if row else "101",parent=self.root)
        if group is None:return
        subject=simpledialog.askstring("Предмет","Название предмета",initialvalue=row[2] if row else "",parent=self.root)
        if subject is None:return
        spec=simpledialog.askstring("Ихтисос","Название специальности",initialvalue=row[1] if row else "",parent=self.root)
        if spec is None:return
        a=simpledialog.askstring("План","Часы I полугодия",initialvalue=(row[3] or "0") if row else "0",parent=self.root)
        if a is None:return
        b=simpledialog.askstring("План","Часы II полугодия",initialvalue=(row[4] or "0") if row else "0",parent=self.root)
        if b is None:return
        self.store.plan(group,subject,a,b,spec);self.fill(self.plan_table,self.store.plan_report())
    def plan_delete(self):
        sel=self.plan_table.selection()
        if not sel:raise ValueError("Выберите строку плана.")
        g,_,s,*_=self.plan_table.item(sel[0],"values")
        if messagebox.askyesno("Удаление","Удалить план? Нагрузка преподавателей сохранится.",parent=self.root):
            with self.db.conn:self.db.conn.execute("DELETE FROM final_plan WHERE student_group=? AND subject=?",(g,s))
            self.fill(self.plan_table,self.store.plan_report())
    def schedule(self):
        self.reset("Ҷадвали дарсӣ — Расписание")
        bar=ttk.Frame(self.body);bar.pack(fill="x")
        self.sem=tk.StringVar(value="1");self.week=tk.StringVar(value="1");self.group=tk.StringVar(value="101")
        for label,var,values in (("Полугодие",self.sem,("1","2")),("Неделя",self.week,tuple(map(str,range(1,53)))),("Группа",self.group,tuple(self.db.groups()))):
            ttk.Label(bar,text=label).pack(side="left",padx=4)
            c=ttk.Combobox(bar,textvariable=var,values=values,width=8,state="readonly");c.pack(side="left",padx=(0,7))
            c.bind("<<ComboboxSelected>>",lambda _:self.refresh_schedule())
        acts=ttk.Frame(self.body);acts.pack(fill="x")
        self.button(acts,"Построить неделю",self.build_week,True);self.button(acts,"Полугодие",self.build_sem)
        self.button(acts,"Ручная правка / все группы",self.manual_schedule)
        self.button(acts,"Неразмещённые часы",self.remaining)
        ttk.Label(self.body,text="Сетка по выбранной группе • один столбец — учебный день • один ряд — академический урок").pack(anchor="w",pady=5)
        self.schedule_status=tk.StringVar();ttk.Label(self.body,textvariable=self.schedule_status,wraplength=850).pack(anchor="w")
        self.grid_holder=ttk.Frame(self.body);self.grid_holder.pack(fill="both",expand=True)
        self.refresh_schedule()
    def current(self):return int(self.sem.get()),int(self.week.get())
    def refresh_schedule(self):
        for w in self.grid_holder.winfo_children():w.destroy()
        sem,week=self.current()
        stale=self.scheduler.stale(sem,week)
        data={(d,p):(s,t,r) for d,p,_,g,s,t,r in self.scheduler.slots(sem,week) if g==self.group.get()}
        self.schedule_status.set("РАСПИСАНИЕ УСТАРЕЛО — требуется пересборка." if stale else f"Группа {self.group.get()}: {len(data)} часов в расписании. Пустые ячейки — свободные уроки.")
        canvas=tk.Canvas(self.grid_holder,bg=BG,highlightthickness=0)
        scroll=ttk.Scrollbar(self.grid_holder,orient="vertical",command=canvas.yview);scroll.pack(side="right",fill="y")
        canvas.configure(yscrollcommand=scroll.set);canvas.pack(side="left",fill="both",expand=True)
        f=tk.Frame(canvas,bg="#d4e0eb");win=canvas.create_window((0,0),window=f,anchor="nw")
        f.bind("<Configure>",lambda _:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(win,width=e.width))
        for d in range(len(u.DAYS)+1):
            f.columnconfigure(d,weight=0 if d==0 else 1,uniform="" if d==0 else "days")
            tk.Label(f,text="№" if not d else u.DAYS[d-1],bg=NAVY,fg="white",pady=7,font=("Segoe UI",9,"bold")).grid(row=0,column=d,sticky="nsew",padx=1,pady=1)
        for p in range(1,u.PERIODS+1):
            tk.Label(f,text=str(p),bg="#dce7f1",fg=NAVY,width=3).grid(row=p,column=0,sticky="nsew",padx=1,pady=1)
            for d in range(len(u.DAYS)):
                vals=data.get((d,p))
                label="\n".join((vals[0],vals[1],("Каб. "+vals[2]) if vals[2] else "")) if vals else "—"
                tk.Label(f,text=label,justify="center",wraplength=125,bg="#e4eef9" if vals else "white",fg=NAVY,pady=6,font=("Segoe UI",9)).grid(row=p,column=d+1,sticky="nsew",padx=1,pady=1)
    def build_week(self):
        if messagebox.askyesno("Пересборка","Заменить расписание всех групп выбранной недели?",parent=self.root):
            missed=self.scheduler.rebuild(*self.current());self.refresh_schedule()
            self.status.set(f"Неразмещённых блоков: {len(missed)}. Проверьте остатки.")
    def build_sem(self):
        sem=int(self.sem.get())
        if not messagebox.askyesno("Полугодие","Заменить расписание всех групп за полугодие?",parent=self.root):return
        missed=0
        for week in range(1,max(w[sem-1] for w in self.db.groups().values())+1):
            missed+=len(self.scheduler.rebuild(sem,week))
        self.refresh_schedule();self.status.set(f"Полугодие построено. Неразмещённых блоков: {missed}.")
    def manual_schedule(self):
        window=core.FinalSchedule(self.root,self.db)
        window.sem.set(self.sem.get());window.week.set(self.week.get());window.group.set(self.group.get())
        window.refresh();self.root.wait_window(window.win);self.refresh_schedule()
    def remaining(self):
        if self.scheduler.stale(*self.current()):raise ValueError("Пересоберите устаревшую неделю.")
        rows=self.scheduler.report(*self.current())
        core.show_table(self.root,"Остатки часов",("ID","Группа","Предмет","Преподаватель","Назначено","В расписании","Остаток"),rows)
    def catalogs(self):
        self.reset("Справочники преподавателей и групп")
        bar=ttk.Frame(self.body);bar.pack(fill="x")
        self.button(bar,"Добавить преподавателя",lambda:self.new_name("teachers"))
        self.button(bar,"Добавить предмет",lambda:self.new_name("subjects"))
        self.button(bar,"Добавить группу",self.new_group)
        self.button(bar,"Группы преподавателей",self.teacher_groups)
        tabs=ttk.Notebook(self.body);tabs.pack(fill="both",expand=True)
        for label,headers,rows in (("Преподаватели",("Ф.И.О.",),[(x,) for x in self.db.names("teachers")]),
                 ("Предметы",("Предмет",),[(x,) for x in self.db.names("subjects")]),
                 ("Группы",("Группа","Недель I","Недель II"),[(g,*w) for g,w in self.db.groups().items()])):
            frame=ttk.Frame(tabs,padding=8);tabs.add(frame,text=label);self.fill(self.table(frame,headers),rows)
    def new_name(self,kind):
        value=simpledialog.askstring("Справочник","Введите название или Ф.И.О.",parent=self.root)
        if value is not None:self.db.add_name(kind,value);self.catalogs()
    def new_group(self):
        from main import StudentGroupDialog
        dialog=StudentGroupDialog(self.root)
        if dialog.result is not None:self.db.add_group(*dialog.result);self.catalogs()
    def teacher_groups(self):
        from main import TeacherGroupDialog
        dialog=TeacherGroupDialog(self.root,self.db)
        if dialog.result is not None:self.db.save_teacher_group(*dialog.result);self.status.set("Группа преподавателей сохранена.")
    def reports(self):
        self.reset("Ҳисоботҳо — Отчёты и обмен Excel")
        bar=ttk.Frame(self.body);bar.pack(fill="x")
        self.button(bar,"Экспорт всех отчётов XLSX",self.xlsx,True)
        self.button(bar,"Шаблон импорта",self.make_template);self.button(bar,"Импорт нагрузки XLSX",self.xlsx_import)
        ttk.Label(self.body,text="Экспорт: нагрузка, сводка преподавателей, учебный план, расписание.\nИмпорт: используйте шаблон, часы за неделю. Дубликаты и неизвестные группы отклоняются.\nПеред импортом создайте резервную копию. Формулы и произвольные структуры Excel не поддерживаются.",wraplength=850).pack(anchor="w",pady=12)
        t=self.table(self.body,("Преподаватель","I часы","II часы","Год","Назначено","Вакансия","Ставки"),(240,100,100,100,100,100,90))
        self.fill(t,((n,a,b,y,c,d,round(rate,3)) for n,a,b,y,c,d,rate in summary(self.db)))
    def xlsx(self):
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension=".xlsx",filetypes=[("Excel","*.xlsx")])
        if path:core.export_excel(self.store,self.scheduler,path);self.status.set("Отчёт Excel сохранён.")
    def make_template(self):
        path=filedialog.asksaveasfilename(parent=self.root,initialfile="import_template.xlsx",defaultextension=".xlsx",filetypes=[("Excel","*.xlsx")])
        if path:template(path);self.status.set("Шаблон сохранён.")
    def xlsx_import(self):
        path=filedialog.askopenfilename(parent=self.root,filetypes=[("Excel","*.xlsx")])
        if not path:return
        rows=read_import(path,self.db)
        if messagebox.askyesno("Импорт",f"Проверено строк: {len(rows)}. Добавить их в текущую базу? Дубликаты приведут к отмене всей операции.",parent=self.root):
            import_rows(self.db,rows);self.reports();self.status.set(f"Импортировано строк: {len(rows)}.")
    def settings(self):
        self.reset("Танзимот — Настройки")
        self.cards((("Норма ставки",NORM),("Лимит",LIMIT),("Дней в неделю",len(u.DAYS)),("Уроков в день",u.PERIODS)))
        bar=ttk.Frame(self.body);bar.pack(fill="x")
        self.button(bar,"Сетка расписания",self.set_grid);self.button(bar,"Смена пароля",self.password);self.button(bar,"Резервная копия",self.backup,True)
        ttk.Label(self.body,text="База данных:\n"+str(u.unified_path())+"\n\nПароль ограничивает вход в интерфейс, но не шифрует SQLite. Храните базу и резервные копии в защищённой папке Windows.",wraplength=850).pack(anchor="w",pady=16)
    def set_grid(self):
        d=simpledialog.askinteger("Неделя","Учебных дней (5–6)",initialvalue=len(u.DAYS),minvalue=5,maxvalue=6,parent=self.root)
        if d is None:return
        p=simpledialog.askinteger("День","Уроков в день (6–12)",initialvalue=u.PERIODS,minvalue=6,maxvalue=12,parent=self.root)
        if p is not None:self.store.set_grid(d,p);self.settings();self.status.set("Сетка изменена. Пересоберите расписание.")
    def password(self):
        old=simpledialog.askstring("Пароль","Действующий пароль",show="*",parent=self.root)
        if old is None:return
        new=simpledialog.askstring("Пароль","Новый пароль (от 10 символов)",show="*",parent=self.root)
        if new is None:return
        repeat=simpledialog.askstring("Пароль","Повторите новый пароль",show="*",parent=self.root)
        if repeat!=new:raise ValueError("Пароли не совпадают.")
        self.store.password(new,old);self.status.set("Пароль изменён.")
    def backup(self):
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension=".sqlite3",filetypes=[("SQLite","*.sqlite3")])
        if path:self.store.backup(path);self.status.set("Резервная копия создана.")

def run():
    root=tk.Tk();root.withdraw()
    db=None
    try:
        db=Database(u.unified_path())
        store=core.Store(db)
        if not core.login(root,store):return
        Pro(root,db);root.deiconify();root.mainloop()
    except (sqlite3.Error,OSError,ValueError) as exc:
        messagebox.showerror("Ошибка запуска",str(exc),parent=root)
    finally:
        if db:db.conn.close()
        try:root.destroy()
        except tk.TclError:pass

def test():
    import tempfile
    from openpyxl import load_workbook
    core.test()
    with tempfile.TemporaryDirectory() as d:
        db=Database(Path(d)/"test.sqlite")
        f=Path(d)/"input.xlsx";template(f)
        w=load_workbook(f);w.active.append(("Teacher A","Math","101",2,3));w.save(f);w.close()
        rows=read_import(f,db);import_rows(db,rows)
        assert len(db.loads())==1 and db.loads()[0].year==96
        try:import_rows(db,[("Teacher B","Physics","102","1","1"),*rows])
        except ValueError:pass
        else:raise AssertionError("Duplicate accepted")
        assert len(db.loads())==1 and "Teacher B" not in db.names("teachers")
        assert summary(db)[0][3]==96
        db.conn.close()
    print("Professional import and summary tests passed.")

def smoke():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        root=tk.Tk();root.withdraw();db=Database(Path(d)/"ui-test.sqlite")
        try:
            db.save_load("Demo teacher","Demo subject","101",2,2)
            pro=Pro(root,db)
            for page in (pro.home,pro.workload,pro.plans,pro.schedule,pro.catalogs,pro.reports,pro.settings):
                page();root.update_idletasks()
        finally:
            root.destroy();db.conn.close()
    print("UI smoke passed.")

if __name__=="__main__":
    if "--self-test" in sys.argv:test()
    elif "--ui-smoke" in sys.argv:smoke()
    else:run()
