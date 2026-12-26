"""Retrain best.pt on the laptop's GTX 1650, starting from the current best.pt (keeps what it learned).

    python3 laptop/train.py ~/Downloads/my-roboflow-export/data.yaml
    python3 laptop/train.py <data.yaml> --epochs 80 --batch 6

Use a Roboflow export in "YOLOv8" format (unzip it first). Keep the class names and order the same as
best.pt (RC Car, RC_Car_Stuck, toy-car) or the class layer is reset.

The result is saved as laptop/best_new.pt. best.pt is NOT replaced: compare them, then swap yourself:
    mv laptop/best.pt laptop/best_old.pt && mv laptop/best_new.pt laptop/best.pt"""
import argparse, shutil
from pathlib import Path
from ultralytics import YOLO

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("data", help="path to the dataset's data.yaml")
ap.add_argument("--epochs", type=int, default=50)   # few hundred images: ~50 is plenty, more = overfitting
ap.add_argument("--batch", type=int, default=8)     # 8 uses ~3.5 GB of the 1650's 4 GB; use 6 or 4 if out of memory
ap.add_argument("--lr0", type=float, default=0.001)  # low learning rate: adjust gently, don't overwrite old knowledge
ap.add_argument("--allow-new-classes", action="store_true", help="train even if class names differ from best.pt")
a = ap.parse_args()

data = Path(a.data).expanduser().resolve()
model = YOLO(str(HERE / "best.pt"))
from ultralytics.utils import YAML
ds = YAML.load(str(data))
ds_names = ds["names"] if isinstance(ds["names"], list) else [ds["names"][k] for k in sorted(ds["names"])]
old_names = [model.names[k] for k in sorted(model.names)]
print("classes in best.pt:", old_names)
print("classes in dataset:", ds_names)
if ds_names != old_names and not a.allow_new_classes:
    raise SystemExit(
        "\nClass names/order differ from best.pt, so the class layer would be reset and class numbers would shift.\n"
        "Usual cause: an image in Roboflow uses the project-name class (e.g. 'RC-Cars-Obstacles-Walls').\n"
        "Fix the labels in Roboflow and re-export, or rerun with --allow-new-classes if you changed them on purpose.")
model.train(
    data=str(data),
    epochs=a.epochs,
    imgsz=640,
    batch=a.batch,
    lr0=a.lr0,
    patience=15,       # stop early if validation stops improving for 15 epochs
    amp=False,         # FP16 is broken on GTX 16-series cards (detected nothing in our tests)
    workers=4,
    device=0,
    project=str(HERE.parent / "dataset" / "runs"),
    name="retrain",
    exist_ok=False,
)
best = Path(model.trainer.best)
shutil.copy2(best, HERE / "best_new.pt")
print(f"\nsaved {HERE / 'best_new.pt'}  (training charts: {best.parent.parent})")
