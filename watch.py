"""独立监听脚本：附着到已提交的 ComfyUI 任务，持续写心跳日志。

用法：
    python watch.py                 # 自动取队列里正在跑的那个任务
    python watch.py <prompt_id>     # 指定任务
    python watch.py --once          # 只查一次，打印当前状态就退出

产物：
    dlc/logs/watch-<时间戳>.log              每 30 秒一行心跳
    dlc/logs/state.json                      最新状态（对话断了也能查）
"""
from pathlib import Path
import re
import json, os, subprocess, sys, time, urllib.request

BASE = "http://127.0.0.1:8188"
OUT_DIR = "D:/Comfy-Desktop/ComfyUI-Shared/output"
SEG_EXPORT = os.path.join(OUT_DIR, "minimax_seg_export")
HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(HERE, "dlc", "logs")
STATE = os.path.join(LOG_DIR, "state.json")
# 带 av / numpy 的解释器（系统 python 里没有）
PROBE_PY = "D:/Comfy-Desktop/ComfyUI-Installs/ComfyUI/standalone-env/python.exe"
PROBE = os.path.join(HERE, "probe.py")


def probe_video(video, tag):
    """调 probe.py 体检：时长/帧数/音频能量/抽帧。返回摘要字符串。"""
    if not (os.path.exists(PROBE_PY) and os.path.exists(PROBE)):
        return "PROBE_SKIP (缺 probe.py 或解释器)"
    outdir = os.path.join(HERE, "dlc", "check", tag)
    try:
        r = subprocess.run([PROBE_PY, PROBE, video, outdir],
                           capture_output=True, text=True, timeout=300)
        body = (r.stdout or "").strip()
        if r.returncode != 0:
            body += " | stderr: " + (r.stderr or "").strip()[-300:]
        return body.replace("\n", " || ")
    except Exception as ex:
        return f"PROBE_FAIL {ex}"


def api_get(path):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def pick_prompt_id():
    q = api_get("/queue")
    for item in q.get("queue_running", []) + q.get("queue_pending", []):
        # 队列项是 [number, prompt_id, prompt, extra, outputs]
        if isinstance(item, list) and len(item) > 1:
            return item[1]
    return None


def snapshot(pid):
    """返回 (status, 详情 dict)。status: running / done / error / notfound"""
    q = api_get("/queue")
    running = [i[1] for i in q.get("queue_running", []) if isinstance(i, list) and len(i) > 1]
    pending = [i[1] for i in q.get("queue_pending", []) if isinstance(i, list) and len(i) > 1]
    hist = api_get("/history/" + pid)

    if pid in hist:
        e = hist[pid]
        st = e.get("status", {})
        if st.get("status_str") == "error":
            return "error", st
        outs = []
        segs = []
        for output in e.get("outputs", {}).values():
            for key in ("videos", "gifs", "images"):
                for media in output.get(key, []):
                    filename = media.get("filename", "")
                    if media.get("type", "output") != "output" or not filename:
                        continue
                    if key == "images" and not filename.lower().endswith((".mp4", ".webm", ".mov", ".mkv", ".gif")):
                        continue
                    path = os.path.join(OUT_DIR, media.get("subfolder", ""), filename)
                    if path not in outs:
                        outs.append(path)
            # 导演台逐段列出本任务的成片；SaveVideo 可能只登记最后一段。
            for report in output.get("text", []):
                if not isinstance(report, str):
                    continue
                for line in report.splitlines():
                    match = re.fullmatch(r"Segment \d+/\d+: mp4 saved → (.+\.mp4)", line.strip())
                    if match:
                        path = Path(match[1]).resolve()
                        if path.is_relative_to(Path(SEG_EXPORT).resolve()) and str(path) not in segs:
                            segs.append(str(path))
        return "done", {"outputs": outs, "segments": segs}

    pos = "running" if pid in running else ("pending" if pid in pending else "unknown")
    return pos, {"queue_running": len(running), "queue_pending": len(pending)}


def beat(msg, log_path, pid):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    try:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump({"prompt_id": pid, "status": msg, "log": log_path,
                       "updated": time.time()}, f, ensure_ascii=False)
    except Exception:
        pass


def main():
    argv = [a for a in sys.argv[1:] if a != "--once"]
    once = "--once" in sys.argv

    os.makedirs(LOG_DIR, exist_ok=True)
    pid = (argv[0] if argv else None) or pick_prompt_id()
    if not pid:
        print("队列空闲，没有可监听的任务")
        return
    log_path = os.path.join(LOG_DIR, f"watch-{time.strftime('%Y%m%d_%H%M%S')}.log")
    t0 = time.time()
    beat(f"START pid={pid}", log_path, pid)

    while True:
        try:
            st, info = snapshot(pid)
        except Exception as ex:
            beat(f"POLL_FAIL {ex}", log_path, pid)
            if once:
                return
            time.sleep(20)
            continue

        if st == "done":
            beat("DONE " + json.dumps(info, ensure_ascii=False), log_path, pid)
            # 退出前先把证据备好：每段单独体检，唤醒后可直接看图
            tag = time.strftime("%H%M%S")
            for i, v in enumerate(info.get("segments") or info.get("outputs") or [], 1):
                if not os.path.exists(v):
                    continue
                beat(f"PROBE seg{i} {os.path.basename(v)} " + probe_video(v, f"{tag}_seg{i}"), log_path, pid)
            beat(f"FRAMES_DIR {os.path.join(HERE, 'dlc', 'check', tag + '_seg1')}", log_path, pid)
            print("总耗时", int(time.time() - t0), "秒")
            return
        if st == "error":
            beat("ERROR " + json.dumps(info, ensure_ascii=False)[:800], log_path, pid)
            return

        beat(f"{st.upper()} elapsed={int(time.time()-t0)}s running={info.get('queue_running')} "
             f"pending={info.get('queue_pending')}", log_path, pid)
        if once:
            return
        time.sleep(30)


if __name__ == "__main__":
    main()
