"""Statement localization for a single preprocessed RTL file."""
import math
from pathlib import Path
from numbers import Real

import pyslang


def candidates(source):
    if "`" in source:
        raise ValueError("Preprocess directives and macros first")
    tree = pyslang.SyntaxTree.fromText(source)
    if any(d.isError() for d in tree.diagnostics):
        raise ValueError("RTL syntax error")
    raw = source.encode()
    result = []

    def visit(node):
        if not isinstance(node, pyslang.SyntaxNode):
            return
        kind = node.kind.name
        span = node.sourceRange
        if kind in ("ConditionalStatement", "CaseStatement"):
            end = node.closeParen.range.end.offset
        elif kind in ("ExpressionStatement", "ContinuousAssign", "ReturnStatement"):
            end = span.end.offset
        else:
            return
        start = span.start.offset
        first = raw.count(b"\n", 0, start) + 1
        last = raw.count(b"\n", 0, end - 1) + 1
        result.append(dict(id=f"S{len(result)+1}", kind=kind, first=first,
                           last=last, text=raw[start:end].decode()))

    tree.root.visit(visit)
    if not result:
        raise ValueError("No supported statements")
    return result


def ochiai(ids, coverage, failed):
    if not isinstance(coverage, dict) or set(coverage) != set(ids):
        raise ValueError("Coverage must match candidate IDs exactly")
    def binary(v):
        return isinstance(v, list) and all(type(x) in (int, bool) and x in (0, 1) for x in v)
    if not binary(failed) or not any(failed):
        raise ValueError("Expected binary failure vector with at least one failure")
    scores = {}
    for key in ids:
        row = coverage[key]
        if not binary(row) or len(row) != len(failed):
            raise ValueError(f"Bad coverage row for {key}")
        hits = sum(x*y for x, y in zip(row, failed))
        scores[key] = hits/math.sqrt(sum(row)*sum(failed)) if hits else 0.0
    if not any(scores.values()):
        raise ValueError("No candidate covered in any failing test")
    return scores


def rank(items, *, spectrum=None, model=None, weight=None, k=None):
    ids = {s["id"] for s in items}
    if not ids or len(ids) != len(items):
        raise ValueError("Missing or duplicate candidates")
    if k is not None and (type(k) is not int or k < 1):
        raise ValueError("k must be positive")
    def valid(x):
        return isinstance(x, Real) and not isinstance(x, bool) and 0 <= x <= 1
    for scores in (spectrum, model):
        if scores is not None and (not isinstance(scores, dict) or set(scores) != ids
                                   or not all(valid(x) for x in scores.values())):
            raise ValueError("Supply one finite score in [0,1] per candidate")
    if spectrum is None and model is None:
        raise ValueError("No ranking evidence")
    if model is not None and spectrum is not None:
        if not valid(weight):
            raise ValueError("Specify a model weight in [0,1] for hybrid scoring")
    elif weight is not None:
        raise ValueError("Weight only applies to hybrid scoring")
    else:
        weight = float(model is not None)
    rows = []
    for item in items:
        key = item["id"]
        a, b = (spectrum or {}).get(key), (model or {}).get(key)
        score = (1-weight)*(a or 0) + weight*(b or 0)
        rows.append(dict(item, ochiai=a, model=b, score=score))
    rows.sort(key=lambda r: -r["score"])  # stable source order for ties
    return [dict(r, rank=i) for i, r in enumerate(rows[:k], 1)]


def metrics(cases, ks=(1, 3, 5)):
    """Each case contains ALL ordered candidate IDs and ground-truth IDs."""
    values = []
    for ordered, faults in cases:
        if not faults or not set(faults) <= set(ordered) or len(set(ordered)) != len(ordered):
            raise ValueError("Expected unique ranking and known faulty IDs")
        pos = min(ordered.index(x)+1 for x in faults)
        values.append(dict(MRR=1/pos, EXAM=pos/len(ordered),
                           **{f"Top-{k}": int(pos <= k) for k in ks}))
    if not values:
        raise ValueError("No evaluation cases")
    return {key: sum(v[key] for v in values)/len(values) for key in values[0]}


def main():
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rtl", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--weight", type=float)
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args()
    source = args.rtl.read_text(encoding="utf-8-sig")
    items = candidates(source)
    if not args.evidence and not args.adapter:
        print(json.dumps(items, indent=2))
        return
    data = json.loads(args.evidence.read_text(encoding="utf-8-sig")) if args.evidence else {}
    if not isinstance(data, dict) or set(data)-{"coverage","failed","model"}:
        parser.error("Unexpected evidence format")
    spec = None
    if "coverage" in data or "failed" in data:
        spec = ochiai([s["id"] for s in items], data.get("coverage"), data.get("failed"))
    model = data.get("model")
    if args.adapter:
        if model is not None:
            parser.error("Choose adapter or supplied scores")
        from .scorer import score_adapter
        model = score_adapter(args.adapter, source, items)
    print(json.dumps(rank(items, spectrum=spec, model=model,
                          weight=args.weight, k=args.k), indent=2))


if __name__ == "__main__":
    main()
