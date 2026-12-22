"""Optional scoring with adapters trained by adapters/train.py."""
import json
import math
from pathlib import Path
import re


def score_lines(model, tokenizer, source, items, limit):
    import torch
    from adapters.data import Example, encode

    lines = sorted({n for s in items for n in range(s["first"], s["last"]+1)})
    model.eval()
    scores = {}
    with torch.inference_mode():
        for n in lines:
            x, y, _, _ = encode(tokenizer, Example("inference", source, n))
            if len(x)+8 > limit or len(y) > 8:
                raise ValueError("Source exceeds training context")
            ids = torch.tensor([x+y], device=model.device)
            out = model(input_ids=ids, use_cache=False, logits_to_keep=len(y)+1)
            logits = out.logits[0, -len(y)-1:-1].float()
            scores[n] = -torch.nn.functional.cross_entropy(
                logits, ids[0, -len(y):], reduction="sum").item()
            if not math.isfinite(scores[n]):
                raise ValueError("Invalid model output")
    best = max(scores.values())
    return {s["id"]: math.exp(max(scores[i] for i in range(s["first"], s["last"]+1))-best)
            for s in items}


def score_adapter(path: Path, source, items):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import PeftModel

    spec = json.loads((path/"spec.json").read_text())
    name = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
    if spec["model"] != name or not re.fullmatch("[a-f0-9]{40}", spec["revision"]):
        raise ValueError("Unexpected base checkpoint")
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    gpu = torch.cuda.is_available()
    base = AutoModelForCausalLM.from_pretrained(
        name, revision=spec["revision"], device_map={"": "cuda:0" if gpu else "cpu"},
        dtype=torch.float16 if gpu else torch.float32)
    model = PeftModel.from_pretrained(base, str(path), is_trainable=False)
    return score_lines(model, tokenizer, source, items, spec["length"])
