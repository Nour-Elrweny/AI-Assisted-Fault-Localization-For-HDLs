import unittest
from data import prepare, split_rows, encode, tokenize


def mutant(code="a\nb", line="line 2: b", **kw):
    return dict(code=code, buggy_line=line, status="observable_mutation", **kw)


def design(group, *rows):
    return {"reference":{"path":f"RTL/{group}/module/top.v"}, "mutants":list(rows)}


class FakeTokenizer:
    eos_token_id = 2

    def apply_chat_template(self, messages, **kw):
        return messages[0]["content"]

    def encode(self, text, **kw):
        return list(text)


class GuardTests(unittest.TestCase):
    def test_bad_records_do_not_break_clean_neighbor(self):
        rows, report = prepare({"designs":[None, design("a", None, {}, mutant(None),
            mutant(line="line 1: b"), mutant(line="line 0: a"), mutant())]})
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(report["rejected"]), 6)

    def test_conflict_discards_entire_bucket(self):
        rows, report = prepare({"designs":[design("a", mutant(), mutant(line="line 1: a"))]})
        self.assertFalse(rows)
        self.assertEqual(report["skip_counts"], {"conflicting_labels":2})

    def test_across_families(self):
        rows, _ = prepare({"designs":[design("A", mutant()), design("B", mutant("a\r\nb "))]})
        self.assertEqual(rows, [])

    def test_duplicate_and_timeout(self):
        rows, audit = prepare({"designs":[design("A", mutant(), mutant(), {"status":"timeout"})]})
        self.assertEqual(len(rows), 1)
        self.assertEqual(audit["skip_counts"], {"duplicate":1, "timeout":1})

    def test_no_family_leakage(self):
        designs = [design(str(i), mutant(f"{i}\nb"), mutant(f"{i+10}\nb")) for i in range(6)]
        rows, _ = prepare({"designs": designs})
        splits = split_rows(rows)
        self.assertEqual(splits, split_rows(prepare({"designs":designs[::-1]})[0]))
        self.assertEqual(sum(len({r.family for r in s}) for s in splits.values()), 6)

    def test_source_only_and_no_truncation(self):
        rows, _ = prepare({"designs":[design("x", mutant(mismatches="SECRET"))]})
        x,y,_,_ = encode(FakeTokenizer(),rows[0])
        self.assertNotIn("SECRET","".join(x))
        self.assertEqual(y,["L","2",2])
        with self.assertRaises(ValueError):
            tokenize(FakeTokenizer(), {"train":rows, "val":rows}, 10)

    def test_reject_empty_corpus(self):
        with self.assertRaises(ValueError):
            split_rows([])
        with self.assertRaises(ValueError):
            prepare([])


if __name__ == "__main__":
    unittest.main()
