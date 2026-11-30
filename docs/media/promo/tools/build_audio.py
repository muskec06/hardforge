"""Script JSON -> per-scene Piper voice-over, timing.js, narration+music mix."""
import json, subprocess, sys, wave, os
from pathlib import Path
HERE = Path(__file__).parent
name = sys.argv[1]
voice = HERE.parent / "tts" / "en_US-ryan-high.onnx"
spec = json.loads((HERE / "src" / f"{name}.json").read_text())
od = HERE / "out" / name; od.mkdir(parents=True, exist_ok=True)
t = 0.0; scenes = []; parts = []
for i, sc in enumerate(spec["scenes"]):
    lead = sc.get("lead", 0.5); tail = sc.get("tail", 0.7)
    dur_vo = 0.0
    if sc.get("vo"):
        w = od / f"vo_{i:02d}.wav"
        if not w.exists() or sc.get("_force"):
            subprocess.run([sys.executable, "-m", "piper", "-m", str(voice), "-f", str(w),
                            "--length-scale", str(spec.get("pace", 1.0)), "--sentence-silence", "0.25"],
                           input=sc["vo"].encode(), check=True, capture_output=True)
        with wave.open(str(w)) as f: dur_vo = f.getnframes() / f.getframerate()
        parts.append((t + lead, w))
    dur = max(sc.get("min", 0), lead + dur_vo + tail)
    scenes.append({"id": sc["id"], "start": round(t, 3), "dur": round(dur, 3), "vo": sc.get("vo", ""),
                   "vo_start": round(lead, 3), "vo_dur": round(dur_vo, 3)})
    t += dur
total = round(t, 3)
(od / "timing.js").write_text("window.TIMING=" + json.dumps({"scenes": scenes, "total": total}) + ";\n")
# narration track
inputs = []; filt = []
for k, (st, w) in enumerate(parts):
    inputs += ["-i", str(w)]; filt.append(f"[{k}:a]adelay={int(st*1000)}:all=1,volume=1.0[a{k}]")
n = len(parts)
filt.append("".join(f"[a{k}]" for k in range(n)) + f"amix=inputs={n}:normalize=0,apad,atrim=0:{total}[vo]")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt), "-map", "[vo]",
                "-ar", "48000", "-ac", "1", str(od / "vo.wav")], check=True)
# ambient music bed: soft pad chord with slow swell + gentle pulse
notes = spec.get("chord", [110.0, 164.81, 220.0, 277.18, 329.63])
expr = "+".join(f"0.16*sin(2*PI*{f}*t)*(0.6+0.4*sin(2*PI*{0.05+0.013*i}*t+{i}))" for i, f in enumerate(notes))
pulse = "0.05*sin(2*PI*440*t)*exp(-6*mod(t,0.5))*(0.5+0.5*sin(2*PI*0.0625*t))"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                f"aevalsrc='{expr}+{pulse}':s=48000:d={total}",
                "-af", f"lowpass=f=1400,aecho=0.8:0.7:420|660:0.25|0.18,volume=0.22,afade=t=in:d=2,afade=t=out:st={max(0,total-3)}:d=3",
                "-ac", "1", str(od / "music.wav")], check=True)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(od / "vo.wav"), "-i", str(od / "music.wav"),
                "-filter_complex", "[1:a]volume=0.55[m];[0:a]asplit[v1][v2];[m][v1]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[md];[v2][md]amix=inputs=2:normalize=0,alimiter=limit=0.95[out]",
                "-map", "[out]", "-ar", "48000", "-ac", "2", str(od / "mix.wav")], check=True)
print(name, "total", total, "s,", len(scenes), "scenes")
