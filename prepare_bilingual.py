"""Prepare the two localized Python packages for one bilingual executable."""
from pathlib import Path
import re
import make_editions

ROOT=Path(__file__).resolve().parent

def prepare():
    for lang in ("tj","ru"):
        make_editions.generate(lang)
        folder=ROOT/"editions"/lang
        (folder/"__init__.py").write_text("",encoding="utf-8")
        for name in make_editions.FILES:
            path=folder/name
            source=path.read_text(encoding="utf-8")
            source=re.sub(r"(?m)^(\s*)from (main|load_data|lyceum|unified) import ",r"\1from .\2 import ",source)
            source=re.sub(r"(?m)^(\s*)import (unified|lyceum) as (\w+)",r"\1from . import \2 as \3",source)
            if name=="lyceum_pro.py":
                source=source.replace('VERSION = "2.1"','VERSION = "2.2"').replace("PROFESSIONAL 2.1","PROFESSIONAL 2.2").replace("КАСБӢ 2.1","КАСБӢ 2.2")
            compile(source,str(path),"exec")
            path.write_text(source,encoding="utf-8")
    (ROOT/"editions"/"__init__.py").write_text("",encoding="utf-8")

if __name__=="__main__":
    prepare()
