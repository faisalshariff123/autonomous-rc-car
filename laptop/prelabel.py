"""Pre-labels recorded frames with the current best.pt so you only fix boxes instead of drawing them.

    python3 laptop/prelabel.py                # dataset/raw -> dataset/prelabeled
    python3 laptop/prelabel.py --conf 0.3     # stricter: fewer (but surer) guesses

Output (YOLO format, ready for Roboflow / Label Studio import):
    dataset/prelabeled/images/*.jpg
    dataset/prelabeled/labels/*.txt     one line per box: class x_center y_center width height (0-1)
    dataset/prelabeled/data.yaml        class names, same order as best.pt
    dataset/prelabeled.zip              upload this to Roboflow

Uses the same filters as autonomy.py (tall boxes and boxes off the floor are dropped), so most
suitcase/door/person guesses never appear. Frames with no guess get an empty .txt: if there really
is no car, leave it empty (that teaches the model what is NOT a car)."""
import argparse, shutil
from pathlib import Path
import cv2
import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("--src", default=str(ROOT / "dataset" / "raw"))
ap.add_argument("--out", default=str(ROOT / "dataset" / "prelabeled"))
ap.add_argument("--conf", type=float, default=0.25)
ap.add_argument("--tall", type=float, default=1.0, help="drop boxes taller than this x width (same as autonomy.py)")
ap.add_argument("--floor", type=float, default=0.5, help="box must reach below this fraction of the picture")
ap.add_argument("--no-filter", action="store_true", help="keep every guess, even doors/suitcases")
a = ap.parse_args()

src, out = Path(a.src), Path(a.out)
imgs = sorted(p for p in src.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
if not imgs:
    raise SystemExit(f"no images in {src}")
(out / "images").mkdir(parents=True, exist_ok=True)
(out / "labels").mkdir(parents=True, exist_ok=True)

model = YOLO(str(Path(__file__).with_name("best.pt")))
device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
names = model.names
boxes_total = empty = 0
for i, p in enumerate(imgs, 1):
    img = cv2.imread(str(p))
    if img is None:
        continue
    h, w = img.shape[:2]
    r = model(img, conf=a.conf, device=device, imgsz=640, augment=True, verbose=False)[0]
    lines = []
    for (x1, y1, x2, y2), c in zip(r.boxes.xyxy.tolist(), r.boxes.cls.tolist()):
        if not a.no_filter and ((y2 - y1) > a.tall * (x2 - x1) or y2 < a.floor * h):
            continue
        lines.append(f"{int(c)} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}")
    shutil.copy2(p, out / "images" / p.name)
    (out / "labels" / (p.stem + ".txt")).write_text("\n".join(lines) + ("\n" if lines else ""))
    boxes_total += len(lines)
    empty += not lines
    print(f"\r{i}/{len(imgs)}", end="", flush=True)

(out / "data.yaml").write_text(
    "train: images\nval: images\n"
    f"nc: {len(names)}\nnames: [{', '.join(repr(names[k]) for k in sorted(names))}]\n")
(out / "classes.txt").write_text("\n".join(names[k] for k in sorted(names)) + "\n")   # for Label Studio
zip_path = shutil.make_archive(str(out), "zip", out)
print(f"\n{len(imgs)} images, {boxes_total} boxes guessed, {empty} with no guess")
print(f"upload: {zip_path}")
