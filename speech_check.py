"""Optional offline transcript evidence. A mismatch is flagged for human review."""
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

def evidence(video,cfg):
    lines=[(float(a[3:]),float(b[3:]),text) for a,b,text in re.findall(
        r'from (\d\d:\d\d\.\d+) to (\d\d:\d\d\.\d+).*?<d>\[Chinese\] (.+?)</d>',cfg['prompt'])]
    if not lines:return {'status':'no_dialogue'}
    interpreter=Path(os.getenv('TPS_ASR_PYTHON','D:/VoiceStudio/runtime/project/.venv/Scripts/python.exe'))
    base=Path('D:/VoiceStudio/runtime/models/models--Systran--faster-whisper-large-v3/snapshots')
    model=Path(os.getenv('TPS_ASR_MODEL',str(next(base.glob('*/model.bin'),base/'missing').parent)))
    if not interpreter.exists() or not (model/'model.bin').exists():
        return {'status':'unavailable','expected':lines}
    try:
        proc=subprocess.run([str(interpreter),'-X','utf8','-B',__file__,str(video),str(model)],
                            capture_output=True,encoding='utf-8',timeout=240,check=True)
        words=json.loads(proc.stdout)
        norm=lambda s:re.sub(r'[^\w]','',s.lower())
        target=norm(''.join(t for _,_,t in lines))
        actual=norm(''.join(w['text'] for w in words))
        return dict(status='matched_text' if actual==target else 'check_text',expected=lines,words=words,
                    similarity=round(difflib.SequenceMatcher(None,target,actual).ratio(),3))
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        return dict(status='check_failed',reason=str(e)[:180],expected=lines)

if __name__=='__main__':
    from faster_whisper import WhisperModel
    model=WhisperModel(sys.argv[2],device='cpu',compute_type='int8',cpu_threads=6,local_files_only=True)
    segments,_=model.transcribe(sys.argv[1],language='zh',beam_size=3,word_timestamps=True,condition_on_previous_text=False)
    print(json.dumps([dict(text=w.word,start=round(float(w.start),3),end=round(float(w.end),3))
                      for s in segments for w in s.words]))
