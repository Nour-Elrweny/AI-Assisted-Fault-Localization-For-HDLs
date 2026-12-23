"""Train one LoRA adapter per learning rate and compare validation Top-1.

Run from the repository root:
    python adapters/lr_sweep.py /path/to/RTLLM.json
"""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

from huggingface_hub import model_info

parser = argparse.ArgumentParser()
parser.add_argument("data")
parser.add_argument("--model", default="Qwen/Qwen3-1.7B")
parser.add_argument("--mode", choices=["lora", "qlora"], default="lora")
parser.add_argument("--lrs", nargs="+", default=["5e-5", "1e-4", "2e-4", "5e-4"])
parser.add_argument("--epochs", default="3")
parser.add_argument("--output", type=Path, default=Path("runs/lr_sweep"))
args = parser.parse_args()

# Same model revision for every run, so only the learning rate changes.
revision = model_info(args.model).sha
train = Path(__file__).with_name("train.py")
results = []
for lr in args.lrs:
    out = args.output / f"lr_{lr}"
    metrics = out / args.mode / "metrics.json"
    if not metrics.exists():  # finished runs are kept if the session restarts
        subprocess.run([sys.executable, str(train), args.mode, args.data,
                        "--model", args.model, "--revision", revision, "--lr", lr,
                        "--epochs", args.epochs, "--output", str(out)], check=True)
    m = json.loads(metrics.read_text())
    results.append(dict(lr=lr, val_top1=m["val_top1"], train_seconds=round(m["train_seconds"]),
                        peak_GiB=round(m["peak_allocated_GiB"], 2)))
    args.output.mkdir(parents=True, exist_ok=True)
    with open(args.output / "summary.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)

for row in results:
    print(row)
