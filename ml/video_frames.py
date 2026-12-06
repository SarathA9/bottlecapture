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
  2. A video filmed at several stops with pauses is cut at the jumps between
     stops (the label file lists the stops in order). Each stop gives --per-stop
     photos, tagged with that stop's spot and label side. If the jumps are not
     clear, the whole video is treated as one piece and the tags stay empty.
  3. Within a piece, the sharpest frame of each equal time slot is kept
     (variance of the Laplacian), minus blurry and near-identical frames.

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
CUT_MIN = 20.0  # a jump between paused stops changes the picture at least this much
DIVERSE_DIFF = 15.0  # "many" mode: a kept frame differs at least this much from all others of its stop
SHARP_KEEP = 0.6
MIN_GAP_FRAMES = 20  # "many" mode: kept frames of one stop are at least ~0.7 s apart (at 30 fps)  # "many" mode: a frame needs at least this share of its stop's median sharpness
PEAK_MIN = 6.0  # ... and is this much bigger than the change just before and after it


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


def reopen(path, tmp):
    if tmp:
        return cv2.VideoCapture(os.path.join(tmp, "converted.mp4"))
    cap, _ = open_video(path)
    return cap


def split_segments(samples, n_stops, fps=30.0):
    """Paused videos jump from one stop to the next in a single frame. Moving the
    phone also changes the picture, but gradually over several frames. So a cut
    is a big jump whose neighbours are small; take the n_stops-1 clearest ones."""
    if n_stops <= 1 or len(samples) < 2 * n_stops:
        return [samples], False
    j = [0.0] + [float(np.mean(cv2.absdiff(samples[i][2], samples[i - 1][2]))) for i in range(1, len(samples))]
    peak = [j[i] - max(j[i - 1] if i > 1 else 0.0, j[i + 1] if i + 1 < len(j) else 0.0) for i in range(len(j))]
    gap = 2.0 * fps  # stops are at least 2 s apart
    cuts = []
    for i in sorted(range(1, len(j)), key=lambda i: -peak[i]):
        if len(cuts) == n_stops - 1:
            break
        if all(abs(samples[i][0] - samples[c][0]) >= gap for c in cuts):
            cuts.append(i)
    if len(cuts) < n_stops - 1 or min(j[c] for c in cuts) < CUT_MIN or min(peak[c] for c in cuts) < PEAK_MIN:
        return [samples], False
    bounds = [0, *sorted(cuts), len(samples)]
    return [samples[bounds[k] : bounds[k + 1]] for k in range(n_stops)], True


def best_in(samples, n):
    """Sharpest frame in each of n equal slots, minus blurry and repeated frames."""
    if not samples:
        return []
    n = min(n, len(samples))
    slots = np.array_split(np.arange(len(samples)), n)
    winners = [max((samples[i] for i in sl), key=lambda x: x[1]) for sl in slots if len(sl)]
    med = float(np.median([w[1] for w in winners]))
    winners = [w for w in winners if w[1] >= BLUR_RATIO * med]
    kept = []
    for w in winners:
        if all(np.mean(cv2.absdiff(w[2], k[2])) >= SAME_DIFF for k in kept):
            kept.append(w)
    return kept


def diverse_in(samples, max_n, min_diff=DIVERSE_DIFF, min_gap=None):
    """As many good frames as possible: sharpest first, each one clearly
    different (new height, distance or angle) from every frame already kept."""
    if not samples:
        return []
    if min_gap is None:
        min_gap = MIN_GAP_FRAMES
    med = float(np.median([x[1] for x in samples]))
    pool = sorted((x for x in samples if x[1] >= SHARP_KEEP * med), key=lambda x: -x[1])
    kept = []
    for x in pool:
        if len(kept) >= max_n:
            break
        # Different enough in picture AND in time: the background can change a
        # lot through a window while the bottle itself looks the same.
        if all(np.mean(cv2.absdiff(x[2], k[2])) >= min_diff and abs(x[0] - k[0]) >= min_gap for k in kept):
            kept.append(x)
    return sorted(kept, key=lambda x: x[0])


def pick_frames(path, n_frames, n_stops=1, per_stop=3, many=False):
    """Returns ([(sharpness, index, time_s, frame, stop_no or None)], error)."""
    cap, tmp = open_video(path)
    if cap is None:
        return None, "OpenCV could not read this video (install ffmpeg, then run again)"
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, round(fps / SAMPLE_HZ))
    # Pass 1: small grey copies of a few frames per second.
    samples, i = [], 0
    while cap.grab():
        if i % step == 0:
            ok, frame = cap.retrieve()
            if ok:
                g = thumb(frame)
                samples.append((i, sharpness(g), g))
        i += 1
    cap.release()
    total = i
    edge = int(EDGE_S * fps)
    if total > 2 * edge + 2 * step * n_frames:
        samples = [x for x in samples if edge <= x[0] < total - edge]
    if not samples:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        return None, "no readable frames"
    segments, split_ok = split_segments(samples, n_stops, fps)
    chosen = {}  # frame index -> (sharpness, stop number or None)
    if split_ok:
        for k, seg in enumerate(segments):
            # skip the first and last moments of each stop (pause / resume)
            core = seg[2:-2] if len(seg) > 8 else seg
            for idx, sh, _ in (diverse_in(core, per_stop) if many else best_in(core, per_stop)):
                chosen[idx] = (sh, k)
    else:
        if many:  # no usable stops: about per_stop photos for every 7 s of video
            n_frames = max(per_stop, min(n_frames, per_stop * round(len(samples) / (7 * SAMPLE_HZ))))
        for idx, sh, _ in (diverse_in(samples, n_frames) if many else best_in(samples, n_frames)):
            chosen[idx] = (sh, 0 if n_stops == 1 else None)
    # Pass 2: the chosen frames at full resolution.
    cap, out, i = reopen(path, tmp), [], 0
    while cap is not None and cap.grab():
        if i in chosen:
            ok, frame = cap.retrieve()
            if ok:
                sh, k = chosen[i]
                out.append((sh, i, i / fps, frame, k))
        i += 1
    if cap is not None:
        cap.release()
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    return out, None


def contact_sheet(frames, path, cols=4, width=300):
    tiles = []
    for _, _, t, f, _ in frames:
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
    ap.add_argument("--frames", type=int, default=12, help="photos per video at most when it has no stops (default 12)")
    ap.add_argument("--per-stop", type=int, default=3, help="photos per filmed stop (default 3; the upper limit with --many)")
    ap.add_argument("--many", action="store_true", help="keep every sharp frame that is clearly different, up to --per-stop per stop")
    ap.add_argument("--sheet", action="store_true", help="also save one contact sheet per video for checking")
    ap.add_argument("--budget", type=float, default=0, help="stop after about this many seconds (run again to continue)")
    ap.add_argument("--overwrite", action="store_true", help="redo videos that already have photos")
    a = ap.parse_args()

    videos = sorted(
        p for p in glob.glob(os.path.join(a.videos, "**", "*"), recursive=True) if p.lower().endswith(VIDEO_EXT)
    )
    print(f"{len(videos)} videos found in {a.videos}", flush=True)
    rows, problems = [], []
    import time
    t0, last = time.time(), 0.0
    for n, vid in enumerate(videos, 1):
        stem, _ = os.path.splitext(vid)
        rel = os.path.relpath(os.path.dirname(vid), a.videos)
        name = os.path.basename(stem)
        out_dir = os.path.join(a.out, rel)
        if not os.path.exists(stem + ".json"):
            problems.append((vid, "no label file next to it, skipped"))
            continue
        label = json.load(open(stem + ".json", encoding="utf-8"))
        # A video counts as done once its last file is written (the contact sheet
        # with --sheet, else the summary marker), so a stopped run redoes it.
        marker = os.path.join(out_dir, name + ("_sheet.jpg" if a.sheet else "_done.txt"))
        if not a.overwrite and os.path.exists(marker):
            print(f"[{n}/{len(videos)}] {name}: already done", flush=True)
            continue
        stops = label.get("stops") or []
        # A video of one stop gives --per-stop photos; an old video without a
        # stop list gives up to --frames.
        want = a.per_stop if len(stops) == 1 else a.frames
        if a.many and len(stops) != 1:
            want = a.per_stop * max(4, len(stops))
        if a.budget and time.time() - t0 + max(last, 20) > a.budget:
            print(f"BUDGET: stopped before video {n}; run again to continue", flush=True)
            break
        t1 = time.time()
        frames, err = pick_frames(vid, want, max(1, len(stops)), a.per_stop, a.many)
        last = time.time() - t1
        if err:
            problems.append((vid, err))
            print(f"[{n}/{len(videos)}] {name}: {err}", flush=True)
            continue
        os.makedirs(out_dir, exist_ok=True)
        for k, (s, idx, t, frame, stop) in enumerate(frames, 1):
            fname = f"{name}_P{k:02d}.jpg"
            cv2.imwrite(os.path.join(out_dir, fname), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
            h, w = frame.shape[:2]
            rec = {
                **{k2: v for k2, v in label.items() if k2 not in ("kind", "filename", "relative_path", "mime", "bytes", "stops", "duration_s", "width", "height")},
                "kind": "video_frame",
                "filename": fname,
                "relative_path": os.path.join(rel, fname).replace(os.sep, "/"),
                "source_video": label.get("filename", os.path.basename(vid)),
                "frame_index": int(idx),
                "frame_time_s": round(float(t), 2),
                "sharpness": round(float(s), 1),
                # Spot and label side of the stop this frame came from (unknown if
                # the pauses could not be found reliably).
                "stop": None if stop is None else stop + 1,
                "spot": stops[stop]["spot"] if stop is not None and stop < len(stops) else None,
                "label_facing": stops[stop]["facing"] if stop is not None and stop < len(stops) else None,
                "width": w,
                "height": h,
            }
            json.dump(rec, open(os.path.join(out_dir, fname[:-4] + ".json"), "w", encoding="utf-8"), indent=2)
            rows.append([rec["relative_path"], label.get("fill_id"), label.get("water_mass_g"), rec["frame_time_s"], rec["sharpness"]])
        if a.sheet:
            contact_sheet(frames, os.path.join(out_dir, f"{name}_sheet.jpg"))
        else:
            open(marker, "w").write(f"{len(frames)} photos\n")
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
