# MI | RTL line localization with LoRA and QLoRA

Run the two experiments independently on the same Qwen2.5-Coder-1.5B-Instruct
revision. No hosted inference, private API keys, dataset download or training
run is required for the local checks. Use Python 3.11 or 3.12.

## Start without a dataset

Run from the repository root. Use a virtual environment. The first command
only needs Python. The smoke checks use tiny randomly initialized Qwen2
weights and synthetic tokens. They check trainable parameters, actual updates
and saving. They do not measure localization accuracy.

```sh
python -m unittest discover -s adapters -v
python -m pip install -r adapters/requirements.txt
python adapters/smoke.py lora
python adapters/smoke.py qlora
```

Use --device cuda:0 to smoke-test a GPU. CPU NF4 support depends on
bitsandbytes and the host. Keep the Kaggle CUDA build of torch if installed.

## Audit first

```sh
python adapters/train.py audit /path/to/RTLLM.json
```

The report runs/audit/audit.json lists rejected design and mutant array
indices (zero-based) and reasons. The loader accepts the grouped designs
schema from the dataset branch. It requires observable_mutation and an exact
one-based buggy_line text match ignoring surrounding whitespace. Missing
fields, unsupported targets, conflicting labels, and normalized copies across
families are excluded. Malformed JSON or fewer than three usable families
stop the run. Rerunning audit replaces the audit report.

Family is the reference path two levels up, matching RTLLM's directory layout.
Review these groupings, semantic duplicates, inline answer hints and simulation
quality manually. A trace mismatch can occur even if the testbench reports a
pass. The report counts these separately. A matching label can still be wrong.
Keep evaluation data outside of prompt construction. Only the numbered source
enters the code-only prompt. Long examples are excluded whole, never cropped.

## Kaggle GPU pilot

Extract the copy in /kaggle/working, with adapters/ directly under it.
Attach RTLLM.json as a private input and enable internet for packages and model.
Use a clean session. Run this cell, then restart the kernel if necessary.

```python
%pip install -r adapters/requirements.txt
```

```python
from pathlib import Path
from huggingface_hub import model_info
import subprocess, sys, json
[data] = Path('/kaggle/input').rglob('RTLLM.json')
revision = model_info('Qwen/Qwen2.5-Coder-1.5B-Instruct').sha
def run(mode):
    subprocess.run([sys.executable, 'adapters/train.py', mode,
                    str(data), '--revision', revision], check=True)
run('audit')
```

After reviewing the audit, run in order. Each subprocess starts from fresh
base weights. NF4 double quantization is only used in the second run.

```python
run('lora')
run('qlora')
for mode in ['lora','qlora']:
    print(json.loads(Path(f'runs/{mode}/metrics.json').read_text()))
```

Save runs/ before ending the session. Each method writes an adapter, tokenizer,
audit, spec, validation predictions and metrics. Compare strict validation
Top-1, optimizer updates, training seconds and peak allocated CUDA memory.
The test families remain unused. The adapter predicts a single line, not a
ranked list. No production scores are included.

The default is one epoch, 2048 tokens, rank 16, alpha 32 and seed 42.
Use --length, --epochs and --seed identically for both. Use a new --output
directory for retries or changed inputs. Existing training directories are
protected from overwriting. Check spec.json for post-tokenization exclusions
and dataset hash. The comparison guard rejects mismatched inputs. Final
experiments should also pin the environment and review the family split.
## V1 Kaggle experiment

Import [V1_LoRA_Complete.ipynb](V1_LoRA_Complete.ipynb) into a private GPU notebook with Internet enabled.
Add a Hugging Face write token as the Kaggle secret `HF_TOKEN` and grant the notebook access.
It must be able to create and update a private dataset in your personal namespace.
The notebook prints a link to `mi-v1-lora-results` after checking its visibility.

Run All with `MODE = "full"`. The screen repeats 28 trials to regenerate raw predictions.
Study runs 154 family-held-out trials and 66 additional training-seed trials.
The first seed counts toward the three-seed comparison. Strict family-macro MRR selects the
adapter, with Top-3, parameter count and name breaking ties. The final pair compares the frozen
model and the selected adapter on 18 held-out strict RISC-V cases. The final adapter uses all
128 strict development examples. Other modes are `screen`, `study`, and a tiny local `check`.

Use one session at a time. After a disconnect, repeat Run All on the same GPU type,
software versions, dataset and settings. Each successful remote trial upload is reusable.
The interrupted trial can repeat. Writes retry and then stop on failure. Each completed
stage has a results.zip in its own dataset folder. The final folder contains the adapter.
These are source-line metrics. The validation cohorts overlap. Keep checkpoint access private.
