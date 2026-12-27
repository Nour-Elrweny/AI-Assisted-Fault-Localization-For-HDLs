import json
from pathlib import Path
import unittest

from ranking.topk import candidates, metrics, ochiai, rank

ROOT = Path(__file__).parent
ITEMS = candidates((ROOT/"example.sv").read_text())
IDS = [s["id"] for s in ITEMS]
DATA = json.loads((ROOT/"example.json").read_text())
SPEC = ochiai(IDS, DATA["coverage"], DATA["failed"])


class RankingTests(unittest.TestCase):
    def test_spans(self):
        self.assertEqual([(x["first"], x["last"]) for x in ITEMS],
                         [(3,4),(6,6),(6,6),(7,7)])
        self.assertEqual(ITEMS[1]["text"], "if (en)")
        self.assertEqual(ITEMS[2]["text"], "y = tmp;")

    def test_case_and_comments(self):
        src = "module m; /* assign x=a; */ always_comb case(a) 0:b=1; default:b=0; endcase endmodule"
        self.assertEqual([s["text"] for s in candidates(src)], ["case(a)", "b=1;", "b=0;"])

    def test_invalid_source(self):
        for src in ("module m; endmodule", "module m; assign a=; endmodule", "`include \"a\""):
            with self.assertRaises(ValueError):
                candidates(src)

    def test_sbfl(self):
        self.assertAlmostEqual(SPEC["S1"], 2**-0.5)
        self.assertEqual(SPEC["S3"], 1)
        self.assertEqual(SPEC["S4"], 0)
        self.assertEqual(ochiai(["a","b"], {"a":[0],"b":[1]}, [1])["a"], 0)
        self.assertEqual([r["id"] for r in rank(ITEMS, spectrum=SPEC, k=8)],
                         ["S3","S1","S2","S4"])

    def test_bad_spectrum(self):
        for cov, failures in [({},[1]), ({"a":[0]},[1]), ({"a":[2]},[1]),
                              ({"a":[1]},[0]), ({"a":[1]},[1,0])]:
            with self.assertRaises(ValueError):
                ochiai(["a"], cov, failures)

    def test_hybrid(self):
        scores = dict.fromkeys(IDS, 0)
        scores["S4"] = 1
        rows = rank(ITEMS, model=scores, spectrum=SPEC, weight=.8, k=2)
        self.assertEqual([r["id"] for r in rows], ["S4","S3"])
        self.assertEqual(rows[0]["score"], .8)
        self.assertEqual(rank(ITEMS, model=scores, k=1)[0]["id"], "S4")

    def test_guards(self):
        for opts in [{}, dict(model={}), dict(model=dict(SPEC,S1=float("nan"))),
                     dict(spectrum=SPEC,k=0), dict(model=SPEC,spectrum=SPEC),
                     dict(model=SPEC,spectrum=SPEC,weight=1.5)]:
            with self.assertRaises(ValueError):
                rank(ITEMS, **opts)

    def test_metrics(self):
        result = metrics([(IDS, ["S2","S4"]), (IDS, ["S1"])])
        self.assertEqual(result, {"Top-1":.5,"Top-3":1,"Top-5":1,"MRR":.75,"EXAM":.375})
        with self.assertRaises(ValueError):
            metrics([(IDS, ["missing"])])

    def test_tiny_model(self):
        try:
            import torch
        except ImportError:
            self.skipTest("Optional adapter dependencies")
        from transformers import Qwen2Config, Qwen2ForCausalLM
        from ranking.scorer import score_lines
        class Tokenizer:
            eos_token_id = 2
            def apply_chat_template(self, *args, **kwargs):
                return "prefix"
            def encode(self, text, **kwargs):
                return [1, 5, 6] if text == "prefix" else [7, int(text[1:])+10]
        torch.manual_seed(42)
        model = Qwen2ForCausalLM(Qwen2Config(vocab_size=64, hidden_size=32,
            intermediate_size=64, num_hidden_layers=1, num_attention_heads=4,
            num_key_value_heads=2))
        scores = score_lines(model, Tokenizer(), "source", ITEMS, 64)
        self.assertEqual(scores["S2"], scores["S3"])
        self.assertEqual(max(scores.values()), 1)
        self.assertEqual(len(rank(ITEMS, model=scores)), 4)
        with self.assertRaises(ValueError):
            score_lines(model, Tokenizer(), "source", ITEMS, 8)
