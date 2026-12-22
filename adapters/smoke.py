"""Tiny random Qwen2, synthetic tokens, no network or dataset required."""
import argparse
import tempfile
from pathlib import Path

from train import fit, load_adapter


def smoke(mode, device_name):
    import torch
    from transformers import Qwen2Config, Qwen2ForCausalLM

    torch.set_num_threads(2)
    torch.manual_seed(42)
    device = torch.device(device_name)
    dtype = torch.float32 if device.type == "cpu" else torch.float16
    config = Qwen2Config(vocab_size=128, hidden_size=64, intermediate_size=128,
                         num_hidden_layers=1, num_attention_heads=4,
                         num_key_value_heads=2, max_position_embeddings=128,
                         bos_token_id=1, eos_token_id=2)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)/"base"
        Qwen2ForCausalLM(config).save_pretrained(base)
        model = load_adapter(mode, str(base), "main", device, dtype, 42)
        params = {k: p for k,p in model.named_parameters() if p.requires_grad}
        before = {k: p.detach().clone() for k,p in params.items()}
        rows = [([1, 10, 11, 12], [20, 21, 2], 1, "fixture")]*3
        steps = fit(model, rows, device, dtype, 1, 42)
        if not any(not torch.equal(before[k], p) for k,p in params.items()):
            raise AssertionError("No adapter parameter changed")
        model.save_pretrained(Path(tmp)/"adapter")
        if not (Path(tmp)/"adapter"/"adapter_model.safetensors").is_file():
            raise AssertionError("Adapter not saved")
        print(mode, device, "updates", steps, "PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["lora", "qlora"])
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda:0"])
    args = parser.parse_args()
    smoke(args.mode, args.device)
