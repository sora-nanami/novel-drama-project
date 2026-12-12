"""Shared workspace, publishable progress, private production data."""
import hashlib
import json
import os
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT = HERE if (HERE/'tps/videos').is_dir() else HERE.parent/'.tmp-novel-drama'
ROOT = Path(os.getenv('TPS_HOME', DEFAULT if DEFAULT.is_dir() else HERE)).resolve()
PROJECT = ROOT/'tps'
LOGS = PROJECT/'logs'
INDEX = LOGS/'EP001/EP001.json'
CONFIG = PROJECT/'config/EP001'
BASE = os.getenv('COMFY_URL', 'http://127.0.0.1:8188').rstrip('/')
SHARED = Path(os.getenv('COMFY_SHARED', 'D:/Comfy-Desktop/ComfyUI-Shared'))
INPUT = SHARED/'input'
OUTPUT = SHARED/'output'
CHECK = PROJECT/'check'
PYTHON = os.getenv('TPS_PYTHON', 'D:/Comfy-Desktop/ComfyUI-Installs/ComfyUI/standalone-env/python.exe')

def load(path):
    return Path(path).read_text(encoding='utf-8-sig')

def read(path):
    return json.loads(load(path))

def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    os.replace(tmp, path)

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def current():
    if INDEX.exists():
        return read(INDEX)
    return dict(project='TPS', episode='EP001', timezone='Asia/Hong_Kong', segments=[])

def progress(row):
    data = current()
    rows = {s['segment']: s for s in data['segments']}
    rows[row['segment']] = row
    data['segments'] = [rows[n] for n in sorted(rows)]
    data['generated'] = len(rows)
    data['total'] = 25
    data['next_segment'] = next((i for i in range(1,26) if i not in rows), None)
    data['video_frames'] = sum(r['actual_frames'] for r in rows.values())
    data['as_of'] = row['date']
    save(INDEX, data)
