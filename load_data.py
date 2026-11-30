import csv
import math
import os
import sqlite3
from dataclasses import dataclass
from decimal import Decimal, DecimalException
from pathlib import Path

NORM = 720
LIMIT = Decimal(NORM) * Decimal('1.5')
GROUPS = {**{str(i): (18, 20) for i in range(101, 121)},
          **{str(i): (16, 16) for i in range(121, 124)},
          '124': (18, 20),
          **{str(i): (18, 18) for i in range(201, 221)}}

HEADINGS = ('Предмет', 'Группа', 'I ч/нед', 'II ч/нед', 'I нед.', 'II нед.',
            'I часы', 'II часы', 'Год', 'Преподаватель', 'Назначено', 'Вакантные часы')


def calculate(group, first, second, groups=GROUPS):
    w1, w2 = groups[group]
    try:
        a, b = (Decimal(str(x).strip().replace(',', '.')) for x in (first, second))
        if not all(x.is_finite() and x >= 0 for x in (a, b)):
            raise ValueError
        half1, half2 = a * w1, b * w2
        year = half1 + half2
        if not math.isfinite(year):
            raise ValueError
    except (DecimalException, ValueError):
        raise ValueError('Введите конечные неотрицательные числа.') from None
    return a, b, w1, w2, half1, half2, year


def hours(x):
    if not x:
        return '0'
    # Keep input precision so small positive vacancies stay visible.
    normalized = x.normalize()
    spec = 'E' if abs(normalized.adjusted()) > 20 else 'f'
    return format(normalized, spec).replace('.', ',')


def safe_text(s):
    return "'" + s if s.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else s


def clean_name(value):
    name = ' '.join(value.split())
    if not name:
        raise ValueError('Введите название или Ф.И.О.')
    return name


@dataclass(frozen=True)
class Load:
    id: int
    teacher: str
    subject: str
    group: str
    weekly1: Decimal
    weekly2: Decimal
    weeks1: int
    weeks2: int
    half1: Decimal
    half2: Decimal
    year: Decimal
    assigned: Decimal
    vacant: Decimal

    def values(self):
        return (self.subject, self.group, hours(self.weekly1), hours(self.weekly2),
                self.weeks1, self.weeks2, hours(self.half1), hours(self.half2),
                hours(self.year), self.teacher, hours(self.assigned), hours(self.vacant))


def database_path():
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        base = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
    return base / 'TaqsimotiSoat' / '2026-2027.sqlite3'


class Database:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute('PRAGMA foreign_keys = ON')
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS teachers (
                name TEXT PRIMARY KEY, name_key TEXT NOT NULL UNIQUE);
            CREATE TABLE IF NOT EXISTS subjects (
                name TEXT PRIMARY KEY, name_key TEXT NOT NULL UNIQUE);
            CREATE TABLE IF NOT EXISTS student_groups (
                name TEXT PRIMARY KEY, name_key TEXT NOT NULL UNIQUE,
                weeks1 INTEGER NOT NULL, weeks2 INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS teacher_groups (
                name TEXT PRIMARY KEY, name_key TEXT NOT NULL UNIQUE);
            CREATE TABLE IF NOT EXISTS membership (
                teacher_group TEXT NOT NULL REFERENCES teacher_groups(name),
                teacher TEXT NOT NULL REFERENCES teachers(name),
                PRIMARY KEY (teacher_group, teacher));
            CREATE TABLE IF NOT EXISTS loads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher TEXT NOT NULL REFERENCES teachers(name),
                subject TEXT NOT NULL REFERENCES subjects(name),
                student_group TEXT NOT NULL REFERENCES student_groups(name),
                weekly1 TEXT NOT NULL, weekly2 TEXT NOT NULL);
        """)
        with self.conn:
            self.conn.executemany(
                'INSERT OR IGNORE INTO student_groups VALUES (?, ?, ?, ?)',
                [(name, name, *weeks) for name, weeks in GROUPS.items()],
            )

    def names(self, catalog):
        query = {
            'teachers': 'SELECT name FROM teachers ORDER BY name_key',
            'subjects': 'SELECT name FROM subjects ORDER BY name_key',
            'teacher_groups': 'SELECT name FROM teacher_groups ORDER BY name_key',
        }[catalog]
        return [name for name, in self.conn.execute(query)]

    def groups(self):
        return {name: (w1, w2) for name, w1, w2 in self.conn.execute(
            'SELECT name, weeks1, weeks2 FROM student_groups ORDER BY name_key')}

    def _store_name(self, catalog, value):
        table = {'teachers': 'teachers', 'subjects': 'subjects'}[catalog]
        name = clean_name(value)
        key = name.casefold()
        self.conn.execute(f'INSERT OR IGNORE INTO {table} VALUES (?, ?)', (name, key))
        return self.conn.execute(
            f'SELECT name FROM {table} WHERE name_key = ?', (key,)).fetchone()[0]

    def add_name(self, catalog, value):
        with self.conn:
            return self._store_name(catalog, value)

    def add_group(self, value, first, second):
        name = clean_name(value)
        if any(n < 0 or n > 52 for n in (first, second)) or not 1 <= first + second <= 52:
            raise ValueError('Введите от 1 до 52 учебных недель в сумме за год.')
        try:
            with self.conn:
                self.conn.execute('INSERT INTO student_groups VALUES (?, ?, ?, ?)',
                                  (name, name.casefold(), first, second))
        except sqlite3.IntegrityError:
            raise ValueError('Учебная группа с таким названием уже существует.') from None
        return name

    def members(self, name):
        return {teacher for teacher, in self.conn.execute(
            'SELECT teacher FROM membership WHERE teacher_group = ?', (name,))}

    def save_teacher_group(self, value, teachers):
        name = clean_name(value)
        key = name.casefold()
        with self.conn:
            self.conn.execute('INSERT OR IGNORE INTO teacher_groups VALUES (?, ?)', (name, key))
            name = self.conn.execute(
                'SELECT name FROM teacher_groups WHERE name_key = ?', (key,)).fetchone()[0]
            self.conn.execute('DELETE FROM membership WHERE teacher_group = ?', (name,))
            self.conn.executemany('INSERT INTO membership VALUES (?, ?)',
                                  [(name, teacher) for teacher in teachers])
        return name

    def save_load(self, teacher, subject, group, first, second, row_id=None):
        groups = self.groups()
        if group not in groups:
            raise ValueError('Выберите учебную группу.')
        a, b, *_ = calculate(group, first, second, groups)
        with self.conn:
            # One transaction covers the new catalog entries and the workload row.
            teacher = self._store_name('teachers', teacher)
            subject = self._store_name('subjects', subject)
            values = (teacher, subject, group, str(a), str(b))
            if row_id is None:
                cursor = self.conn.execute(
                    'INSERT INTO loads (teacher, subject, student_group, weekly1, weekly2) '
                    'VALUES (?, ?, ?, ?, ?)', values)
                row_id = cursor.lastrowid
            else:
                cursor = self.conn.execute(
                    'UPDATE loads SET teacher = ?, subject = ?, student_group = ?, '
                    'weekly1 = ?, weekly2 = ? WHERE id = ?', (*values, row_id))
                if not cursor.rowcount:
                    raise ValueError('Эта строка уже удалена. Обновите запрос.')
        return row_id

    def delete_loads(self, ids):
        with self.conn:
            self.conn.executemany('DELETE FROM loads WHERE id = ?', [(row_id,) for row_id in ids])

    def loads(self):
        remaining = {}
        result = []
        query = """
            SELECT l.id, l.teacher, l.subject, l.student_group, l.weekly1, l.weekly2,
                   g.weeks1, g.weeks2
            FROM loads l JOIN student_groups g ON g.name = l.student_group ORDER BY l.id
        """
        for row_id, teacher, subject, group, first, second, w1, w2 in self.conn.execute(query):
            a, b, _, _, half1, half2, year = calculate(group, first, second, {group: (w1, w2)})
            available = remaining.get(teacher, LIMIT)
            assigned = min(available, year)
            remaining[teacher] = available - assigned
            result.append(Load(row_id, teacher, subject, group, a, b, w1, w2,
                               half1, half2, year, assigned, year - assigned))
        return result

    def query(self, kind=None, value=None):
        # Allocation always uses the full annual workload before filtering.
        rows = self.loads()
        if kind == 'teacher_group':
            members = self.members(value)
            return [row for row in rows if row.teacher in members]
        if kind:
            return [row for row in rows if getattr(row, kind) == value]
        return rows


def totals(rows):
    return tuple(sum((getattr(row, field) for row in rows), Decimal(0))
                 for field in ('half1', 'half2', 'year', 'assigned', 'vacant'))


def save_csv(path, rows):
    teachers = {row.teacher for row in rows}
    with open(path, 'w', newline='', encoding='utf-8-sig') as file:
        writer = csv.writer(file, delimiter=';')
        if len(teachers) == 1:
            writer.writerow(['Преподаватель', safe_text(next(iter(teachers)))])
        writer.writerow(HEADINGS)
        for row in rows:
            values = list(row.values())
            for index in (0, 1, 9):
                values[index] = safe_text(values[index])
            writer.writerow(values)
        a, b, year, assigned, vacant = totals(rows)
        writer.writerow(['ИТОГО', '', '', '', '', '', hours(a), hours(b), hours(year),
                         '', hours(assigned), hours(vacant)])
        writer.writerow(['Ставки', f'{year / NORM:.2f}'.replace('.', ',')])
        writer.writerow(['Назначенные ставки', f'{assigned / NORM:.2f}'.replace('.', ',')])
