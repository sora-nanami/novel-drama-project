"""Build one TPS/H3 segment. The CLI delegates to the monitored runner."""
from tps_project import PROJECT, INPUT, OUTPUT, BASE, CONFIG, read, load, digest
from pathlib import Path
import base64
import json, os, re, sys, time, urllib.request, uuid

OUT_DIR = str(OUTPUT)
CLIENT_ID = str(uuid.uuid4())
MD = str(PROJECT/'step4-分镜10s-EP001千字重编.md')
WF = os.getenv('TPS_WORKFLOW', "D:/Comfy-Desktop/ComfyUI-Installs/ComfyUI/ComfyUI/user/default/workflows/MiniMax_H3_Director_5070.json")
# 参考图名称 -> ComfyUI input 相对路径（按分镜每段标题里的 <Picture N> 名称自动挂图）
NAME2FILE = {
    "苏影图鉴": "noveldrama/tps_suying.png",
    "伊织图鉴": "noveldrama/tps_uniformgirl.png",
    "世田谷站台候车区": "noveldrama/tps_scene01.png",
    "世田谷站台左轨隧道": "noveldrama/tps_scene02.png",
    "车站自动贩卖机角落": "noveldrama/tps_scene06.png",
    "站台隧道车头灯进站": "noveldrama/tps_scene_trainheadlight.png",
    "第 5 段末帧": "noveldrama/tps_scene_seg5end.png",
    "手机锁屏17:17": "noveldrama/tps_lock_1717.png",
    "手机锁屏17:25": "noveldrama/tps_lock_1725.png",
    "手机锁屏17:17整幅": "noveldrama/tps_lock_1717_frame.png",
    "手机锁屏17:25整幅": "noveldrama/tps_lock_1725_frame.png",
    "手机样式17:17": "noveldrama/tps_phone_1717.png",
    "手机样式17:25": "noveldrama/tps_phone_1725.png",
    "黑伞": "noveldrama/tps_prop_umbrella.png",
    "伊织书包": "noveldrama/tps_prop_satchel.png",
    "影骑士摩托": "noveldrama/tps_prop_motorcycle.png",
    "aoi桃子果汁": "noveldrama/tps_prop_juice.png",
    "智能手机": "noveldrama/tps_prop_smartphone.png",
    "车站售货机": "noveldrama/tps_prop_vending.png",
    "泷村祈的照片": "noveldrama/tps_prop_photo.png",
    "线路图": "noveldrama/tps_prop_linemap.png",
    "创可贴": "noveldrama/tps_prop_bandage.png",
    "垫布纸箱": "noveldrama/tps_prop_box.png",
    "TPS论文": "noveldrama/tps_prop_paper.png",
    "透明伞": "noveldrama/tps_prop_transumbrella.png",
    "罐装热咖啡": "noveldrama/tps_prop_coffee.png",
    "工钱信封": "noveldrama/tps_prop_envelope.png",
    "遥控车小响": "noveldrama/tps_prop_rccar.png",
    "二手电吉他": "noveldrama/tps_prop_guitar.png",
    "蓝色笔记本": "noveldrama/tps_prop_notebook.png",
    "玄关碎玻璃": "noveldrama/tps_prop_glass.png",
    "单只耳机": "noveldrama/tps_prop_earphone.png",
    "学生手册": "noveldrama/tps_prop_handbook.png",
    "苹果牛奶": "noveldrama/tps_prop_applemilk.png",
    "金属垃圾桶": "noveldrama/tps_prop_trashbin.png",
    "能量饮料": "noveldrama/tps_prop_energydrink.png",
    "台灯": "noveldrama/tps_prop_desklamp.png",
}
REFS = {}    # 由 parse_prompts 按分镜标题填充（已解析成文件路径）
NAMES = {}   # 段号 -> 参考图名称列表（懒解析，只有用到的段才要求素材齐全）
FRAMES = {}  # 由 parse_prompts 按分镜标注的帧数填充

CONTINUITY = set()
EXTRA_REFS = {}
VOICES = {'S1':'noveldrama/tps_suying_voice.wav',
          'S2':'noveldrama/tps_iori_v16.wav',
          'S3':'noveldrama/tps_attendant_v1.wav'}
SUYING_VOICE = [VOICES['S1']]
CUT_FRAMES = {}
SEED = 100000
FPS = 24
SEG_FRAMES = 240          # 10s @24fps（网格吸附后 243）
W, H = 832, 480           # 0.4MP（32 的倍数吸附，832×480=0.399MP）
REF_MAX = max(W, H)       # 参考图长边上限 = 画布最长边 = 832
OVERLAP = 22              # 引用上段重叠帧
PREFIX = "tps_ep001_04mp_norefine"
USE_REFINE = False        # 用户 2026-12-11 18:41 修订：关闭二采（210/211 跳过，单遍生成提速）


def api_get(path):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def api_post(path, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_prompts():
    for d in (NAMES,REFS,FRAMES,CUT_FRAMES):
        d.clear()
    parts=re.split(r'(?m)^### 【视频 (\d+)】',load(MD))
    out={}
    for key,body in zip(parts[1::2],parts[2::2]):
        n=int(key)
        if n in out: raise ValueError(f'duplicate segment {n}')
        header=body.splitlines()[0]
        names=re.findall(r'<Picture (\d+)>`\s*([^｜`\n]+)',header)
        if [int(i) for i,_ in names]!=list(range(1,len(names)+1)):
            raise ValueError(f'V{n} non-sequential picture slots')
        NAMES[n]=[name.strip() for _,name in names]
        REFS[n]=[NAME2FILE[name] for name in NAMES[n] if name in NAME2FILE]
        cut=re.search(r'(?m)^成片 [^\n]*?·\s*(\d+)\s*帧\s*/\s*24\s*fps',body)
        if not cut: raise ValueError(f'V{n} missing edit duration')
        part=re.search(r'(?m)^进站与反应镜头 · (\d+) 帧',body)
        CUT_FRAMES[n]=int(cut[1])
        FRAMES[n]=int((part or cut)[1])
        blocks=re.findall(r'(?ms)^```text\s*\n(subject_definitions:.*?)(?=^```)',body)
        if len(blocks)!=1: raise ValueError(f'V{n} expected one prompt')
        out[n]=blocks[0].strip()
    if not out: raise ValueError('no storyboard')
    return out

def plan(prompts,n):
    p=prompts[n]
    names=NAMES[n]+EXTRA_REFS.get(n,[])
    files=[NAME2FILE.get(k,k) for k in names]
    for idx,name in enumerate(names):
        m=re.fullmatch(r'第(\d+)段末帧',name)
        if m:
            hits=list((PROJECT/'check').glob('EP001-V%02d-*/%s-末帧.png'%(int(m[1]),name[:-2])))
            if len(hits)!=1:raise ValueError(f'V{n} ambiguous tail {name}')
            files[idx]='@'+hits[0].relative_to(PROJECT).as_posix()
    for f in files:
        if not f.startswith(('@','noveldrama/')): raise ValueError(f'V{n} unknown reference {f}')
    roles=list(dict.fromkeys(re.findall(r'\((S\d+)\)[^\n]*<d>',p)))
    for slot,role in enumerate(roles,1):
        p=re.sub(r'\('+role+r'\)(?! using <Audio )',f'({role}) using <Audio {slot}> as voice reference',p)
    return dict(segment=n,prompt=p,references=files,voice_references=[VOICES[r] for r in roles],
                speakers=roles,frames=FRAMES[n],edit_frames=CUT_FRAMES[n],fps=FPS,
                canvas=[W,H],seed=SEED,refine=USE_REFINE,workflow_sha256=digest(WF))

def resolve(name):
    base=PROJECT if name.startswith('@') else INPUT
    path=(base/name.removeprefix('@')).resolve()
    if not path.is_relative_to(base.resolve()) or not path.is_file():
        raise FileNotFoundError(path)
    return path

def validate(cfg):
    n=cfg['segment']
    p=cfg['prompt']
    f=cfg['frames']
    if f<5 or (f-5)%17 or f>512:raise ValueError(f'V{n} frame grid')
    if cfg['canvas']!=[W,H] or cfg['fps']!=FPS or cfg['refine']!=USE_REFINE:
        raise ValueError('runtime settings differ from saved configuration')
    if cfg.get('workflow_sha256')!=digest(WF):raise ValueError('workflow has changed')
    if re.findall(r'(?m)^([a-z_]+):$',p)!=['subject_definitions','summary','retention_analysis','detailed_description','overall_soundscape','non_diegetic_music']:
        raise ValueError(f'V{n} bad sections')
    for label,field,limit in [('Picture','references',9),('Audio','voice_references',3)]:
        if label=='Audio' and cfg.get('historical'): continue
        indices={int(x) for x in re.findall('<'+label+r' (\d+)>',p)}
        if len(cfg[field])>limit or indices!=set(range(1,len(cfg[field])+1)):
            raise ValueError(f'V{n} {label} mismatch {indices} vs {cfg[field]}')
    clock=lambda s:int(s[:2])*60+float(s[3:])
    cuts=[(int(i),clock(at)) for i,at in re.findall(r'(?m)^\[Shot (\d+)\] At (\d\d:\d\d\.\d+)',p)]
    if not cuts or cuts[0]!=(1,0) or any(i!=pos+1 or sec>=f/FPS or (pos and sec<=cuts[pos-1][1]) for pos,(i,sec) in enumerate(cuts)):
        raise ValueError(f'V{n} invalid cuts')
    end=0
    for line in p.splitlines():
        if '<d>' not in line:continue
        win=re.search(r'from (\d\d:\d\d\.\d+) to (\d\d:\d\d\.\d+)',line)
        if not win or (not cfg.get('historical') and '<Audio ' not in line) or not re.search(r'<d>\[Chinese\] .+?</d>',line):
            raise ValueError(f'V{n} invalid dialogue {line[:110]}')
        if not cfg.get('historical'):
            binding=re.search(r'\((S\d+)\) using <Audio (\d+)>',line)
            if not binding or int(binding[2])<1 or VOICES[binding[1]]!=cfg['voice_references'][int(binding[2])-1]:
                raise ValueError(f'V{n} wrong voice slot')
        a,b=map(clock,win.groups())
        if not end<=a<b<=f/FPS+.0005:raise ValueError(f'V{n} invalid speech time')
        end=b
    hashes={name:digest(resolve(name)) for name in cfg['references']+cfg['voice_references']}
    if cfg.get('hashes',hashes)!=hashes:raise ValueError(f'V{n} asset changed')
    cfg['hashes']=hashes
    return cfg

def build_timeline(prompts,nums,config=None):
    if len(nums)!=1:raise ValueError('one segment per submission')
    segs=[]
    total=0
    for num in nums:
        cfg=validate(config or plan(prompts,num))
        if cfg['segment']!=num:raise ValueError('segment mismatch')
        frames=cfg['frames']
        ref_files=cfg['references']
        refs = [{"index": i, "imageFile": p, "fileName": "",
                 "type": "input", "subfolder": os.path.dirname(p).split("/")[-1]}
                for i, p in enumerate(ref_files)]
        for r in refs:
            if r['imageFile'].startswith('@'):
                r.update(imageB64=base64.b64encode(resolve(r['imageFile']).read_bytes()).decode(),imageFile='',subfolder='')
        auds = [{"index": i, "audioFile": p, "fileName": "",
                 "type": "input", "subfolder": os.path.dirname(p).split("/")[-1]}
                for i, p in enumerate(cfg["voice_references"])]
        segs.append({
            "id": f"seg_{num}", "start": total, "length": frames, "frameCount": frames,
            "durationSec": frames / FPS, "prompt": cfg["prompt"], "negativePrompt": "",
            "taskType": "r2v — 参考主体生视频(Reference to Video)", "refs": refs, "refAudios": auds, "refVideos": [],
            "genImage": {"imageFile": "", "fileName": ""},
            "startImage": None, "endImage": None,
            "continuityFromPrev": num in CONTINUITY,   # 默认关，只在显式列出的段承接上段末帧
            "refImageSize": "match", "loras": [],
        })
        total += frames
    return {
        "version": 5, "editMode": "segment", "timelineMode": "prompt_batch",
        "totalFrames": total, "frameRate": FPS, "width": W, "height": H,
        "refMaxSize": REF_MAX,   # 跟画布最长边走
        "liveTaePreview": False,   # 按仓库新规：生成视频关闭实时预览
        "output": {"mode": "fixed", "aspectRatio": "16:9 (宽屏)", "megapixels": 0.4,
                   "multiple": 32, "longEdge": REF_MAX, "width": W, "height": H,
                   "maxExportFrames": 0, "exportMode": "segments", "audioMode": "generate",
                   "exportSourceImages": False, "exportPreFaceRefine": False,
                   "refImageSize": "match",
                   "continuityEnabled": bool(CONTINUITY), "continuityOverlapFrames": OVERLAP},
        "videoClips": [],
        "video": {"fileName": "", "videoFile": "", "subfolder": "", "type": "input",
                  "frames": [], "frameMap": [], "deletedSourceRanges": [],
                  "sourceFrameCount": 0, "width": 0, "height": 0},
        "global": {"taskType": "r2v — 参考主体生视频(Reference to Video)",
                   "commonEnabled": False, "prompt": "", "refs": [],
                   "referenceVideo": {"videoFile": "", "fileName": "", "type": "input", "subfolder": ""},
                   "refVideos": [], "refAudios": [], "continuousReference": False,
                   "genImage": {"imageFile": ""}, "commonCollapsed": True,
                   "sourceWidth": 1920, "sourceHeight": 1080},
        "segments": segs,
    }


def build_workflow(timeline_json, prefix, total_frames, seed=SEED):
    wf = read(WF)
    api = {}
    skipped = set()
    for n in wf["nodes"]:
        if n.get("mode") == 4 or n["type"] == "Note":
            skipped.add(str(n["id"]))
        # 二采开关：关时跳过 Refine(210)+Scheduler(211)；开时两者都参与，
        # Refine 输出经连线回灌 Director 的 MMX_DIR_REFINE 输入(槽8)。
        if not USE_REFINE and n["id"] in (210, 211):
            skipped.add(str(n["id"]))
    for n in wf["nodes"]:
        nid = str(n["id"]); typ = n["type"]
        if nid in skipped:
            continue
        inputs = {}
        for inp in n.get("inputs", []):
            name = inp["name"]; link = inp.get("link")
            if link is None:
                continue
            lk = next((l for l in wf["links"] if l[0] == link), None)
            if lk and str(lk[1]) not in skipped:
                inputs[name] = [str(lk[1]), lk[2]]
        wv = n.get("widgets_values", [])
        if typ == "MiniMaxH3Director":
            inputs["task_type"] = "r2v — 参考主体生视频(Reference to Video)"
            inputs["global_prompt"] = ""
            inputs["seed"] = seed
            inputs["frame_rate"] = float(FPS)
            inputs["width"] = W
            inputs["height"] = H
            inputs["ref_max_size"] = REF_MAX
            inputs["total_frames"] = total_frames
            inputs["cfg"] = 1.0
            inputs["timeline_data"] = timeline_json
            inputs["bd_grp_sample"] = {}
        elif typ == "MiniMaxH3DirectorRefine":
            # 二采：沿用工作流已调好的 latent_upscale 参数（2026-12-10 用户要求开启）
            inputs["mode"] = "upscale"
            inputs["upscale_method"] = "h3_latent"
            inputs["latent_upscale_model"] = "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors"
            inputs["sampler"] = "euler"
            inputs["passes"] = 1
            inputs["seed_mode"] = "inherit"
            inputs["seed"] = 670968725412544
            inputs["aspect_ratio"] = "跟随导演台"
            inputs["megapixels"] = 0.8
            inputs["width"] = 1280
            inputs["height"] = 720
            inputs["skip_fl2v"] = True
            inputs["confirm_first_pass"] = False
            inputs["enable_latent_chunking"] = True
            inputs["enable_tiling"] = False
            inputs["tile_count"] = 2
            inputs["tile_overlap"] = 128
        elif typ == "SaveVideo":
            inputs["filename_prefix"] = prefix
            inputs["format"] = "auto"
        elif typ == "CreateVideo":
            inputs["fps"] = FPS
        elif typ == "UNETLoader":
            inputs["unet_name"] = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
            inputs["weight_dtype"] = "default"
        elif typ == "CLIPLoader":
            inputs["clip_name"] = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
            inputs["type"] = "minimax"
            inputs["device"] = "default"
        elif typ == "VAELoader":
            if wv and wv[0].startswith("minimax_h3_video"):
                inputs["vae_name"] = "minimax_h3_video_vae_int8_convrot.safetensors"
            elif wv and wv[0].startswith("minimax_h3_audio"):
                inputs["vae_name"] = "minimax_h3_audio_vae_fp32.safetensors"
        elif typ == "LoraLoaderModelOnly":
            inputs["lora_name"] = "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors"
            inputs["strength_model"] = 1.0
        elif typ == "MiniMaxH3LowVRAM":
            inputs["enabled"] = True
            inputs["memory_profile"] = "balanced"
            inputs["custom_chunk_tokens"] = 8192
            inputs["block_prefetch"] = "keep"
            inputs["verbose"] = True
        elif typ == "BasicScheduler":
            inputs["scheduler"] = wv[0] if wv else "simple"
            inputs["steps"] = wv[1] if len(wv) > 1 else 3
            inputs["denoise"] = wv[2] if len(wv) > 2 else 0.2
        elif typ == "SaveImageAdvanced":
            inputs["filename_prefix"] = wv[0] if wv else "视频尾帧"
            inputs["format"] = wv[1] if len(wv) > 1 else "png"
            inputs["format.bit_depth"] = wv[2] if len(wv) > 2 else "8-bit"
            inputs["format.color_space"] = wv[3] if len(wv) > 3 else "sRGB"
            ics = wv[4] if len(wv) > 4 else "sRGB"
            inputs["format.input_color_space"] = ics if ics in ("sRGB",) else "sRGB"
        api[nid] = {"class_type": typ, "inputs": inputs}
    return api


if __name__ == "__main__":
    from run_seg import main
    sys.exit(main())
