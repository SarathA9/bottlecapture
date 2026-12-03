"""Turn fill videos from the BottleCapture app into training photos.

The app uploads each video untouched to Drive under
    Videos/<bottle>/<instance>/<session>/<F##>/<name>.mov|mp4
with a label file next to it (<name>.json, same water mass for the whole video).

This script picks the best frames of every video and writes them as normal
dataset photos: <name>_P01.jpg + <name>_P01.json, in the same JSON format as the
app's photos. train.py then reads them like any other photo. All frames of one
video share the video's fill_id, so grouped CV keeps them together.

How frames are picked:
  1. Skip the first and last 0.7 s (hand shake when tapping record/stop).
  2. Cut the rest of the video into --frames equal time slots.
  3. In each slot, keep the sharpest frame (variance of the Laplacian).
  4. Drop slot winners that are much blurrier than the video's typical winner.
  5. Drop frames that look almost the same as one already kept (camera paused).

Usage:
    python video_frames.py --videos "Videos" --out "VideoFrames" --frames 12
    python video_frames.py --videos Videos --out VideoFrames --sheet   # + contact sheets to check by eye

Needs: opencv-python-headless (pip). If OpenCV cannot read a video (some iPhone
HEVC files), the script converts it with ffmpeg first, when ffmpeg is installed.
"""

import argparse, csv, glob, json, os, shutil, subprocess, sys, tempfile

import cv2
import numpy as np

VIDEO_EXT = (".mov", ".mp4", ".m4v", ".webm", ".3gp")
EDGE_S = 0.7  # seconds skipped at the start and the end
SAMPLE_HZ = 6  # frames looked at per second
BLUR_RATIO = 0.35  # a winner below this share of the median sharpness is dropped
SAME_DIFF = 4.0  # mean grey difference (0-255) below which two frames count as the same


def thumb(frame, width=320):
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def sharpness(gray):
    # Centre 60 % of the picture, where the bottle usually is.
    h, w = gray.shape
    c = gray[int(h * 0.2) : int(h * 0.8), int(w * 0.2) : int(w * 0.8)]
    return float(cv2.Laplacian(c, cv2.CV_64F).var())


def open_video(path):
    cap = cv2.VideoCapture(path)
    if hasattr(cv2, "CAP_PROP_ORIENTATION_AUTO"):
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)  # portrait videos come out upright
    ok = cap.isOpened() and cap.read()[0]
    if ok:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        return cap, None
    cap.release()
    if not shutil.which("ffmpeg"):
        return None, None
    tmp = tempfile.mkdtemp(prefix="vf_")
    out = os.path.join(tmp, "converted.mp4")
    # High quality H.264, same resolution, rotation applied.
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", path, "-an", "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", out],
        capture_output=True,
    )
    if r.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        return None, None
    cap = cv2.VideoCapture(out)
    return (cap, tmp) if cap.isOpened() else (None, tmp)


def pick_frames(path, n_frames):
    cap, tmp = open_video(path)
    if cap is None:
        return None, "OpenCV could not read this video (install ffmpeg, then run again)"
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total <= 0:  # some files do not say; count once
        while cap.grab():
            total += 1
        cap.release()
        cap, _ = open_video(path) if tmp is None else (cv2.VideoCapture(os.path.join(tmp, "converted.mp4")), tmp)
    start, end = int(EDGE_S * fps), total - int(EDGE_S * fps)
    if end - start < n_frames:
        start, end = 0, total
    step = max(1, round(fps / SAMPLE_HZ))
    slot_len = max(1, (end - start) / n_frames)
    best = {}  # slot -> (sharpness, index, frame, thumb)
    i = 0
    while True:
        if not cap.grab():
            break
        if start <= i < end and (i - start) % step == 0:
            ok, frame = cap.retrieve()
            if ok:
                g = thumb(frame)
                s = sharpness(g)
                slot = min(n_frames - 1, int((i - start) / slot_len))
                if slot not in best or s > best[slot][0]:
                    best[slot] = (s, i, frame, g)
        i += 1
    cap.release()
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    if not best:
        return None, "no readable frames"
    winners = [best[k] for k in sorted(best)]
    med = float(np.median([w[0] for w in winners]))
    winners = [w for w in winners if w[0] >= BLUR_RATIO * med]
    kept = []
    for w in winners:
        if all(np.mean(cv2.absdiff(w[3], k[3])) >= SAME_DIFF for k in kept if k[3].shape == w[3].shape):
            kept.append(w)
    return [(s, idx, idx / fps, frame) for s, idx, frame, _ in kept], None


def contact_sheet(frames, path, cols=4, width=300):
    tiles = []
    for _, _, t, f in frames:
        h, w = f.shape[:2]
        tile = cv2.resize(f, (width, round(h * width / w)), interpolation=cv2.INTER_AREA)
        cv2.putText(tile, f"{t:.1f}s", (8, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
        tiles.append(tile)
    th = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, th - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[r : r + cols]) for r in range(0, len(tiles), cols)]
    cv2.imwrite(path, np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--videos", required=True, help="the Videos folder downloaded from Drive")
    ap.add_argument("--out", required=True, help="where the photos + JSON go (keep it outside the Videos folder)")
    ap.add_argument("--frames", type=int, default=12, help="photos per video at most (default 12)")
    ap.add_argument("--sheet", action="store_true", help="also save one contact sheet per video for checking")
    ap.add_argument("--overwrite", action="store_true", help="redo videos that already have photos")
    a = ap.parse_args()

    videos = sorted(
        p for p in glob.glob(os.path.join(a.videos, "**", "*"), recursive=True) if p.lower().endswith(VIDEO_EXT)
    )
    print(f"{len(videos)} videos found in {a.videos}", flush=True)
    rows, problems = [], []
    for n, vid in enumerate(videos, 1):
        stem, _ = os.path.splitext(vid)
        rel = os.path.relpath(os.path.dirname(vid), a.videos)
        name = os.path.basename(stem)
        out_dir = os.path.join(a.out, rel)
        if not os.path.exists(stem + ".json"):
            problems.append((vid, "no label file next to it, skipped"))
            continue
        label = json.load(open(stem + ".json", encoding="utf-8"))
        if not a.overwrite and glob.glob(os.path.join(out_dir, name + "_P*.jpg")):
            print(f"[{n}/{len(videos)}] {name}: already done", flush=True)
            continue
        frames, err = pick_frames(vid, a.frames)
        if err:
            problems.append((vid, err))
            print(f"[{n}/{len(videos)}] {name}: {err}", flush=True)
            continue
        os.makedirs(out_dir, exist_ok=True)
        for k, (s, idx, t, frame) in enumerate(frames, 1):
            fname = f"{name}_P{k:02d}.jpg"
            cv2.imwrite(os.path.join(out_dir, fname), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
            h, w = frame.shape[:2]
            rec = {
                **{k2: v for k2, v in label.items() if k2 not in ("kind", "filename", "relative_path", "mime", "bytes")},
                "kind": "video_frame",
                "filename": fname,
                "relative_path": os.path.join(rel, fname).replace(os.sep, "/"),
                "source_video": label.get("filename", os.path.basename(vid)),
                "frame_index": int(idx),
                "frame_time_s": round(float(t), 2),
                "sharpness": round(float(s), 1),
                "width": w,
                "height": h,
            }
            json.dump(rec, open(os.path.join(out_dir, fname[:-4] + ".json"), "w", encoding="utf-8"), indent=2)
            rows.append([rec["relative_path"], label.get("fill_id"), label.get("water_mass_g"), rec["frame_time_s"], rec["sharpness"]])
        if a.sheet:
            contact_sheet(frames, os.path.join(out_dir, f"{name}_sheet.jpg"))
        print(f"[{n}/{len(videos)}] {name}: {len(frames)} photos · {label.get('water_mass_g')} g", flush=True)

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "frames_summary.csv"), "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if f.tell() == 0:
            w.writerow(["photo", "fill_id", "water_mass_g", "time_s", "sharpness"])
        w.writerows(rows)
    print(f"Done: {len(rows)} photos written to {a.out}")
    if problems:
        print(f"{len(problems)} videos need attention:")
        for v, why in problems:
            print(f"  {v}: {why}")
        sys.exit(1 if not rows else 0)


if __name__ == "__main__":
    main()
