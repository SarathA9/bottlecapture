"""Train a water-mass regressor on the BottleCapture dataset.

Reads ONLY your own dataset folder (photos + their JSON labels from the app).
The professor's validation data is never read here.

Honest testing: photos of the same fill share one water amount, so they always stay
together. Cross-validation holds out whole fills (balanced over bottles). A "lockbox"
(--lockbox fills.json) is a set of fills kept out of every choice; --score-lockbox
trains on everything else and scores the lockbox once (logged in LOCKBOX_LOG.md).

    python train.py --data DATA --cv 5 --lockbox lockbox_fills.json --out runs/cv
    python train.py --data DATA --lockbox lockbox_fills.json --score-lockbox --out runs/lock
    python train.py --data DATA --ensemble 3 --out runs/final     # all fills, 3 models
"""
import argparse, csv, datetime, glob, json, os, random
from collections import defaultdict

import numpy as np
import torch
import torch.nn as nn
from PIL import Image, ImageOps
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

from photocache import cache_photos

HERE = os.path.dirname(os.path.abspath(__file__))
NORM = transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])

# ---------------------------------------------------------------- data


def load_items(root, exclude_fills=()):
    items = []
    for js in sorted(glob.glob(os.path.join(root, "**", "*.json"), recursive=True)):
        jpg = js[:-5] + ".jpg"
        if not os.path.exists(jpg):
            continue
        r = json.load(open(js, encoding="utf-8"))
        fill = r.get("fill_id") or f"{r['session_id']}_L{r.get('level_index')}"
        if fill in exclude_fills:
            continue
        items.append(
            dict(
                path=jpg,
                water=float(r["water_mass_g"]),
                fill=fill,
                session=r["session_id"],
                bottle=r["bottle_id"],
                split=r.get("split", "train"),
                reference=float(r.get("reference_water_g") or 0),
                video=r.get("kind") == "video_frame",
            )
        )
    return items


def capacities(items, bottles):
    """Full amount per bottle: the bottle's nominal amount or the largest fill seen."""
    cap = {b: 1.0 for b in bottles}
    for i in items:
        cap[i["bottle"]] = max(cap[i["bottle"]], i["reference"], i["water"])
    return [cap[b] for b in bottles]


def pad_square(im, fill=(0, 0, 0)):
    """Keep the whole bottle: pad to a square instead of cropping."""
    w, h = im.size
    s = max(w, h)
    out = Image.new("RGB", (s, s), fill)
    out.paste(im, ((s - w) // 2, (s - h) // 2))
    return out


def eval_transform(size):
    return transforms.Compose([transforms.Resize(size), transforms.ToTensor(), NORM])


def train_transform(size, aug):
    if aug == "basic":
        steps = [
            # Mild crops only: cutting off the bottle base or neck removes the evidence.
            transforms.RandomResizedCrop(size, scale=(0.75, 1.0), ratio=(0.85, 1.15)),
            transforms.RandomHorizontalFlip(),
            transforms.RandomRotation(8),
            transforms.ColorJitter(0.3, 0.3, 0.2, 0.03),
        ]
    else:  # "strong": other rooms, lamps and phones look different from ours
        steps = [
            transforms.RandomResizedCrop(size, scale=(0.7, 1.0), ratio=(0.8, 1.25)),
            transforms.RandomHorizontalFlip(),
            transforms.RandomApply([transforms.RandomPerspective(0.15, p=1.0)], p=0.3),
            transforms.RandomRotation(10),
            transforms.ColorJitter(0.4, 0.4, 0.3, 0.05),
            transforms.RandomGrayscale(0.05),
            transforms.RandomApply([transforms.GaussianBlur(5, (0.1, 1.5))], p=0.2),
        ]
    return transforms.Compose(steps + [transforms.ToTensor(), NORM])


class Photos(Dataset):
    def __init__(self, items, size, train, bottles, aug="basic"):
        self.items = items
        self.bidx = {b: k for k, b in enumerate(bottles)}
        self.tf = train_transform(size, aug) if train else eval_transform(size)

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        it = self.items[i]
        im = ImageOps.exif_transpose(Image.open(it["path"])).convert("RGB")
        im.thumbnail((1024, 1024))
        x = self.tf(pad_square(im))
        return x, torch.tensor(it["water"], dtype=torch.float32), self.bidx.get(it["bottle"], -1)


# ---------------------------------------------------------------- model


def build(arch, pretrained=True, n_out=1):
    w = "IMAGENET1K_V1" if pretrained else None
    if arch in ("efficientnet_b0", "efficientnet_b2"):
        m = getattr(models, arch)(weights=w)
        n = m.classifier[1].in_features
        m.classifier = nn.Sequential(nn.Dropout(0.3), nn.Linear(n, n_out))
        head = m.classifier
    elif arch == "convnext_tiny":
        m = models.convnext_tiny(weights=w)
        n = m.classifier[2].in_features
        m.classifier[2] = nn.Linear(n, n_out)
        head = m.classifier
    else:
        raise ValueError(arch)
    return m, head


class Regressor(nn.Module):
    """Backbone with outputs [amount, bottle logits...].

    head "direct":   grams = out0 * scale; the bottle logits only help learning (if aux > 0).
    head "fraction": grams = sigmoid(out0) * capacity of the predicted bottle, so the
                     answer always lies between empty and full.
    """

    def __init__(self, arch, bottles, caps, head="direct", aux=0.0, scale=100.0, pretrained=True):
        super().__init__()
        self.cfg = dict(arch=arch, bottles=list(bottles), caps=list(caps), head=head, aux=aux, scale=scale)
        self.nb = len(bottles) if (head == "fraction" or aux > 0) else 0
        self.net, head = build(arch, pretrained, 1 + self.nb)
        object.__setattr__(self, "head_params", head)  # part of self.net; not stored twice
        self.register_buffer("cap", torch.tensor(caps, dtype=torch.float32))

    def forward(self, x):
        return self.net(x)

    def grams(self, out, true_bottle=None):
        if self.cfg["head"] == "direct":
            return out[:, 0] * self.cfg["scale"]
        if true_bottle is not None:  # training: use the known bottle's capacity
            cap = self.cap[true_bottle]
        else:
            cap = torch.softmax(out[:, 1:], 1) @ self.cap
        return torch.sigmoid(out[:, 0]) * cap

    def loss(self, out, y, b):
        s = self.cfg["scale"]
        tb = b if self.cfg["head"] == "fraction" else None
        loss = nn.functional.smooth_l1_loss(self.grams(out, tb) / s, y / s)
        if self.nb and (self.cfg["aux"] > 0 or self.cfg["head"] == "fraction"):
            w = self.cfg["aux"] if self.cfg["aux"] > 0 else 0.2
            loss = loss + w * nn.functional.cross_entropy(out[:, 1:], b)
        return loss


def amp(device):
    # Mixed precision on the GPU: about half the memory and faster on RTX cards.
    return torch.autocast("cuda", dtype=torch.float16, enabled=device == "cuda")


def run_epoch(model, loader, opt, scaler, device, accum=1):
    model.train()
    losses = []
    opt.zero_grad(set_to_none=True)
    for step, (x, y, b) in enumerate(loader):
        x, y, b = x.to(device), y.to(device), b.to(device)
        with amp(device):
            out = model(x)
        loss = model.loss(out.float(), y, b)
        scaler.scale(loss / accum).backward()
        if (step + 1) % accum == 0 or step + 1 == len(loader):
            scaler.step(opt)
            scaler.update()
            opt.zero_grad(set_to_none=True)
        losses.append(loss.item())
    return float(np.mean(losses))


@torch.no_grad()
def predict(models_, items, size, device, batch=16):
    """Average over models, and over each photo and its mirror image."""
    ds = Photos(items, size, False, models_[0].cfg["bottles"])
    total = np.zeros(len(items))
    for model in models_:
        model.eval()
        out = []
        for x, _, _ in DataLoader(ds, batch_size=batch):
            x = x.to(device)
            with amp(device):
                a, c = model(x).float(), model(torch.flip(x, dims=[3])).float()
            out.append(((model.grams(a) + model.grams(c)) / 2).cpu())
        total += torch.cat(out).numpy()
    return np.clip(total / len(models_), 0, None)


def train_model(train_items, args, device, bottles, caps, seed=0, val_items=None):
    torch.manual_seed(seed)
    random.seed(seed)
    np.random.seed(seed)
    model = Regressor(args.arch, bottles, caps, args.head, args.aux, args.scale, not args.no_pretrained).to(device)
    g = torch.Generator().manual_seed(seed)
    dl = DataLoader(
        Photos(train_items, args.size, True, bottles, args.aug),
        batch_size=args.batch,
        shuffle=True,
        generator=g,
        num_workers=args.workers,
        drop_last=len(train_items) > args.batch,
        persistent_workers=args.workers > 0,
    )
    scaler = torch.amp.GradScaler("cuda", enabled=device == "cuda")
    # Stage 1: only the new head learns. Stage 2: everything, with a smaller learning rate.
    for p in model.parameters():
        p.requires_grad = False
    for p in model.head_params.parameters():
        p.requires_grad = True
    opt = torch.optim.AdamW(model.head_params.parameters(), lr=1e-3, weight_decay=1e-4)
    for e in range(args.warmup):
        loss = run_epoch(model, dl, opt, scaler, device, args.accum)
        print(f"  head epoch {e+1}/{args.warmup} loss {loss:.4f}", flush=True)
    for p in model.parameters():
        p.requires_grad = True
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.wd)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, max(args.epochs, 1))
    for e in range(args.epochs):
        loss = run_epoch(model, dl, opt, scaler, device, args.accum)
        sched.step()
        msg = f"  epoch {e+1}/{args.epochs} loss {loss:.4f}"
        if val_items and (e + 1) % 5 == 0:
            p = predict([model], val_items, args.size, device)
            msg += f" | val MAE {np.mean(np.abs(p - np.array([i['water'] for i in val_items]))):.1f} g"
        print(msg, flush=True)
    return model


def save_model(model, size, path):
    torch.save({"state": model.state_dict(), "size": size, **model.cfg}, path)


def load_model(path, device="cpu"):
    ck = torch.load(path, map_location="cpu", weights_only=True)
    if "bottles" not in ck:  # older single-output checkpoints
        ck.update(bottles=["?"], caps=[1.0], head="direct", aux=0.0)
        ck["state"] = {"net." + k: v for k, v in ck["state"].items()}
        ck["state"]["cap"] = torch.tensor([1.0])
    m = Regressor(ck["arch"], ck["bottles"], ck["caps"], ck["head"], ck["aux"], ck["scale"], pretrained=False)
    m.load_state_dict(ck["state"])
    return m.to(device).eval(), ck["size"]


# ---------------------------------------------------------------- reporting


def report(items, pred, title):
    y = np.array([i["water"] for i in items])
    err = np.abs(pred - y)
    byfill = defaultdict(list)
    for i, p in zip(items, pred):
        byfill[i["fill"]].append(p)
    truth = {i["fill"]: i["water"] for i in items}
    fill_err = [abs(np.mean(v) - truth[f]) for f, v in byfill.items()]
    base = np.mean(np.abs(y - y.mean()))
    print(f"\n{title}: {len(items)} photos, {len(byfill)} fills")
    print(f"  MAE per photo        {err.mean():7.1f} g")
    print(f"  MAE of fill average  {np.mean(fill_err):7.1f} g")
    print(f"  median error         {np.median(err):7.1f} g")
    print(f"  within 25 g          {np.mean(err <= 25) * 100:6.1f} %")
    print(f"  within 50 g          {np.mean(err <= 50) * 100:6.1f} %")
    print(f"  (always guessing the average here would score {base:.1f} g)")
    per = {}
    for b in sorted({i["bottle"] for i in items}):
        sel = np.array([i["bottle"] == b for i in items])
        per[b] = float(err[sel].mean())
        print(f"    {b}: {err[sel].mean():6.1f} g over {sel.sum()} photos (guessing {np.mean(np.abs(y[sel] - y[sel].mean())):.1f} g)")
    return dict(
        mae=float(err.mean()), fill_mae=float(np.mean(fill_err)), median=float(np.median(err)),
        within25=float(np.mean(err <= 25)), within50=float(np.mean(err <= 50)),
        baseline=float(base), per_bottle=per, n=len(items), fills=len(byfill),
    )


def write_preds(items, pred, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["photo", "bottle", "fill", "true_g", "pred_g", "source"])
        for i, p in zip(items, pred):
            w.writerow([os.path.basename(i.get("original", i["path"])), i["bottle"], i["fill"], i["water"], round(float(p), 1),
                        "video" if i.get("video") else "photo"])


# ---------------------------------------------------------------- linear probe


@torch.no_grad()
def linear_probe(items, folds, args, device, bottles):
    """Keep the network frozen; fit only a ridge regression on its features."""
    from sklearn.linear_model import RidgeCV
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    net, _ = build(args.arch, not args.no_pretrained)
    if args.arch.startswith("efficientnet"):
        net.classifier = nn.Identity()
    else:
        net.classifier[2] = nn.Identity()
    net.to(device).eval()
    feats = []
    for x, _, _ in DataLoader(Photos(items, args.size, False, bottles), batch_size=16):
        x = x.to(device)
        feats.append(((net(x) + net(torch.flip(x, dims=[3]))) / 2).cpu())
    X = torch.cat(feats).numpy()
    y = np.array([i["water"] for i in items])
    preds = np.zeros(len(items))
    for held in folds:
        te = np.array([i["fill"] in held for i in items])
        reg = make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-1, 5, 25)))
        reg.fit(X[~te], y[~te])
        preds[te] = np.clip(reg.predict(X[te]), 0, None)
    return preds


# ---------------------------------------------------------------- splits


def grouped_folds(items, k, seed):
    """Whole fills per fold; each bottle's fills (sorted by amount) dealt round the folds,
    so every fold has every bottle and a spread of amounts.
    Photo fills are dealt first and video fills after them, so adding video data leaves the
    photo fills in exactly the same folds (a fair before/after comparison)."""
    rng = random.Random(seed)
    folds = [[] for _ in range(k)]
    by_bottle = defaultdict(dict)
    for i in items:
        by_bottle[(i.get("video", False), i["bottle"])][i["fill"]] = i["water"]
    start = 0
    for b in sorted(by_bottle):
        fills = sorted(by_bottle[b], key=lambda f: (by_bottle[b][f], f))
        for n in range(0, len(fills), k):
            chunk = fills[n : n + k]
            rng.shuffle(chunk)
            for j, f in enumerate(chunk):
                folds[(start + j) % k].append(f)
        start += len(fills)
    return folds


def make_lockbox(items, frac, seed):
    """Pick about `frac` of each bottle's fills, spread over the amounts."""
    folds = grouped_folds(items, round(1 / frac), seed + 1000)
    return sorted(folds[0])


# ---------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="Your BottleCapture Dataset folder")
    ap.add_argument("--out", default="runs/model")
    ap.add_argument("--arch", default="efficientnet_b0", choices=["efficientnet_b0", "efficientnet_b2", "convnext_tiny"])
    ap.add_argument("--size", type=int, default=384)
    ap.add_argument("--epochs", type=int, default=25)
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--accum", type=int, default=1, help="gradient accumulation steps (small batches, same effect)")
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--wd", type=float, default=1e-4)
    ap.add_argument("--scale", type=float, default=100.0, help="grams per output unit")
    ap.add_argument("--head", default="direct", choices=["direct", "fraction"])
    ap.add_argument("--aux", type=float, default=0.0, help="weight of the extra 'which bottle' task (0 = off)")
    ap.add_argument("--aug", default="basic", choices=["basic", "strong"])
    ap.add_argument("--cv", type=int, default=0, help="grouped k-fold over fills (0 = off)")
    ap.add_argument("--ensemble", type=int, default=1, help="models with different seeds, averaged")
    ap.add_argument("--lockbox", help="JSON list of fill ids kept out of everything except --score-lockbox")
    ap.add_argument("--make-lockbox", type=float, default=0, help="create --lockbox with this fraction of fills, then stop")
    ap.add_argument("--score-lockbox", action="store_true", help="train on non-lockbox fills, score the lockbox once")
    ap.add_argument("--exclude-fill", action="append", default=[], help="fill_id to leave out (bad label)")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--mem-cap-mb", type=int, default=0, help="never use more GPU memory than this (shared GPUs)")
    ap.add_argument("--no-pretrained", action="store_true", help="only for offline smoke tests")
    ap.add_argument("--probe", action="store_true", help="with --cv: frozen network + ridge regression")
    ap.add_argument("--cache", default=os.path.expanduser("~/bottle_cache"), help="folder for shrunk copies of the photos")
    ap.add_argument("--no-cache", action="store_true", help="read the original photos every epoch (slow)")
    args = ap.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda" and args.mem_cap_mb:
        total = torch.cuda.get_device_properties(0).total_memory / 2**20
        torch.cuda.set_per_process_memory_fraction(min(1.0, args.mem_cap_mb / total))
    items = load_items(args.data, set(args.exclude_fill))
    bottles = sorted({i["bottle"] for i in items})
    caps = capacities(items, bottles)

    if args.make_lockbox:
        if os.path.exists(args.lockbox):
            raise SystemExit(f"{args.lockbox} already exists; a lockbox is chosen once and never changed.")
        lock = make_lockbox(items, args.make_lockbox, args.seed)
        json.dump(lock, open(args.lockbox, "w"), indent=1)
        n = sum(i["fill"] in set(lock) for i in items)
        print(f"Lockbox: {len(lock)} fills, {n} photos -> {args.lockbox}")
        return

    lock = set(json.load(open(args.lockbox))) if args.lockbox else set()
    locked = [i for i in items if i["fill"] in lock]
    dev = [i for i in items if i["fill"] not in lock]
    if not args.no_cache:
        cache_photos(items, args.cache, longest=1024, workers=max(args.workers, 2))
    fills = sorted({i["fill"] for i in dev})
    print(f"{len(dev)} photos, {len(fills)} fills, {len(bottles)} bottles, device {device}"
          + (f" ({len(locked)} photos / {len(lock)} fills locked away)" if lock else ""), flush=True)
    print(f"Settings: {json.dumps({k: v for k, v in vars(args).items() if k not in ('data', 'cache')})}", flush=True)
    os.makedirs(args.out, exist_ok=True)

    if args.cv:
        folds = grouped_folds(dev, args.cv, args.seed)
        if args.probe:
            preds = linear_probe(dev, folds, args, device, bottles)
            res = report(dev, preds, f"Linear probe, grouped {args.cv}-fold (whole fills held out)")
            json.dump(res, open(os.path.join(args.out, "probe_cv.json"), "w"), indent=1)
            return
        preds = np.zeros(len(dev))
        for k, held in enumerate(folds):
            held = set(held)
            print(f"\nFold {k+1}/{args.cv}: holding out {len(held)} fills", flush=True)
            tr = [i for i in dev if i["fill"] not in held]
            te_idx = [n for n, i in enumerate(dev) if i["fill"] in held]
            assert not ({i["fill"] for i in tr} & held), "fill leaked into training"
            ms = [train_model(tr, args, device, bottles, caps, args.seed * 100 + k * 10 + s) for s in range(args.ensemble)]
            preds[te_idx] = predict(ms, [dev[n] for n in te_idx], args.size, device)
            del ms
            torch.cuda.empty_cache()
        res = report(dev, preds, f"Grouped {args.cv}-fold cross-validation (whole fills held out)")
        res["settings"] = {k: v for k, v in vars(args).items() if k not in ("data", "cache")}
        json.dump(res, open(os.path.join(args.out, "cv.json"), "w"), indent=1)
        write_preds(dev, preds, os.path.join(args.out, "cv_predictions.csv"))
        return

    if args.score_lockbox:
        if not locked:
            raise SystemExit("--score-lockbox needs --lockbox with fills in it")
        log = os.path.join(HERE, "LOCKBOX_LOG.md")
        if os.path.exists(log):
            print(f"Note: the lockbox was scored before (see {log}). Every look is logged.")
        assert not ({i["fill"] for i in dev} & lock)
        ms = [train_model(dev, args, device, bottles, caps, args.seed * 100 + s) for s in range(args.ensemble)]
        for n, m in enumerate(ms):
            save_model(m, args.size, os.path.join(args.out, f"model_{n}.pt"))
        preds = predict(ms, locked, args.size, device)
        res = report(locked, preds, "LOCKBOX (fills never used for any choice)")
        json.dump(res, open(os.path.join(args.out, "lockbox.json"), "w"), indent=1)
        write_preds(locked, preds, os.path.join(args.out, "lockbox_predictions.csv"))
        new = not os.path.exists(log)
        with open(log, "a") as f:
            if new:
                f.write("# Lockbox scores\n\nFills set aside before any experiment. One line per look.\n\n")
            f.write(f"- {datetime.datetime.now():%Y-%m-%d %H:%M} · {args.out} · {len(locked)} photos / {len(lock)} fills · "
                    f"MAE {res['mae']:.1f} g · fill MAE {res['fill_mae']:.1f} g · guessing {res['baseline']:.1f} g\n")
        return

    # Final model(s): all fills, lockbox included (it has done its job by now).
    train = [i for i in items if i["split"] not in ("validation", "holdout")]
    for s in range(args.ensemble):
        m = train_model(train, args, device, bottles, caps, args.seed * 100 + s)
        path = os.path.join(args.out, "model.pt" if args.ensemble == 1 else f"model_{s}.pt")
        save_model(m, args.size, path)
        print(f"\nSaved {path}", flush=True)
        del m
        torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
