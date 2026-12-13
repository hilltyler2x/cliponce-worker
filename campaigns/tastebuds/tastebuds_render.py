"""Tastebuds campaign clip renderer (tweet-reply layout). Free local tools only: Pillow + ffmpeg (libass).
Usage: python tastebuds_render.py source.mp4 transcript.json clips.json outdir
clips.json: [{"id","start","end","hook","reply"}]. No logos, hashtags or watermarks are drawn."""
import json, os, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
VID_Y, VID_H = 600, 608          # 16:9 video, full width, nothing cropped
CARD_Y = 1250
BG = (14, 14, 18)
FONTS_BOLD = ["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
FONTS_REG = ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def font(paths, size):
    for p in paths:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def wrap(draw, text, f, maxw):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=f) <= maxw:
            cur = t
        else:
            lines.append(cur); cur = w
    if cur:
        lines.append(cur)
    return lines


def overlay(hook, reply, path):
    im = Image.new("RGBA", (W, H), BG + (255,))
    d = ImageDraw.Draw(im)
    # hook: big bold, auto-size to fit 3 lines max
    for size in (84, 78, 72, 66, 60):
        fh = font(FONTS_BOLD, size)
        lines = wrap(d, hook, fh, W - 120)
        if len(lines) <= 3:
            break
    lh = int(size * 1.18)
    y = VID_Y - 40 - lh * len(lines)
    for ln in lines:
        tw = d.textlength(ln, font=fh)
        d.text(((W - tw) / 2, y), ln, font=fh, fill=(255, 255, 255))
        y += lh
    # video hole
    d.rectangle([0, VID_Y, W, VID_Y + VID_H - 1], fill=(0, 0, 0, 0))
    # tweet-style reply card
    fn, fu, ft = font(FONTS_BOLD, 38), font(FONTS_REG, 34), font(FONTS_REG, 46)
    tl = wrap(d, reply, ft, W - 2 * 60 - 60)
    ch = 150 + len(tl) * 60 + 20
    x0, x1 = 50, W - 50
    d.rounded_rectangle([x0, CARD_Y, x1, CARD_Y + ch], radius=34, fill=(255, 255, 255))
    d.ellipse([x0 + 30, CARD_Y + 30, x0 + 110, CARD_Y + 110], fill=(255, 196, 0))
    fi = font(FONTS_BOLD, 34)
    iw = d.textlength("HT", font=fi)
    d.text((x0 + 70 - iw / 2, CARD_Y + 51), "HT", font=fi, fill=(20, 20, 20))
    d.text((x0 + 130, CARD_Y + 30), "HeyTyClips", font=fn, fill=(15, 20, 25))
    d.text((x0 + 130, CARD_Y + 76), "Replying to @tastebuds", font=fu, fill=(83, 100, 113))
    ty = CARD_Y + 140
    for ln in tl:
        d.text((x0 + 30, ty), ln, font=ft, fill=(15, 20, 25)); ty += 60
    im.save(path)


def ts(t):
    t = max(0, t); h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def captions(words, start, end, path, fontname):
    ws = [w for w in words if w["start"] >= start - 0.05 and w["end"] <= end + 0.05]
    ev, i = [], 0
    while i < len(ws):
        grp = ws[i:i + 3]
        # break chunk at sentence end
        for k, w in enumerate(grp):
            if w["word"].rstrip().endswith((".", "?", "!")):
                grp = grp[:k + 1]; break
        a = grp[0]["start"] - start
        b = (ws[i + len(grp)]["start"] if i + len(grp) < len(ws) else grp[-1]["end"] + 0.3) - start
        b = min(b, grp[-1]["end"] - start + 0.6)
        txt = " ".join(w["word"].strip() for w in grp).upper()
        ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{txt}")
        i += len(grp)
    cy = VID_Y + VID_H - 30
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{fontname},62,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,60,60,{H - cy},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    Path(path).write_text(head + "\n".join(ev) + "\n", encoding="utf-8")


def main():
    src, tj, cj, out = sys.argv[1:5]
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    words = [w for s in json.load(open(tj, encoding="utf-8"))["segments"] for w in s.get("words", [])]
    fontname = "Arial" if os.name == "nt" else "Inter"
    for c in json.load(open(cj, encoding="utf-8")):
        cid, a, b = c["id"], float(c["start"]), float(c["end"])
        dur = b - a
        png, ass, mp4 = out / f"{cid}_overlay.png", out / f"{cid}.ass", out / f"{cid}.mp4"
        overlay(c["hook"], c["reply"], png)
        captions(words, a, b, ass, fontname)
        assp = str(ass).replace("\\", "/").replace(":", "\\:")
        fc = (f"[0:v]scale={W}:{VID_H}:flags=lanczos,setsar=1,fps=30[v];"
              f"color=c=black:s={W}x{H}:r=30:d={dur:.2f}[bg];[bg][v]overlay=0:{VID_Y}[b];"
              f"[b][1:v]overlay=0:0,ass='{assp}',fade=t=in:st=0:d=0.15,fade=t=out:st={dur - 0.25:.2f}:d=0.25[o];"
              f"[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:d=0.1,afade=t=out:st={dur - 0.25:.2f}:d=0.25[aa]")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a:.2f}", "-t", f"{dur:.2f}", "-i", src,
               "-loop", "1", "-t", f"{dur:.2f}", "-i", str(png), "-filter_complex", fc,
               "-map", "[o]", "-map", "[aa]", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(mp4)]
        subprocess.run(cmd, check=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(min(2.5, dur / 3)), "-i", str(mp4),
                        "-frames:v", "1", str(out / f"{cid}_cover.jpg")], check=True)
        print("made", mp4)


if __name__ == "__main__":
    main()
