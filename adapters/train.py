"""Single-line localization. Each invocation loads a fresh base checkpoint."""
import argparse
import json
import random
import time
from pathlib import Path

from data import read_data, tokenize

MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"


def load_adapter(mode, model_id, revision, device, dtype, seed):
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig, set_seed
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training

    options = dict(dtype=dtype, device_map={"": device}, revision=revision)
    if mode == "qlora":
        options["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)
    base = AutoModelForCausalLM.from_pretrained(model_id, **options)
    if mode == "qlora":
        if not getattr(base, "is_loaded_in_4bit", False):
            raise RuntimeError("Expected a 4-bit base")
        base = prepare_model_for_kbit_training(base, use_gradient_checkpointing=False)
    base.config.use_cache = False
    base.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    set_seed(seed)
    config = LoraConfig(task_type="CAUSAL_LM", r=16, lora_alpha=32, lora_dropout=0.05,
                        target_modules=["q_proj", "k_proj", "v_proj", "o_proj"])
    model = get_peft_model(base, config)
    trainable = [name for name, p in model.named_parameters() if p.requires_grad]
    if not trainable or any("lora_" not in name for name in trainable):
        raise RuntimeError("Expected only adapter weights to be trainable")
    return model


def fit(model, rows, device, dtype, epochs, seed, lr):
    import torch

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=lr)
    scaler = torch.amp.GradScaler("cuda", enabled=dtype == torch.float16)
    model.train()
    steps = 0
    for epoch in range(epochs):
        order = list(rows)
        random.Random(seed + epoch).shuffle(order)
        for i, (x, y, _, _) in enumerate(order):
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device.type, dtype=dtype, enabled=device.type == "cuda"):
                loss = model(input_ids=torch.tensor([x+y], device=device),
                             labels=torch.tensor([[-100]*len(x)+y], device=device)).loss
            if not torch.isfinite(loss):
                raise RuntimeError("Nonfinite loss")
            scaler.scale(loss).backward()
            old_scale = scaler.get_scale()
            scaler.step(opt)
            scaler.update()
            if scaler.get_scale() >= old_scale:
                steps += 1
            if i % 20 == 0:
                print("epoch", epoch, "example", i, "loss", loss.item(), flush=True)
    if not steps:
        raise RuntimeError("No optimizer update completed")
    return steps


def evaluate(model, tok, rows, device):
    import torch

    model.eval()
    predictions = []
    with torch.inference_mode():
        for x, _, n, uid in rows:
            ids = torch.tensor([x], device=device)
            answer = model.generate(input_ids=ids, attention_mask=torch.ones_like(ids),
                                    do_sample=False, max_new_tokens=8,
                                    pad_token_id=tok.eos_token_id)
            text = tok.decode(answer[0, len(x):], skip_special_tokens=True).strip()
            predictions.append(dict(uid=uid, target=n, prediction=text, correct=text == f"L{n}"))
    return predictions


def run(args, splits, manifest, out):
    import torch
    from transformers import AutoTokenizer, set_seed

    if not torch.cuda.is_available():
        raise RuntimeError("Use a CUDA GPU for real training. See smoke.py for a CPU test.")
    device = torch.device("cuda:0")
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    set_seed(args.seed)
    tok = AutoTokenizer.from_pretrained(args.model, revision=args.revision)
    samples, excluded = tokenize(tok, splits, args.length)
    spec = dict(manifest, model=args.model, revision=args.revision, epochs=args.epochs, lr=args.lr,
                length=args.length, gpu=torch.cuda.get_device_name(), dtype=str(dtype),
                used={s: len(v) for s, v in samples.items()}, length_exclusions=excluded,
                sample_ids={s: [p[3] for p in v] for s, v in samples.items()})
    other = args.output / ("lora" if args.mode == "qlora" else "qlora") / "spec.json"
    if other.exists() and json.loads(other.read_text()) != spec:
        raise ValueError("Comparison inputs changed. Start both runs under a new --output.")
    (out/"spec.json").write_text(json.dumps(spec, indent=2))
    model = load_adapter(args.mode, args.model, args.revision, device, dtype, args.seed)
    model.print_trainable_parameters()
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    start = time.monotonic()
    steps = fit(model, samples["train"], device, dtype, args.epochs, args.seed, args.lr)
    torch.cuda.synchronize()
    seconds = time.monotonic() - start
    peak = torch.cuda.max_memory_allocated()/2**30
    model.save_pretrained(out)
    tok.save_pretrained(out)
    preds = evaluate(model, tok, samples["val"], device)
    stats = dict(mode=args.mode, train_seconds=seconds, peak_allocated_GiB=peak,
                 optimizer_steps=steps, used=spec["used"],
                 val_top1=sum(p["correct"] for p in preds)/len(preds))
    for name, obj in [("metrics", stats), ("validation", preds)]:
        (out/(name+".json")).write_text(json.dumps(obj, indent=2))
    print(stats)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["audit", "lora", "qlora"])
    parser.add_argument("data", type=Path)
    parser.add_argument("--output", type=Path, default=Path("runs"))
    parser.add_argument("--revision", help="Hugging Face model commit SHA")
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--length", type=int, default=2048)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--lr", type=float, default=2e-4)
    args = parser.parse_args()
    if not 0 < args.lr < 1:
        parser.error("Invalid learning rate")
    out = args.output / args.mode
    if args.mode != "audit":
        import re
        if not re.fullmatch("[0-9a-f]{40}", args.revision or ""):
            parser.error("Supply --revision with a fixed model commit SHA")
        if args.epochs < 1 or args.length < 9 or not 0 <= args.seed < 2**32:
            parser.error("Invalid epochs, length or seed")
        if out.exists():
            parser.error("Output already exists. Use a fresh --output.")
    try:
        splits, manifest = read_data(args.data, out/"audit.json", args.seed)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(manifest, indent=2))
    if args.mode != "audit":
        run(args, splits, manifest, out)


if __name__ == "__main__":
    main()
