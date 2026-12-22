# Top-K RTL statement ranking

Run from the MI repository root with Python 3.12. The first three commands need
no model or training data. The example uses hand-written evidence.

```sh
python -m pip install -r ranking/requirements.txt
python -m ranking.topk ranking/example.sv
python -m ranking.topk ranking/example.sv --evidence ranking/example.json --weight 0.4 -k 3
python -m unittest ranking.test_topk -v
```

Expected IDs are S3, S2, S1. S3 scores 0.96. These are synthetic checks.
Tests include a tiny random Qwen2 if adapter dependencies are installed.

## Connect your simulator

1. Run without flags on one preprocessed UTF-8 file. IDs follow syntax traversal.
   Use the same source for instrumentation and ranking. Regenerate the mapping
   after edits because IDs can shift. Line numbers are one-based and inclusive.
2. Map simulator coverage to these IDs. Copy example.json and remove model for
   pure Ochiai. Each coverage row contains one binary hit per test, ordered like
   failed (1 means fail). Exclude invalid tests in both places. Every ID needs a
   row. Do not duplicate line coverage across statements sharing a line.
3. Pass --evidence your.json. Ochiai is failed hits divided by the square root
   of total failures times total hits. Uncovered statements score zero. No
   failing evidence stops scoring. A model-only file needs just the model map
   with a score in [0,1] per ID. Hybrid requires an explicit --weight w and uses
   w * model + (1-w) * Ochiai. Scores are relative, not calibrated probabilities.
   Equal scores keep source order. At most k unique statements are returned.

## Optional MI adapter

Install adapters/requirements.txt as well. Use a trained local adapter with
spec.json and tokenizer from adapters/train.py. Base weights may download.

```sh
python -m ranking.topk ranking/example.sv --adapter runs/lora -k 3
python -m ranking.topk ranking/example.sv --adapter runs/qlora -k 3
```

Add coverage-only --evidence and --weight to combine signals. Both adapters
run on the original unquantized base for inference. The scorer reuses the
training prompt and computes the likelihood of each L<number> plus EOS.
It divides by the best candidate line likelihood and takes the maximum
over a statement span. Same-line statements share model evidence. Scoring
takes one forward pass per candidate line. Overlong inputs are rejected.

## Scope and evaluation

Supported syntax includes continuous assignments, procedural expression
statements, return statements, if and case headers. Declarations, event
controls, loop headers and individual case labels are outside this subset.
Backticks are rejected even in comments. No elaboration or simulation is run.

Call ranking.topk.metrics with pairs of full ranked ID lists and known faulty
ID lists. Call rank with k=None for full order. Use the first faulty rank r
for Top-K hits, reciprocal rank and EXAM (r / total candidates), averaged
over cases. Unknown targets raise an error. Report extraction misses separately.
Validate weights on held-out validation families before reporting test metrics.
