"""One bilingual desktop app with OS-authorized local administrator recovery."""
import ctypes
import os
import sqlite3
import sys
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch

from editions.ru import lyceum_pro as ru
from editions.tj import lyceum_pro as tj

MODULES={"ru":ru,"tj":tj}
TEXT={
"ru":{
"title":"Распределение часов • Professional 2.2",
"subtitle":"Учебный отдел • Вход администратора",
"user":"Имя пользователя","password":"Пароль","login":"Войти",
"setup":"Создать пароль администратора","recover":"Восстановить пароль администратора",
"language":"Язык интерфейса","switch":"Сменить язык интерфейса",
"new":"Новый пароль (не менее 10 символов)","repeat":"Повторите новый пароль",
"mismatch":"Пароли не совпадают.","short":"Пароль должен содержать не менее 10 символов.",
"wrong":"Неверное имя пользователя или пароль.","error":"Ошибка","success":"Готово",
"reset_ok":"Пароль администратора заменён. Введите новый пароль для входа.",
"reset_confirm":"Заменить пароль локального администратора? Учебные данные останутся без изменений.",
"not_admin":"Для восстановления закройте программу и запустите EXE от имени администратора Windows (правой кнопкой → Запуск от имени администратора). Подтвердите UAC. Используйте тот же профиль Windows, в котором хранится база.",
"reset_denied":"Восстановление доступно только в процессе с правами администратора Windows.",
"first":"Первый запуск: создайте пароль для учётной записи admin.",
"existing":"Вход: admin. Используйте действующий пароль программы.",
"switch_confirm":"Сохранённые данные не изменятся. Несохранённый ввод в формах будет сброшен. Сменить язык?",
"switch_tip":"Русский / Тоҷикӣ — меняется весь интерфейс и заголовки новых отчётов.",
"exit":"Выход","locked":"Слишком много неверных попыток. Подождите 15 секунд.",
},
"tj":{
"title":"Тақсимоти соатҳо • Касбӣ 2.2",
"subtitle":"Шуъбаи таълим • Вуруди маъмур",
"user":"Номи истифодабаранда","password":"Рамз","login":"Ворид шудан",
"setup":"Сохтани рамзи маъмур","recover":"Барқарор кардани рамзи маъмур",
"language":"Забони интерфейс","switch":"Иваз кардани забони интерфейс",
"new":"Рамзи нав (на камтар аз 10 аломат)","repeat":"Рамзи навро такрор кунед",
"mismatch":"Рамзҳо мувофиқат намекунанд.","short":"Рамз бояд на камтар аз 10 аломат дошта бошад.",
"wrong":"Номи истифодабаранда ё рамз нодуруст аст.","error":"Хатогӣ","success":"Иҷро шуд",
"reset_ok":"Рамзи маъмур иваз шуд. Барои вуруд рамзи навро ворид кунед.",
"reset_confirm":"Рамзи маъмури маҳаллӣ иваз карда шавад? Додаҳои таълимӣ тағйир намеёбанд.",
"not_admin":"Барои барқарорсозӣ барномаро пӯшед ва EXE-ро аз номи маъмури Windows иҷро кунед (тугмаи рости муш → Run as administrator). UAC-ро тасдиқ кунед. Ҳамон профили Windows-ро истифода баред, ки пойгоҳи додаҳо дар он нигоҳ дошта мешавад.",
"reset_denied":"Барқарорсозӣ танҳо бо ҳуқуқи маъмури Windows имконпазир аст.",
"first":"Оғози аввал: барои ҳисоби admin рамз созед.",
"existing":"Вуруд: admin. Рамзи амалкунандаи барномаро истифода баред.",
"switch_confirm":"Додаҳои сабтшуда тағйир намеёбанд. Маълумоти сабтнашудаи шаклҳо пок мешавад. Забон иваз карда шавад?",
"switch_tip":"Русский / Тоҷикӣ — интерфейс ва сарлавҳаҳои ҳисоботи нав иваз мешаванд.",
"exit":"Баромад","locked":"Кӯшишҳои нодуруст зиёданд. 15 сония интизор шавед.",
}}

def elevated():
    if os.name!="nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError,OSError):
        return False

def save_language(store,lang):
    if lang not in MODULES:
        raise ValueError("Unsupported language")
    with store.conn:
        store.conn.execute("INSERT OR REPLACE INTO final_config VALUES (?,?)",("ui_language",lang))

def recover_password(store,new,lang):
    """Only an elevated Windows process can reset this local application's credential."""
    t=TEXT[lang]
    if not elevated():
        raise PermissionError(t["reset_denied"])
    if len(new)<10:
        raise ValueError(t["short"])
    salt=os.urandom(32)
    digest=store.digest(new,salt)
    with store.conn:
        store.conn.execute("""CREATE TABLE IF NOT EXISTS admin_recovery_log(
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, occurred_utc TEXT NOT NULL, event TEXT NOT NULL)""")
        store.conn.execute("INSERT OR REPLACE INTO final_auth VALUES (1,?,?)",(salt,digest))
        store.conn.execute("INSERT INTO admin_recovery_log(occurred_utc,event) VALUES (?,?)",
                           (datetime.now(timezone.utc).isoformat(),"windows_admin_password_reset"))

def new_password(root,lang):
    t=TEXT[lang]; MODULES[lang].localize_dialog_buttons()
    p=simpledialog.askstring(t["title"],t["new"],show="*",parent=root)
    if p is None:return None
    if len(p)<10:
        messagebox.showerror(t["error"],t["short"],parent=root);return None
    q=simpledialog.askstring(t["title"],t["repeat"],show="*",parent=root)
    if q!=p:
        messagebox.showerror(t["error"],t["mismatch"],parent=root);return None
    return p

class Login:
    def __init__(self,root,store,lang):
        self.root=root;self.store=store;self.lang=lang
        self.ok=False;self.attempts=0;self.locked=False
        self.username=tk.StringVar(value="admin");self.secret=tk.StringVar()
        root.configure(bg="#edf2f7")
        root.geometry("620x490");root.minsize(570,460)
        root.protocol("WM_DELETE_WINDOW",root.quit)
        self.draw()
    def draw(self):
        t=TEXT[self.lang];MODULES[self.lang].localize_dialog_buttons()
        self.root.title(t["title"])
        for w in self.root.winfo_children():w.destroy()
        outer=tk.Frame(self.root,bg="#152b46",padx=25,pady=16);outer.pack(fill="x")
        tk.Label(outer,text=t["title"],bg="#152b46",fg="white",font=("Segoe UI",17,"bold")).pack(anchor="w")
        tk.Label(outer,text=t["subtitle"],bg="#152b46",fg="#b9d8eb",font=("Segoe UI",11)).pack(anchor="w")
        f=ttk.Frame(self.root,padding=22);f.pack(fill="both",expand=True)
        ttk.Label(f,text=t["language"]).pack(anchor="w")
        choice=ttk.Combobox(f,values=("Русский","Тоҷикӣ"),state="readonly")
        choice.set("Тоҷикӣ" if self.lang=="tj" else "Русский");choice.pack(fill="x",pady=(0,8))
        choice.bind("<<ComboboxSelected>>",lambda _:self.change("tj" if choice.get()=="Тоҷикӣ" else "ru"))
        ttk.Label(f,text=t["existing"] if self.store.configured() else t["first"],wraplength=520).pack(anchor="w",pady=7)
        ttk.Label(f,text=t["user"]).pack(anchor="w")
        ttk.Entry(f,textvariable=self.username).pack(fill="x",pady=(0,8))
        ttk.Label(f,text=t["password"]).pack(anchor="w")
        entry=ttk.Entry(f,textvariable=self.secret,show="*");entry.pack(fill="x")
        entry.bind("<Return>",lambda _:self.submit());entry.focus_set()
        self.btn=ttk.Button(f,text=t["login"] if self.store.configured() else t["setup"],command=self.submit)
        self.btn.pack(fill="x",pady=10)
        if self.locked:self.btn.state(["disabled"])
        if self.store.configured():
            ttk.Button(f,text=t["recover"],command=self.reset).pack(fill="x")
        ttk.Button(f,text=t["exit"],command=self.root.quit).pack(fill="x",pady=6)
    def change(self,lang):
        self.lang=lang;self.secret.set("");save_language(self.store,lang);self.draw()
    def submit(self):
        if self.locked:return
        t=TEXT[self.lang]
        if not self.store.configured():
            p=new_password(self.root,self.lang)
            if p is None:return
            self.store.password(p);self.secret.set("");self.draw();return
        if self.username.get().strip().casefold()=="admin" and self.store.verify(self.secret.get()):
            self.secret.set("");save_language(self.store,self.lang);self.ok=True;self.root.quit();return
        self.secret.set("");self.attempts+=1
        messagebox.showerror(t["error"],t["wrong"],parent=self.root)
        if self.attempts>=3:
            self.locked=True;self.btn.state(["disabled"])
            messagebox.showwarning(t["error"],t["locked"],parent=self.root)
            self.root.after(15000,self.unlock)
    def unlock(self):
        self.locked=False;self.attempts=0
        if self.btn.winfo_exists():self.btn.state(["!disabled"])
    def reset(self):
        t=TEXT[self.lang]
        if not elevated():
            messagebox.showinfo(t["recover"],t["not_admin"],parent=self.root);return
        if not messagebox.askyesno(t["recover"],t["reset_confirm"]+"\n\n"+str(ru.u.unified_path()),parent=self.root):
            return
        p=new_password(self.root,self.lang)
        if p is None:return
        try:recover_password(self.store,p,self.lang)
        except (PermissionError,ValueError,sqlite3.Error) as exc:
            messagebox.showerror(t["error"],str(exc),parent=self.root);return
        self.secret.set("");self.username.set("admin");self.attempts=0
        messagebox.showinfo(t["success"],t["reset_ok"],parent=self.root)

def build_app(root,db,lang,switch):
    module=MODULES[lang];t=TEXT[lang]
    module.localize_dialog_buttons()
    class BilingualPro(module.Pro):
        def settings(self):
            super().settings()
            bar=ttk.Frame(self.body,padding=8);bar.pack(fill="x")
            ttk.Label(bar,text=t["language"]+":").pack(side="left",padx=(0,8))
            for label,code in (("Русский","ru"),("Тоҷикӣ","tj")):
                b=ttk.Button(bar,text=label,command=lambda x=code:self.change_language(x))
                b.pack(side="left",padx=4)
                if code==lang:b.state(["disabled"])
            ttk.Label(self.body,text=t["switch_tip"],wraplength=800).pack(anchor="w")
        def change_language(self,new):
            if new==lang:return
            if messagebox.askyesno(t["switch"],t["switch_confirm"],parent=root):
                save_language(self.store,new);switch(new)
    app=BilingualPro(root,db)
    root.title(t["title"])
    return app

def run():
    lang="tj";authenticated=False
    while True:
        root=tk.Tk();root.withdraw();db=None;next_lang=None
        try:
            mod=MODULES[lang]
            db=mod.Database(mod.u.unified_path());store=mod.core.Store(db)
            if not authenticated:
                saved=store.get("ui_language","tj")
                lang=saved if saved in MODULES else "tj"
                screen=Login(root,store,lang)
                root.deiconify();root.mainloop()
                if not screen.ok:return
                lang=screen.lang;authenticated=True
                for w in root.winfo_children():w.destroy()
                db.conn.close();db=None
                mod=MODULES[lang];db=mod.Database(mod.u.unified_path())
            def switch(value):
                nonlocal next_lang
                next_lang=value;root.quit()
            root.protocol("WM_DELETE_WINDOW",root.quit)
            build_app(root,db,lang,switch)
            root.deiconify();root.mainloop()
        except (sqlite3.Error,OSError,ValueError) as exc:
            messagebox.showerror(TEXT[lang]["error"],str(exc),parent=root);return
        finally:
            if db is not None:db.conn.close()
            try:root.destroy()
            except tk.TclError:pass
        if next_lang is None:return
        lang=next_lang

def test():
    import tempfile
    for mod in MODULES.values():mod.test()
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"test.sqlite3"
        db=ru.Database(path);store=ru.core.Store(db);store.apply_grid()
        store.password("original-test-pass")
        db.save_load("Teacher A","Math","101",2,3)
        scheduler=ru.u.Scheduler(db);scheduler.rebuild(1,1)
        with patch(__name__+".elevated",return_value=False):
            try:recover_password(store,"new-test-password","ru")
            except PermissionError:pass
            else:raise AssertionError("Unauthorized recovery allowed")
        assert store.verify("original-test-pass")
        with patch(__name__+".elevated",return_value=True):
            recover_password(store,"new-test-password","ru")
        assert not store.verify("original-test-pass") and store.verify("new-test-password")
        assert len(db.loads())==1 and len(scheduler.slots(1,1))==2
        assert db.conn.execute("SELECT count(*) FROM admin_recovery_log").fetchone()[0]==1
        save_language(store,"tj");db.conn.close()
        db=tj.Database(path);store=tj.core.Store(db);store.apply_grid()
        assert store.verify("new-test-password") and store.get("ui_language","ru")=="tj"
        assert not tj.u.Scheduler(db).stale(1,1)
        assert len(db.loads())==1;db.conn.close()
    print("Bilingual and authorized recovery tests passed.")

def smoke():
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"ui.sqlite3"
        for lang,mod in MODULES.items():
            root=tk.Tk();root.withdraw();db=mod.Database(path)
            try:
                store=mod.core.Store(db)
                screen=Login(root,store,lang);root.update_idletasks()
                for w in root.winfo_children():w.destroy()
                app=build_app(root,db,lang,lambda x:None)
                for page in (app.home,app.workload,app.plans,app.schedule,app.catalogs,app.reports,app.settings):
                    page();root.update_idletasks()
            finally:
                root.destroy();db.conn.close()
    print("Bilingual login and screen smoke passed.")

if __name__=="__main__":
    if "--self-test" in sys.argv:test()
    elif "--ui-smoke" in sys.argv:smoke()
    else:run()
