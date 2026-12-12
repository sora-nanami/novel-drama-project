"""单段视频体检器：被 watch.py 在任务完成后自动调用。

用法：<ComfyUI python> probe.py <video.mp4> <输出目录>

输出（stdout，同时由 watch.py 写进日志）：
    时长 / 帧数 / fps / 音轨是否存在
    每 0.5 秒的音频 RMS（dBFS），用来判断台词有没有进音轨、哪一段是静默
    按相对位置抽 5 帧（2% / 32% / 52% / 77% / 98%）
"""
import os, sys

try:
    import av
    import numpy as np
except Exception as e:
    print("PROBE_UNAVAILABLE", e)
    sys.exit(2)


def probe(src, outdir):
    os.makedirs(outdir, exist_ok=True)
    c = av.open(src)
    vs = c.streams.video[0]
    fps = float(vs.average_rate)
    n = sum(1 for _ in c.decode(video=0))
    print(f"时长 {round(n / fps, 2)}s | 帧数 {n} | fps {fps} | 大小 {round(os.path.getsize(src) / 1048576, 2)}MB")

    if n == 0: raise ValueError("empty video")
    c.close()
    # 音频能量
    c2 = av.open(src)
    auds = [s for s in c2.streams if s.type == "audio"]
    if auds:
        a = auds[0]
        sr = a.rate
        converter = av.AudioResampler(format="fltp", layout=a.layout.name, rate=sr)
        buf = []
        for frame in c2.decode(audio=0):
            buf.extend(part.to_ndarray() for part in converter.resample(frame))
        buf.extend(part.to_ndarray() for part in converter.resample(None))
        if not buf: raise ValueError("empty audio")
        if buf:
            # 平面浮点音频形状为 (声道, 采样点)，在同一时间窗内合算各声道能量。
            arr = np.concatenate(buf, axis=1)
            sample_count = arr.shape[1]
            if a.duration is not None and a.time_base is not None:
                sample_count = min(sample_count, round(a.duration * a.time_base * sr))
            win = max(1, round(sr * 0.5))
            cells = []
            for i in range(0, sample_count, win):
                seg = arr[:, i:min(i + win, sample_count)].astype(np.float64)
                db = 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-9)
                cells.append(f"{i / sr:.1f}:{db:.0f}")
            print("音频", a.codec_context.name, f"{sr}Hz/{a.channels}ch", "| RMS", " ".join(cells))
    else:
        raise ValueError("没有音轨")

    c2.close()
    # 抽帧
    fracs = [0.02, 0.32, 0.52, 0.77, 0.98]
    want = {round(f * n / fps, 2) for f in fracs}
    c3 = av.open(src)
    idx = 0
    saved = []
    for fr in c3.decode(video=0):
        if idx<6 or idx>=n-6:
            fr.to_image().save(os.path.join(outdir, f"edge_{idx:04d}.png"))
        t = idx / fps
        for w in list(want):
            if abs(t - w) < 0.03:
                p = os.path.join(outdir, f"f_{t:05.2f}s.png")
                fr.to_image().save(p)
                saved.append(p)
                want.discard(w)
        idx += 1
    c3.close()
    if not saved: raise ValueError("no frames")
    fr.to_image().save(os.path.join(outdir, "tail.png"))
    print("抽帧", " ".join(os.path.basename(p) for p in saved))


if __name__ == "__main__":
    probe(src=sys.argv[1], outdir=sys.argv[2]) if len(sys.argv) >= 3 else print("用法: probe.py <video> <outdir>")
