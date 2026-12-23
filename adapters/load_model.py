"""Load a Qwen2.5 or Qwen3 model, print its configuration and try one prompt."""
import argparse

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

parser = argparse.ArgumentParser()
parser.add_argument("--model", default="Qwen/Qwen3-1.7B")
parser.add_argument("--four-bit", action="store_true", help="needs a CUDA GPU")
args = parser.parse_args()

gpu = torch.cuda.is_available()
dtype = torch.float32
if gpu:
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16

options = dict(dtype=dtype, device_map={"": "cuda:0" if gpu else "cpu"})
if args.four_bit:
    options["quantization_config"] = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=dtype)

tok = AutoTokenizer.from_pretrained(args.model)
model = AutoModelForCausalLM.from_pretrained(args.model, **options)
model.eval()

c = model.config
print("model:", args.model, "| type:", c.model_type, "| device:", model.device, "| dtype:", dtype)
print("layers:", c.num_hidden_layers, "| hidden:", c.hidden_size, "| heads:", c.num_attention_heads,
      "| max context:", c.max_position_embeddings)
print("parameters (M):", round(sum(p.numel() for p in model.parameters()) / 1e6))
print("memory (GiB):", round(model.get_memory_footprint() / 2**30, 2))

code = "1 | module and_gate(input a, input b, output y);\n2 |   assign y = a | b;\n3 | endmodule"
messages = [{"role": "user", "content": "Find the single faulty Verilog line. Reply only L<number>.\n" + code}]
text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True,
                               enable_thinking=False)
inputs = tok(text, return_tensors="pt", add_special_tokens=False).to(model.device)
with torch.inference_mode():
    out = model.generate(**inputs, max_new_tokens=16, do_sample=False,
                         pad_token_id=tok.eos_token_id)
print("answer:", tok.decode(out[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True))
