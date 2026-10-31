"""Atomic JSON evidence writes."""
from pathlib import Path
from .store import encoded

def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.tmp');temp.write_text(encoded(value),encoding='utf-8');temp.replace(path)
