"""Standard-library RTLLM adapter. Keep source labels out of the input."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import re


@dataclass(frozen=True)
class Example:
    family: str
    code: str
    line: int

    @property
    def uid(self):
        return hashlib.sha256(self.code.encode()).hexdigest()


def family_of(design):
    ref = design.get("reference")
    path = ref.get("path") if isinstance(ref, dict) else None
    if not isinstance(path, str):
        return None
    parts = path.strip().replace("\\", "/").split("/")
    if len(parts) < 3 or any(p in ("", ".", "..") for p in parts):
        return None
    return "/".join(parts[:-2]).casefold()


def parse_mutant(m, family):
    if not isinstance(m, dict):
        return "bad_mutant"
    status = m.get("status")
    if status != "observable_mutation":
        return status if status in ("compile_error", "timeout", "watchdog_timeout",
                                    "simulation_error", "reference_unavailable",
                                    "undetected_mutation") else "other_status"
    code, label = m.get("code"), m.get("buggy_line")
    if not isinstance(code, str) or not code.strip() or "\x00" in code:
        return "bad_code"
    try:
        code.encode()
    except UnicodeError:
        return "bad_code"
    if "<|im_start|>" in code or "<|im_end|>" in code or "<|endoftext|>" in code:
        return "chat_marker"
    if not isinstance(label, str):
        return "bad_label"
    match = re.fullmatch(r"line ([1-9][0-9]{0,8}):[ \t]*(.+)", label.strip())
    if not match:
        return "bad_label"
    n = int(match[1])
    lines = [line.rstrip() for line in code.splitlines()]
    if n > len(lines) or not lines[n-1].strip():
        return "bad_line_number"
    if lines[n-1].strip() != match[2].strip():
        return "label_mismatch"
    if lines[n-1].lstrip().startswith(("//", "/*")):
        return "comment_target"
    return Example(family, "\n".join(lines).rstrip(), n)


def prepare(data):
    """Return accepted examples and path-free diagnostics for each rejected row."""
    if not isinstance(data, dict) or not isinstance(data.get("designs"), list):
        raise ValueError("Expected an RTLLM JSON object with a designs array")
    rejected, buckets = [], defaultdict(list)
    statuses = Counter()
    for i, design in enumerate(data["designs"]):
        if not isinstance(design, dict) or not isinstance(design.get("mutants"), list):
            rejected.append({"design": i, "reason": "bad_design"})
            continue
        family = family_of(design)
        for j, m in enumerate(design["mutants"]):
            loc = {"design": i, "mutant": j}
            item = parse_mutant(m, family) if family else "bad_family"
            if isinstance(item, str):
                rejected.append(dict(loc, reason=item))
                continue
            status = m.get("testbench_status")
            statuses[status if status in ("failed", "passed", "inconclusive") else "other"] += 1
            buckets[item.uid].append((item, loc))
    rows = []
    for uid in sorted(buckets):
        entries = buckets[uid]
        if len({row.line for row, _ in entries}) > 1:
            reason = "conflicting_labels"
        elif len({row.family for row, _ in entries}) > 1:
            reason = "cross_family_copy"
        else:
            rows.append(entries[0][0])
            entries = entries[1:]
            reason = "duplicate"
        rejected.extend(dict(loc, reason=reason) for _, loc in entries)
    return rows, {"rejected": rejected, "observable_tb_before_dedup": dict(statuses),
                  "skip_counts": dict(Counter(x["reason"] for x in rejected))}


def split_rows(rows, seed=42):
    groups = sorted({r.family for r in rows})
    if len(groups) < 3:
        raise ValueError("Need at least three usable families. See audit report.")
    random.Random(seed).shuffle(groups)
    k = max(1, round(len(groups)*0.15))
    mapping = dict(train=groups[2*k:], val=groups[k:2*k], test=groups[:k])
    return {s: [r for r in rows if r.family in g] for s, g in mapping.items()}


def read_data(path, report_path, seed=42):
    raw = Path(path).read_bytes()
    rows, audit = prepare(json.loads(raw.decode("utf-8-sig")))
    audit.update(accepted=len(rows), sha256=hashlib.sha256(raw).hexdigest(), seed=seed)
    try:
        splits = split_rows(rows, seed)
        audit["groups"] = {s: sorted({x.family for x in v}) for s,v in splits.items()}
        audit["counts"] = {s: len(v) for s,v in splits.items()}
    finally:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(audit, indent=2), encoding="utf8")
    return splits, {k:v for k,v in audit.items() if k != "rejected"}


def encode(tok, row):
    numbered = "\n".join(f"{i:4} | {line}" for i,line in enumerate(row.code.splitlines(),1))
    prompt = "Find the single faulty Verilog line. Reply only L<number>.\n"+numbered
    prefix = tok.apply_chat_template([{"role":"user","content":prompt}],
                                     tokenize=False, add_generation_prompt=True,
                                     enable_thinking=False)
    x = tok.encode(prefix, add_special_tokens=False)
    y = tok.encode(f"L{row.line}", add_special_tokens=False)+[tok.eos_token_id]
    return x,y,row.line,row.uid


def tokenize(tok, splits, limit):
    samples, excluded = {}, {}
    for s in ("train", "val"):
        pairs = [encode(tok,row) for row in splits[s]]
        samples[s] = [p for p in pairs if len(p[0])+8 <= limit and len(p[1]) <= 8]
        excluded[s] = [p[3] for p in pairs if len(p[0])+8 > limit or len(p[1]) > 8]
        if not samples[s]:
            raise ValueError(f"No usable {s} samples at length {limit}. Never truncate labels.")
    return samples, excluded
