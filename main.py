import sqlite3
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from load_data import (
    GROUPS, HEADINGS, LIMIT, NORM, Database, calculate, clean_name, database_path, hours,
    save_csv, totals,
)

BG = '#eef2f7'
ACCENT = '#176a83'
FILTERS = {
    'По преподавателю': 'teacher',
    'По учебной группе': 'group',
    'По предмету': 'subject',
    'По группе преподавателей': 'teacher_group',
}


class StudentGroupDialog(simpledialog.Dialog):
    def __init__(self, parent):
        super().__init__(parent, 'Добавить учебную группу')

    def body(self, frame):
        self.fields = [tk.StringVar(value=value) for value in ('', '18', '20')]
        for i, (label, var) in enumerate(zip(
                ('Название группы', 'Недель в I полугодии', 'Недель во II полугодии'), self.fields)):
            ttk.Label(frame, text=label).grid(row=i, column=0, sticky='w', padx=8, pady=5)
            entry = ttk.Entry(frame, textvariable=var)
            entry.grid(row=i, column=1, padx=8, pady=5)
            if i == 0:
                initial = entry
        return initial

    def validate(self):
        name, first, second = (field.get().strip() for field in self.fields)
        try:
            if not name:
                raise ValueError
            weeks = int(first), int(second)
        except ValueError:
            messagebox.showwarning('Проверьте данные', 'Введите название и целое число недель для каждого полугодия.', parent=self)
            return False
        self.result = (name, *weeks)
        return True


class TeacherGroupDialog(simpledialog.Dialog):
    def __init__(self, parent, db):
        self.db = db
        self.teachers = db.names('teachers')
        super().__init__(parent, 'Группы преподавателей')

    def body(self, frame):
        self.existing = ttk.Combobox(frame, state='readonly', values=self.db.names('teacher_groups'), width=45)
        self.existing.pack(fill='x', padx=8, pady=(8, 4))
        self.existing.bind('<<ComboboxSelected>>', self.load_members)
        ttk.Label(frame, text='Выберите существующую группу или введите название новой.').pack(anchor='w', padx=8)
        self.name = ttk.Entry(frame)
        self.name.pack(fill='x', padx=8, pady=(4, 8))
        ttk.Label(frame, text='Отметьте преподавателей, которые входят в группу.').pack(anchor='w', padx=8)
        listing = ttk.Frame(frame)
        listing.pack(fill='both', expand=True, padx=8, pady=(4, 8))
        self.members = tk.Listbox(listing, selectmode='multiple', height=10, exportselection=False)
        scroll = ttk.Scrollbar(listing, command=self.members.yview)
        self.members.configure(yscrollcommand=scroll.set)
        self.members.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        for teacher in self.teachers:
            self.members.insert('end', teacher)
        return self.name

    def load_members(self, _event):
        name = self.existing.get()
        self.name.delete(0, 'end')
        self.name.insert(0, name)
        selected = self.db.members(name)
        self.members.selection_clear(0, 'end')
        for i, teacher in enumerate(self.teachers):
            if teacher in selected:
                self.members.selection_set(i)

    def validate(self):
        try:
            name = clean_name(self.name.get())
        except ValueError:
            messagebox.showwarning('Проверьте данные', 'Введите название группы преподавателей.',
                                   parent=self)
            return False
        existing = [group.casefold() for group in self.existing.cget('values')]
        if name.casefold() in existing and name.casefold() != self.existing.get().casefold():
            messagebox.showwarning('Группа уже существует',
                                   'Выберите её в списке, чтобы изменить состав.', parent=self)
            return False
        self.result = name, [self.teachers[i] for i in self.members.curselection()]
        return True


class App:
    def __init__(self, root, db):
        self.root = root
        self.db = db
        self.active_filter = (None, None)
        self.editing_id = None
        self.visible = {}
        self.fields = {name: tk.StringVar(value=value) for name, value in
                       (('teacher', ''), ('subject', ''), ('group', '101'),
                        ('weekly1', '0'), ('weekly2', '0'))}
        self.catalog_widgets = {}
        self.weeks = tk.StringVar()
        self.filter_label = tk.StringVar(value=next(iter(FILTERS)))
        self.filter_value = tk.StringVar()
        self.filter_summary = tk.StringVar()
        self.status = tk.StringVar(value='Введите часы за одну учебную неделю.')
        self.results = [tk.StringVar() for _ in range(6)]

        root.title('Тақсимоти соатҳо | 0.3')
        root.geometry('1160x720')
        root.minsize(900, 625)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', font=('Segoe UI', 10))
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG, foreground='#21364c')
        style.configure('TButton', padding=(8, 6))
        style.configure('Accent.TButton', background=ACCENT, foreground='white')
        style.map('Accent.TButton', background=[('active', '#12546b')])
        style.configure('Treeview', rowheight=28, background='white', fieldbackground='white')
        style.configure('Treeview.Heading', background='#dce7f1', foreground='#21364c',
                        font=('Segoe UI', 10, 'bold'))

        header = tk.Frame(root, bg='#17365d', padx=24, pady=12)
        header.pack(fill='x')
        tk.Label(header, text='ТАҚСИМОТИ СОАТҲО  /  0.3', bg='#17365d', fg='white',
                 font=('Segoe UI', 20, 'bold')).pack(anchor='w')
        tk.Label(header, text='Учебная нагрузка  •  2026–2027', bg='#17365d', fg='#d5e4f4',
                 font=('Segoe UI', 11)).pack(anchor='w')

        body = ttk.Frame(root, padding=(15, 10))
        body.pack(fill='both', expand=True)
        self.build_form(body)
        self.build_filters(body)
        self.build_table(body)
        self.build_totals(body)
        ttk.Label(body, textvariable=self.status, wraplength=840).pack(anchor='w')
        self.refresh_catalogs()
        self.refresh()

    def build_form(self, body):
        form = ttk.Frame(body)
        form.pack(fill='x')
        fields = (('teacher', 'Преподаватель (Ф.И.О.)'), ('subject', 'Предмет'),
                  ('group', 'Учебная группа'), ('weekly1', 'I полугодие, ч/нед'),
                  ('weekly2', 'II полугодие, ч/нед'))
        for column, (key, label) in enumerate(fields):
            cell = ttk.Frame(form)
            cell.grid(row=0, column=column, sticky='ew', padx=4)
            form.columnconfigure(column, weight=3 if column < 2 else 1)
            ttk.Label(cell, text=label).pack(anchor='w')
            if column < 3:
                widget = ttk.Combobox(cell, textvariable=self.fields[key], width=14,
                                      state='readonly' if key == 'group' else 'normal')
                self.catalog_widgets[key] = widget
                ttk.Button(cell, text='+', width=2, command=lambda k=key: self.add_to_catalog(k)).pack(
                    side='right', padx=(3, 0), pady=3)
            else:
                widget = ttk.Entry(cell, textvariable=self.fields[key], width=14)
            widget.pack(fill='x', expand=True, pady=5)
        self.fields['group'].trace_add('write', self.update_weeks)
        ttk.Label(body, textvariable=self.weeks).pack(anchor='w', pady=(0, 5))

        bar = ttk.Frame(body)
        bar.pack(fill='x', pady=(0, 8))
        self.add_button = ttk.Button(bar, text='Добавить', command=self.save_row, style='Accent.TButton')
        self.add_button.pack(side='left', padx=(0, 5))
        self.cancel_button = ttk.Button(bar, text='Отменить правку', command=self.cancel_edit)
        self.cancel_button.pack(side='left', padx=(0, 5))
        self.cancel_button.state(['disabled'])
        for label, action in (
            ('Редактировать', self.edit_selected),
            ('Удалить выбранные', self.delete_selected),
            ('Группы преподавателей', self.manage_teacher_groups),
            ('Сохранить CSV', self.export),
        ):
            ttk.Button(bar, text=label, command=action).pack(side='left', padx=(0, 5))

        menu = tk.Menu(self.root)
        table_menu = tk.Menu(menu, tearoff=False)
        table_menu.add_command(label='Очистить таблицу…', command=self.clear)
        menu.add_cascade(label='Таблица', menu=table_menu)
        self.root.configure(menu=menu)

    def build_filters(self, body):
        bar = ttk.Frame(body)
        bar.pack(fill='x', pady=(0, 5))
        kind = ttk.Combobox(bar, textvariable=self.filter_label, state='readonly',
                            values=list(FILTERS), width=25)
        kind.pack(side='left', padx=(0, 5))
        kind.bind('<<ComboboxSelected>>', lambda _: self.update_filter_values())
        self.filter_picker = ttk.Combobox(bar, textvariable=self.filter_value, state='readonly', width=28)
        self.filter_picker.pack(side='left', padx=(0, 5))
        ttk.Button(bar, text='Запрос', command=self.apply_filter).pack(side='left', padx=(0, 5))
        ttk.Button(bar, text='Показать все', command=self.show_all).pack(side='left')
        ttk.Label(body, textvariable=self.filter_summary).pack(anchor='w', pady=(0, 4))

    def build_table(self, body):
        frame = ttk.Frame(body)
        frame.pack(fill='both', expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(frame, columns=tuple(range(len(HEADINGS))),
                                 show='headings', selectmode='extended')
        order = (9, 0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11)
        self.tree.configure(displaycolumns=tuple(str(i) for i in order))
        widths = (155, 71, 68, 70, 56, 56, 68, 68, 70, 168, 85, 119)
        for i, (title, width) in enumerate(zip(HEADINGS, widths)):
            self.tree.heading(str(i), text=title)
            align_left = i in (0, 9)
            self.tree.column(str(i), width=width, minwidth=width, stretch=align_left,
                             anchor='w' if align_left else 'center')
        self.tree.tag_configure('vacant', background='#fff1d6')
        self.tree.bind('<Double-1>', self.on_row_double_click)
        vertical = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')

    def build_totals(self, body):
        cards = ttk.Frame(body)
        cards.pack(fill='x', pady=8)
        labels = ('I полугодие', 'II полугодие', 'За год', f'Ставки ({NORM} ч.)',
                  'Назначено часов', 'Вакантные часы')
        for i, (label, var) in enumerate(zip(labels, self.results)):
            cards.columnconfigure(i, weight=1, uniform='cards')
            card = tk.Frame(cards, bg='white', padx=9, pady=6)
            card.grid(row=0, column=i, sticky='nsew', padx=3)
            tk.Label(card, text=label, bg='white', fg='#52677e',
                     font=('Segoe UI', 10)).pack(anchor='w')
            tk.Label(card, textvariable=var, bg='white', fg=ACCENT,
                     font=('Segoe UI', 19, 'bold')).pack(anchor='w')

    def update_weeks(self, *_):
        group = self.fields['group'].get()
        if group in self.student_groups:
            first, second = self.student_groups[group]
            self.weeks.set(f'Учебные недели — I: {first}, II: {second}. Лимит на преподавателя: {hours(LIMIT)} ч. в год.')
        else:
            self.weeks.set('Выберите учебную группу.')

    def refresh_catalogs(self):
        self.student_groups = self.db.groups()
        self.options = {'teacher': self.db.names('teachers'), 'subject': self.db.names('subjects'),
                        'group': list(self.student_groups), 'teacher_group': self.db.names('teacher_groups')}
        for key, widget in self.catalog_widgets.items():
            widget.configure(values=self.options[key])
        self.update_weeks()
        self.update_filter_values()

    def update_filter_values(self):
        names = self.options[FILTERS[self.filter_label.get()]]
        self.filter_picker.configure(values=names)
        if self.filter_value.get() not in names:
            self.filter_value.set(names[0] if names else '')

    def apply_filter(self):
        value = self.filter_value.get()
        if not value:
            self.status.set('Сначала добавьте запись в выбранный справочник.')
            return
        self.refresh_catalogs()
        self.active_filter = FILTERS[self.filter_label.get()], value
        self.refresh()
        self.status.set('Запрос выполнен.')

    def show_all(self):
        self.refresh_catalogs()
        self.active_filter = (None, None)
        self.refresh()
        self.status.set('Показана вся нагрузка.')

    def refresh(self):
        rows = self.db.query(*self.active_filter)
        self.visible = {row.id: row for row in rows}
        self.tree.delete(*self.tree.get_children())
        for row in rows:
            tags = ('vacant',) if row.vacant else ()
            self.tree.insert('', 'end', iid=str(row.id), values=row.values(), tags=tags)
        a, b, year, assigned, vacant = totals(rows)
        for var, value in zip(self.results, (hours(a), hours(b), hours(year),
                                             f'{year / NORM:.2f}'.replace('.', ','),
                                             hours(assigned), hours(vacant))):
            var.set(value)
        kind, name = self.active_filter
        label = next((label for label, key in FILTERS.items() if key == kind), 'Вся нагрузка')
        self.filter_summary.set(f'{label} — {name}  ·  Строк: {len(rows)}' if name
                                else f'{label}  ·  Строк: {len(rows)}')

    def add_to_catalog(self, key):
        try:
            if key == 'group':
                dialog = StudentGroupDialog(self.root)
                if dialog.result is None:
                    return
                name = self.db.add_group(*dialog.result)
            else:
                title = 'Добавить преподавателя' if key == 'teacher' else 'Добавить предмет'
                label = 'Ф.И.О. преподавателя' if key == 'teacher' else 'Название предмета'
                value = simpledialog.askstring(title, label, initialvalue=self.fields[key].get(), parent=self.root)
                if value is None:
                    return
                name = self.db.add_name('teachers' if key == 'teacher' else 'subjects', value)
            self.refresh_catalogs()
            self.fields[key].set(name)
            self.status.set(f'В справочнике доступно: {name}')
        except (ValueError, sqlite3.Error) as exc:
            self.show_error(exc)

    def manage_teacher_groups(self):
        try:
            dialog = TeacherGroupDialog(self.root, self.db)
            if dialog.result is None:
                return
            name = self.db.save_teacher_group(*dialog.result)
            self.refresh_catalogs()
            self.refresh()
            self.filter_label.set('По группе преподавателей')
            self.update_filter_values()
            self.filter_value.set(name)
            self.status.set(f'Группа преподавателей сохранена: {name}')
        except (ValueError, sqlite3.Error) as exc:
            self.show_error(exc)

    def save_row(self):
        was_editing = self.editing_id is not None
        try:
            row_id = self.db.save_load(
                self.fields['teacher'].get(), self.fields['subject'].get(),
                self.fields['group'].get(), self.fields['weekly1'].get(),
                self.fields['weekly2'].get(), row_id=self.editing_id,
            )
            self.cancel_edit(update_status=False)
            self.refresh_catalogs()
            self.refresh()
            status = 'Изменения сохранены.' if was_editing else 'Строка добавлена.'
            if row_id in self.visible:
                iid = str(row_id)
                self.tree.selection_set(iid)
                self.tree.see(iid)
                if self.visible[row_id].vacant:
                    status += f' Вакантные часы в этой строке: {hours(self.visible[row_id].vacant)}.'
            else:
                status += ' Нажмите «Показать все», чтобы увидеть эту строку.'
            self.status.set(status)
        except (ValueError, sqlite3.Error) as exc:
            self.show_error(exc)

    def edit_selected(self):
        selected = self.tree.selection()
        if len(selected) != 1:
            self.status.set('Выберите одну строку для редактирования.')
            return
        row = self.visible[int(selected[0])]
        self.editing_id = row.id
        for key, var in self.fields.items():
            value = getattr(row, key)
            var.set(str(value).replace('.', ',') if key.startswith('weekly') else value)
        self.add_button.configure(text='Сохранить изменения')
        self.cancel_button.state(['!disabled'])
        self.status.set('Измените данные и нажмите «Сохранить изменения».')

    def on_row_double_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            self.tree.selection_set(iid)
            self.edit_selected()

    def cancel_edit(self, update_status=True):
        self.editing_id = None
        self.add_button.configure(text='Добавить')
        self.cancel_button.state(['disabled'])
        if update_status:
            self.status.set('Правка отменена. Можно добавить новую строку.')

    def delete_selected(self):
        ids = tuple(int(iid) for iid in self.tree.selection())
        if ids and messagebox.askyesno('Удалить строки', f'Удалить выбранные строки ({len(ids)})?', parent=self.root):
            self.delete(ids, 'Выбранные строки удалены.')

    def clear(self):
        ids = [row.id for row in self.db.loads()]
        if ids and messagebox.askyesno('Очистить таблицу', 'Удалить все строки нагрузки, включая скрытые запросом?', parent=self.root):
            self.delete(ids, 'Таблица очищена.')

    def delete(self, ids, status):
        try:
            self.db.delete_loads(ids)
            if self.editing_id in ids:
                self.cancel_edit(update_status=False)
            self.refresh()
            self.status.set(status)
        except sqlite3.Error as exc:
            self.show_error(exc)

    def export(self):
        if not self.visible:
            messagebox.showinfo('Экспорт', 'Нет строк для сохранения.', parent=self.root)
            return
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension='.csv',
                                            filetypes=[('CSV для Excel', '*.csv')],
                                            initialfile='nagruzka.csv')
        if path:
            try:
                save_csv(path, list(self.visible.values()))
                self.status.set('Отчёт сохранён: ' + path)
            except OSError as exc:
                self.show_error(exc)

    def show_error(self, exc):
        messagebox.showerror('Ошибка', str(exc), parent=self.root)


def main():
    root = tk.Tk()
    try:
        db = Database(database_path())
    except (OSError, sqlite3.Error) as exc:
        root.withdraw()
        messagebox.showerror('Ошибка открытия базы', str(exc), parent=root)
        root.destroy()
        return
    try:
        App(root, db)
        root.mainloop()
    finally:
        db.conn.close()


def self_test():
    import csv
    import tempfile
    from pathlib import Path

    assert len(GROUPS) == 44
    assert calculate('101', 5, 5)[4:] == (90, 100, 190)
    assert calculate('121', 5, 5)[4:] == (80, 80, 160)
    assert calculate('124', 5, 5)[4:] == (90, 100, 190)
    assert calculate('204', 10, 0)[4:] == (180, 0, 180)
    assert calculate('220', '2,5', 0)[4:] == (45, 0, 45)
    assert calculate('201', 0, 0)[-1] == 0
    assert (calculate('101', 20, 0)[-1] + calculate('201', 20, 0)[-1]) / NORM == 1
    for bad in ('-1', 'NaN', 'inf', 'abc'):
        try:
            calculate('101', bad, 0)
        except ValueError:
            continue
        raise AssertionError(bad)

    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        path = base / 'test.sqlite3'
        db = Database(path)
        assert db.groups() == dict(sorted(GROUPS.items()))
        first = db.save_load('Алиев', 'Математика', '101', 30, 0)
        second = db.save_load('  алиев  ', 'Физика', '121', 0, '33,75')
        assert totals(db.query('teacher', 'Алиев'))[2:] == (1080, 1080, 0)
        group = db.add_group('301', 10, 15)
        third = db.save_load('Алиев', 'Физика', group, 10, 0)
        db.save_load('Саидов', 'Физика', group, 10, 0)
        assert db.names('teachers') == ['Алиев', 'Саидов']
        assert [(r.assigned, r.vacant) for r in db.query('group', group)] == [(0, 100), (100, 0)]
        db.save_load('Алиев', 'Физика', '121', 0, '31,25', row_id=second)
        team = db.save_teacher_group('Преподаватели точных наук', ['Алиев'])
        assert [(r.id, r.assigned, r.vacant) for r in db.query('teacher_group', team)] == [
            (first, 540, 0), (second, 500, 0), (third, 40, 60)]
        assert totals(db.query('subject', 'Физика'))[2:] == (700, 640, 60)
        report = base / 'report.csv'
        save_csv(report, db.query('group', group))
        with report.open(encoding='utf-8-sig', newline='') as file:
            lines = list(csv.reader(file, delimiter=';'))
        assert lines[0] == list(HEADINGS)
        assert lines[1][-3:] == ['Алиев', '40', '60']
        db.conn.close()

        db = Database(path)
        assert db.groups()[group] == (10, 15)
        assert db.members(team) == {'Алиев'}
        db.delete_loads([first])
        assert totals(db.query('teacher', 'Алиев'))[2:] == (600, 600, 0)
        db.conn.close()
    print('Проверки расчётов, запросов, сохранения и CSV пройдены.')


if __name__ == '__main__':
    if '--self-test' in sys.argv:
        self_test()
    else:
        main()
