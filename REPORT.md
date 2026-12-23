# LoRA learning rate experiment

Model: Qwen2.5-Coder-1.5B-Instruct, LoRA (rank 16, 0.28% of parameters trained).
Data: 331 usable examples (train 276, validation 24, test 31), split by design family.
Training: 3 epochs, seed 42, max length 2048, RTX 3050 (8 GB).

| Learning rate | Validation top-1 |
|---|---|
| 5e-5 | 10/13 (77%) |
| 1e-4 | 9/13 (69%) |
| 2e-4 | 9/13 (69%) |
| 5e-4 | 4/13 (31%) |

Selected: 5e-5 (preliminary).

Limitations:
- Only 13 of 24 validation examples fit the length limit, all from one design family (shifter).
- 5e-5 beats 1e-4 and 2e-4 by one example only.
- The test set has not been used. The base model was not evaluated on the same examples.
- The model predicts a single line, not a ranked list.

Code is based on the adapters in the MI branch
