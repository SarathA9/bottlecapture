"""Long, honest search for the best water-mass model.

1. Lockbox: about 20% of each bottle's fills are set aside once (ml/lockbox_fills.json).
   They take no part in any choice below.
2. Settings are compared by grouped 5-fold cross-validation on the other fills only.
3. The winning settings train an ensemble on the non-lockbox fills; the lockbox is scored once.
4. The final ensemble trains on all fills.

Shared GPU: before each step it waits until at least --min-free-mb is free, and each
training process caps itself at --cap-mb. If memory still runs out, the step is retried
with half the batch (same effective batch through gradient accumulation).
Finished steps are skipped when the script is started again, so it can resume.

    python sweep.py --data ~/bottle_data --runs ~/bottle_runs/long
"""
import argparse, datetime, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
TIE_G = 3.0  # differences smaller than this are noise; keep the simpler/cheaper settings


def log(msg):
    print(f"[{datetime.datetime.now():%H:%M}] {msg}", flush=True)


def gpu_free_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=30).stdout
        return int(out.split()[0])
    except Exception:
        return -1


def wait_for_gpu(min_free):
    waited = 0
    while True:
        free = gpu_free_mb()
        if free >= min_free:
            if waited:
                log(f"GPU has {free} MB free again, continuing")
            return
        if waited % 600 == 0:
            log(f"Waiting: only {free} MB GPU memory free (need {min_free}). Other users' jobs are left alone.")
        time.sleep(60)
        waited += 60


def train(a, name, opts, kind="cv"):
    """Run train.py once (resumable). Returns its result dict, or None if it failed."""
    out = os.path.join(a.runs, name)
    result = os.path.join(out, {"cv": "cv.json", "lockbox": "lockbox.json", "final": "model_2.pt"}[kind])
    if os.path.exists(result):
        log(f"{name}: already done, skipping")
        return json.load(open(result)) if result.endswith(".json") else {}
    opts = dict(opts)
    for attempt in range(4):
        wait_for_gpu(a.min_free_mb)
        cmd = [sys.executable, "-u", os.path.join(HERE, "train.py"), "--data", a.data, "--out", out,
               "--workers", "4", "--mem-cap-mb", str(a.cap_mb)]
        if kind == "cv":
            cmd += ["--cv", "5", "--lockbox", a.lockbox]
        elif kind == "lockbox":
            cmd += ["--score-lockbox", "--lockbox", a.lockbox, "--ensemble", "3"]
        else:
            cmd += ["--ensemble", "3"]
        for k, v in opts.items():
            cmd += [f"--{k}", str(v)]
        log(f"{name}: start ({' '.join(cmd[3:])})")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "train.log"), "a") as f:
            rc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=HERE).returncode
        if rc == 0:
            r = json.load(open(result)) if result.endswith(".json") else {}
            if "mae" in r:
                log(f"{name}: MAE per photo {r['mae']:.1f} g, fill average {r['fill_mae']:.1f} g "
                    f"(guessing {r['baseline']:.1f} g)")
            else:
                log(f"{name}: done")
            return r
        tail = open(os.path.join(out, "train.log")).read()[-3000:]
        if "out of memory" in tail.lower() and opts.get("batch", 16) > 2:
            opts["batch"] = opts.get("batch", 16) // 2
            opts["accum"] = opts.get("accum", 1) * 2
            log(f"{name}: ran out of GPU memory; retrying with batch {opts['batch']} x {opts['accum']}")
            continue
        log(f"{name}: FAILED (exit {rc}); see {out}/train.log")
        if attempt == 0:
            log(f"{name}: retrying once in 5 minutes")
            time.sleep(300)
            continue
        return None
    return None


def best(results):
    """Lowest cross-validated MAE; within TIE_G of an earlier (cheaper) entry, keep the earlier one."""
    ok = [(n, o, r) for n, o, r in results if r]
    if not ok:
        raise SystemExit("Every configuration failed; nothing to choose from.")
    pick = ok[0]
    for cand in ok[1:]:
        if cand[2]["mae"] < pick[2]["mae"] - TIE_G:
            pick = cand
    return pick


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--runs", default=os.path.expanduser("~/bottle_runs/long"))
    ap.add_argument("--lockbox", default=os.path.join(HERE, "lockbox_fills.json"))
    ap.add_argument("--min-free-mb", type=int, default=3072)
    ap.add_argument("--cap-mb", type=int, default=2700)
    a = ap.parse_args()
    a.data = os.path.abspath(os.path.expanduser(a.data))
    os.makedirs(a.runs, exist_ok=True)
    log(f"Long run started on {os.uname().nodename}; results in {a.runs}")

    if not os.path.exists(a.lockbox):
        subprocess.run([sys.executable, os.path.join(HERE, "train.py"), "--data", a.data,
                        "--lockbox", a.lockbox, "--make-lockbox", "0.2"], check=True, cwd=HERE)
    log(f"Lockbox: {len(json.load(open(a.lockbox)))} fills, kept out of every choice")

    common = dict(batch=8, accum=2)
    results = []

    def cv(name, **o):
        opts = {**common, **o}
        results.append((name, opts, train(a, name, opts)))
        return results[-1]

    # Stage A: what the network should output, and how hard to augment.
    A = [
        cv("A1_b0_basic", arch="efficientnet_b0", size=384, epochs=25),
        cv("A2_b0_strong_aux", arch="efficientnet_b0", size=384, epochs=40, aug="strong", aux=0.3),
        cv("A3_b0_strong_fraction", arch="efficientnet_b0", size=384, epochs=40, aug="strong", head="fraction", aux=0.3),
    ]
    name, opts, r = best(A)
    head = {k: opts[k] for k in ("aug", "head", "aux", "epochs") if k in opts}
    log(f"Stage A winner: {name} ({r['mae']:.1f} g)")

    # Stage B: bigger pictures / bigger networks with the winning head.
    B = [
        cv("B1_b0_512", **{**head, "arch": "efficientnet_b0", "size": 512}),
        cv("B2_b2_448", **{**head, "arch": "efficientnet_b2", "size": 448}),
        cv("B3_convnext_384", **{**head, "arch": "convnext_tiny", "size": 384, "lr": 1e-4, "wd": 0.05}),
    ]
    name, opts, r = best([(name, opts, r)] + B)
    log(f"Stage B winner: {name} ({r['mae']:.1f} g)")

    # Stage C: learning rate and length for the winner.
    lr = opts.get("lr", 2e-4)
    C = [
        cv("C1_lr_half", **{**opts, "lr": lr / 2}),
        cv("C2_longer", **{**opts, "epochs": int(opts.get("epochs", 25) * 1.5)}),
    ]
    name, opts, r = best([(name, opts, r)] + C)
    log(f"Chosen settings: {name}: {json.dumps(opts)} (CV {r['mae']:.1f} g per photo)")

    with open(os.path.join(a.runs, "summary.md"), "w") as f:
        f.write("| run | MAE per photo | fill average | within 25 g | guessing |\n|---|---|---|---|---|\n")
        for n, _, rr in results:
            if rr:
                f.write(f"| {n} | {rr['mae']:.1f} | {rr['fill_mae']:.1f} | {rr['within25']*100:.0f}% | {rr['baseline']:.1f} |\n")
            else:
                f.write(f"| {n} | failed | | | |\n")
        f.write(f"\nChosen: {name} {json.dumps(opts)}\n")
    json.dump(dict(chosen=name, opts=opts), open(os.path.join(a.runs, "chosen.json"), "w"), indent=1)

    # The one look at the lockbox, then the final ensemble on everything.
    lock = train(a, "lockbox", opts, kind="lockbox")
    if lock:
        log(f"LOCKBOX: MAE per photo {lock['mae']:.1f} g, fill average {lock['fill_mae']:.1f} g, "
            f"within 25 g {lock['within25']*100:.0f}% (guessing {lock['baseline']:.1f} g)")
    if train(a, "final", opts, kind="final") is None:
        log("FAILED: final ensemble did not train")
        sys.exit(1)
    log(f"DONE. Final ensemble: {a.runs}/final (use: python evaluate.py --model {a.runs}/final ...)")


if __name__ == "__main__":
    main()
