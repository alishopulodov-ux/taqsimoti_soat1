"""Generate two independent source editions from the same reviewed application.
Run: python make_editions.py. No database or personal information is copied.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = ("lyceum_pro.py", "lyceum.py", "unified.py", "load_data.py", "main.py")
MAPS = json.loads((ROOT / "localization.json").read_text(encoding="utf-8"))
PATTERN = re.compile(r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""")
# Remaining Cyrillic in Tajik sources is either already Tajik or test fixtures.
TJ_ALLOWED = {
    r"ТАҚСИМОТИ\nСОАТҲО", "Ихтисос", "Тақсимоти соатҳо • Ҷадвали дарсӣ | ",
    "Нақшаи таълимӣ", "Ҳисоботҳо", "Танзимот", "Ҷадвали дарсӣ", "Теория", "Тест",
    "Учитель", "Тақсимоти соатҳо + Ҷадвали дарсӣ | Unified 0.1", "Учитель A",
    "Практика", "Учитель B", "Лаборатория", "Учитель C", "Дробные часы",
    "мастерская", "Тақсимоти соатҳо | 0.3", "ТАҚСИМОТИ СОАТҲО  /  0.3",
    "Алиев", "Математика", "  алиев  ", "Физика", "Саидов", "Преподаватели точных наук",
}
RU_HEADERS = ("Преподаватель", "Предмет", "Группа", "I ч/нед", "II ч/нед")
TJ_HEADERS = ("Омӯзгор", "Фан", "Гурӯҳ", "I соат/ҳафта", "II соат/ҳафта")

def localized_dialog(lang):
    ok, cancel = ("Тасдиқ", "Бекор кардан") if lang == "tj" else ("ОК", "Отмена")
    return """
def localize_dialog_buttons():
    def buttonbox(self):
        box = tk.Frame(self)
        tk.Button(box, text=%r, width=15, command=self.ok, default=tk.ACTIVE).pack(side="left", padx=5, pady=5)
        tk.Button(box, text=%r, width=15, command=self.cancel).pack(side="left", padx=5, pady=5)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()
    simpledialog.Dialog.buttonbox = buttonbox
""" % (ok, cancel)

def generate(lang):
    destination = ROOT / "editions" / lang
    destination.mkdir(parents=True, exist_ok=True)
    mapping = dict(MAPS[lang])
    if lang == "tj":
        mapping["Дней в неделе"] = "Рӯзҳо дар ҳафта"
        mapping["PROFESSIONAL 2.0"] = "КАСБӢ 2.1"
    else:
        mapping["PROFESSIONAL 2.0"] = "PROFESSIONAL 2.1"
    seen = set()
    for name in FILES:
        source = (ROOT / name).read_text(encoding="utf-8")
        def translate(match):
            raw = match.group(0)
            key = raw[1:-1]
            seen.add(key)
            return raw[0] + mapping.get(key, key) + raw[-1]
        out = PATTERN.sub(translate, source)
        if name == "unified.py":
            # Language-independent signature: switching language must not invalidate a schedule.
            old = "data = (values, sorted(self.settings().items()), DAYS, PERIODS)"
            assert old in out
            out = out.replace(old, "data = (values, sorted(self.settings().items()), len(DAYS), PERIODS)")
        if name == "lyceum_pro.py":
            out = out.replace('VERSION = "2.0"', 'VERSION = "2.1"')
            old = 'tuple(str(c.value or "").strip() for c in header[:5])!=HEADERS'
            assert old in out
            out = out.replace(old, 'tuple(str(c.value or "").strip() for c in header[:5]) not in ' + repr((RU_HEADERS,TJ_HEADERS)))
            out = out.replace("def run():\n", localized_dialog(lang) + "\ndef run():\n    localize_dialog_buttons()\n")
        compile(out, str(destination / name), "exec")
        (destination / name).write_text(out, encoding="utf-8")
    if lang == "tj":
        remaining = sorted(k for k in seen if re.search("[А-Яа-яЁё]", k)
                           and k not in mapping and k not in TJ_ALLOWED)
    else:
        remaining = sorted(k for k in seen if re.search("[ҚқҶҷҲҳӮӯҒғӢӣ]", k)
                           and k not in mapping)
    if remaining:
        raise ValueError("Missing localization: " + repr(remaining))
    (destination / "README.md").write_text(
        (ROOT / ("README_TJ.md" if lang == "tj" else "README_RU.md")).read_text(encoding="utf-8"),
        encoding="utf-8")
    (destination / "requirements.txt").write_text("openpyxl==3.1.5\n", encoding="utf-8")
    print("Generated", lang, "edition")

if __name__ == "__main__":
    for language in ("tj", "ru"):
        generate(language)
