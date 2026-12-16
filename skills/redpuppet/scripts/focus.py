"""Apply RedPuppet focus pulls at shot changes in a constant-frame-rate video."""
import argparse
import json
import math
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cuts", nargs="+", type=float, help="Cut times in seconds")
    args = parser.parse_args()
    src, dst = args.source.resolve(), args.output.resolve()
    if dst.exists():
        parser.error("Choose a new output file.")
    meta = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams",
        "-show_format", "-of", "json", str(src)]))
    video = meta["streams"][0]
    fps = float(Fraction(video["avg_frame_rate"]))
    duration = float(video.get("duration") or meta["format"]["duration"])
    if any(not (0 < t < duration) for t in args.cuts):
        parser.error("Cut times must lie within the clip.")
    pre, post = max(1, round(.47*fps)), max(1, round(.8*fps))
    peak = 3.0 * video["height"] / 1080
    values = {}
    for cut in args.cuts:
        center = round(cut*fps)
        for delta in range(-pre, post):
            frame = center + delta
            if frame < 0:
                continue
            x = 1 - abs(delta)/(pre+1 if delta < 0 else post)
            values[frame] = max(values.get(frame, 0), peak*(1-math.cos(math.pi*x))*0.5)
    commands = []
    for frame, sigma in sorted(values.items()):
        actions = [f"gblur@{name} {axis} {sigma*factor:.4f}"
                   for name, factor in (("l", 1), ("c", .5))
                   for axis in ("sigma", "sigmaV")]
        commands.append(f"{max(0,frame-.35)/fps:.8f} " + ", ".join(actions) + ";")
    enabled = "+".join(f"between(n,{c-pre},{c+post-1})"
                       for c in sorted({round(t*fps) for t in args.cuts}))
    filters = "format=yuv420p,setpts=PTS-STARTPTS,sendcmd=f=focus.txt"
    for name, planes in (("l", 1), ("c", 6)):
        filters += f",gblur@{name}=sigma=0.1:steps=3:planes={planes}:enable='{enabled}'"
    with tempfile.TemporaryDirectory() as work:
        Path(work, "focus.txt").write_text("\n".join(commands))
        subprocess.run(["ffmpeg", "-v", "error", "-n", "-i", str(src),
                        "-map", "0:v:0", "-map", "0:a?", "-vf", filters,
                        "-c:v", "libx264", "-crf", "16", "-preset", "fast",
                        "-c:a", "copy", "-movflags", "+faststart", str(dst)],
                       cwd=work, check=True)

if __name__ == "__main__":
    main()
