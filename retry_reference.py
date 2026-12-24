#!/usr/bin/env python3
"""Retry only reference_unavailable mutants listed in later.json using QuestaSim.

Python 3.9+, standard library only. Run from the directory containing
later.json and RTLLM/. Edited RTL and new_testbench_enhanced.v are loaded
from disk. The original JSON is backed up once and updated atomically.
"""

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath

RUNNER_VERSION = 1
MODULE_RE = re.compile(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)")
ERROR_RE = re.compile(r"^\s*#?\s*\*\*\s*(?:Error|Fatal):.*", re.I)
WATCHDOG_RE = re.compile(r"(?:\[Watchdog\].*Timeout|watchdog\s+timeout|timeout\s+triggered)", re.I)
ITERATION_RE = re.compile(r"iteration\s+limit.*(?:reached|exceeded)|(?:reached|exceeded).*iteration\s+limit", re.I)
PASS_RE = re.compile(r"\b(?:your\s+design|test(?:bench)?)\s+passed\b", re.I)
FAIL_RE = re.compile(r"\b(?:your\s+design|test(?:bench)?)\s+failed\b|\bfailed\s+at\b|^\s*#?\s*=+\s*(?:error|failed)\b", re.I)
COUNT_RE = re.compile(r"test completed with\s+(\d+)(?:\s*/\s*\d+)?\s+(?:failures?|errors?)", re.I)
MEM_RE = re.compile(r'\$(?:readmemh|readmemb)\s*\(\s*"([^"]+)"', re.I)
INCLUDE_RE = re.compile(r'`include\s+"([^"]+)"')
RESULT_KEYS = {
    "status", "testbench_status", "error_message", "mismatches",
    "mismatch_count", "mismatch_event_count", "details_truncated",
    "mismatches_truncated", "note", "comparison", "comparison_status",
    "observable_mismatch", "affected_outputs", "affected_outputs_complete",
    "trace_status", "trace_error", "simulation_status", "error_type",
}


def say(message):
    print(message, flush=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def object_digest(obj):
    return digest(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def io_path(path):
    """Allow long local Windows paths when reading the source tree."""
    path = Path(path)
    if os.name == "nt":
        s = str(path.absolute())
        if len(s) >= 240 and not s.startswith("\\\\?\\"):
            return Path("\\\\?\\UNC\\" + s[2:] if s.startswith("\\\\") else "\\\\?\\" + s)
    return path


def read_bytes(path):
    return io_path(path).read_bytes()


def is_file(path):
    return io_path(path).is_file()


def decode(data):
    return data.decode("utf-8-sig")


def strip_comments(text):
    return re.sub(r"/\*.*?\*/|//[^\r\n]*", "", text, flags=re.S)


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(name, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.3 * (attempt + 1))
    finally:
        Path(name).unlink(missing_ok=True)


def atomic_json(path, obj):
    atomic_bytes(path, (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


class Report:
    def __init__(self, path):
        self.path = path
        original = path.read_bytes()
        self.last_hash = digest(original)
        self.data = json.loads(decode(original))
        self.backup = path.with_name(path.name + ".before_reference_retry.bak")
        if not isinstance(self.data, dict) or not isinstance(self.data.get("designs"), list):
            raise ValueError("Expected later.json to contain a top-level designs array.")

    def save(self):
        old = self.path.read_bytes()
        if digest(old) != self.last_hash:
            raise RuntimeError(f"{self.path} changed outside this process. Stop to avoid overwriting another edit.")
        # The backup is itself atomic, so an interruption cannot leave a
        # partially written backup. Subsequent runs retain the first backup.
        if not self.backup.exists():
            atomic_bytes(self.backup, old)
        new = (json.dumps(self.data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        atomic_bytes(self.path, new)
        self.last_hash = digest(new)


def relative_rtl(entry):
    path = entry.get("path")
    if not isinstance(path, str):
        raise ValueError("Every reference and mutant needs a path.")
    # JSON paths use a stable RTLLM/ prefix, regardless of the actual local root.
    raw = path.replace("\\", "/")
    parts = raw.split("/")
    if (len(parts) < 3 or parts[0].casefold() != "rtllm"
            or any(p in ("", ".", "..") or ":" in p for p in parts)
            or not parts[-1].lower().endswith((".v", ".sv"))):
        raise ValueError(f"Unexpected RTL path: {path}")
    return PurePosixPath(*parts[1:])


def project_file(root, entry):
    rel = relative_rtl(entry)
    return root.joinpath(*rel.parts)


def validate_groups(report, root, selected):
    seen = set()
    groups = []
    for group in report.data["designs"]:
        if not isinstance(group, dict) or not isinstance(group.get("reference"), dict) or not isinstance(group.get("mutants"), list):
            raise ValueError("Each design must contain a reference object and a mutants array.")
        ref = group["reference"]
        rel = relative_rtl(ref)
        name = rel.parent.name
        if selected and name.casefold() not in selected and str(rel.parent).casefold() not in selected:
            continue
        for entry in [ref, *group["mutants"]]:
            if not isinstance(entry, dict):
                raise ValueError(f"{name}: invalid mutant entry")
            p = relative_rtl(entry)
            if str(p).casefold() in seen:
                raise ValueError(f"Duplicate RTL path in selected entries: {entry['path']}")
            seen.add(str(p).casefold())
            if p.parent != rel.parent and rel.parent not in p.parents:
                raise ValueError(f"Mutant path is outside its reference folder: {entry['path']}")
        groups.append((name, project_file(root, ref), group))
    if selected:
        matched = {n.casefold() for n, _, _ in groups} | {
            str(relative_rtl(g["reference"]).parent).casefold() for _, _, g in groups
        }
        missing = selected - matched
        if missing:
            raise ValueError("Design filter not found in later.json: " + ", ".join(sorted(missing)))
    return groups


def file_token(entry):
    return digest(entry["path"].replace("\\", "/").casefold().encode())[:14]


def run_paths(output, name, ref, entry, original):
    # Short paths are helpful for deep Windows mutation directories.
    folder = output / (re.sub(r"[^A-Za-z0-9_-]", "_", name)[:40] + "_" + file_token(ref)[:8])
    stem = "reference" if original else "mut_" + file_token(entry)
    return folder / (stem + ".log"), folder / (stem + ".csv")


def collect_inputs(rtl_path, tb_path, rtl_data, tb_data, design_dir, root):
    """Stage literal .v includes/readmem dependencies for an isolated work library."""
    staged = {"dut" + rtl_path.suffix.lower(): rtl_data,
              "tb" + tb_path.suffix.lower(): tb_data}
    root = root.resolve()
    design_rel = design_dir.resolve().relative_to(root)
    mirror = PurePosixPath("RTLLM", *design_rel.parts)
    files = {}
    absolute_inputs = {}
    visited = set()

    def local_source(name, origin, is_memory):
        p = Path(name.replace("\\", "/"))
        if p.is_absolute():
            if not is_file(p):
                raise FileNotFoundError(f"Input not found: {name}")
            return p
        bases = [design_dir, origin.parent] if is_memory else [origin.parent, design_dir]
        candidates = [(base / p).resolve() for base in bases]
        for c in candidates:
            if is_file(c):
                return c
        # This accommodates old paths such as ../../../tri_gen.txt.
        fallback = [design_dir / p.name, root / p.name]
        for c in fallback:
            if is_file(c):
                return c
        if is_memory:
            matches = [
                c for c in design_dir.rglob(p.name)
                if is_file(c) and not any(x.casefold() in ("mantra", "buggy_versions")
                                          for x in c.relative_to(design_dir).parts[:-1])
            ]
            if len(matches) == 1:
                return matches[0]
        raise FileNotFoundError(f"Could not locate simulation input {name}")

    def destination(base, name):
        pp = PurePosixPath(name.replace("\\", "/"))
        stack = list(base.parts)
        for part in pp.parts:
            if part == "..":
                if not stack:
                    raise ValueError(f"Input path escapes temporary simulation tree: {name}")
                stack.pop()
            elif part not in ("", "."):
                if ":" in part or part == "/":
                    raise ValueError(f"Unsupported input path: {name}")
                stack.append(part)
        return PurePosixPath(*stack).as_posix()

    def install(dest, data):
        if dest in files and files[dest] != data:
            raise ValueError(f"Conflicting simulation inputs for {dest}")
        files[dest] = data

    def scan(origin, data, include_base):
        key = (str(origin), str(include_base))
        if key in visited:
            return
        visited.add(key)
        text = strip_comments(decode(data))
        for name in MEM_RE.findall(text):
            actual = local_source(name, origin, True)
            blob = read_bytes(actual)
            if Path(name.replace("\\", "/")).is_absolute():
                absolute_inputs[str(actual)] = digest(blob)
            else:
                install(destination(mirror, name), blob)
        for name in INCLUDE_RE.findall(text):
            actual = local_source(name, origin, False)
            blob = read_bytes(actual)
            if Path(name.replace("\\", "/")).is_absolute():
                absolute_inputs[str(actual)] = digest(blob)
                scan(actual, blob, include_base)
            else:
                dest = destination(include_base, name)
                install(dest, blob)
                scan(actual, blob, PurePosixPath(dest).parent)

    for name, blob in staged.items():
        install((mirror / name).as_posix(), blob)
    scan(rtl_path, rtl_data, mirror)
    scan(tb_path, tb_data, mirror)
    return mirror, files, absolute_inputs


def terminate(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)


def run_tool(exe, arguments, cwd, timeout, transcript):
    with transcript.open("ab", buffering=0) as log:
        log.write(("\n>>> " + subprocess.list2cmdline([str(exe), *arguments]) + "\n").encode())
        process = subprocess.Popen([str(exe), *arguments], cwd=str(cwd),
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   **({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                                      if os.name == "nt" else {"start_new_session": True}))
        try:
            return process.wait(timeout=timeout), False
        except subprocess.TimeoutExpired:
            terminate(process)
            log.write(f"\nTool exceeded {timeout} seconds.\n".encode())
            return None, True
        except BaseException:
            terminate(process)
            raise


def transcript_flags(path):
    flags = {"error": None, "watchdog": None, "iteration": None}
    passed = failed = False
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            # Only interpret the most recent tool's diagnostics. A compiler
            # warning quoting a testbench display must not count as a test.
            if line.startswith(">>> "):
                flags = {"error": None, "watchdog": None, "iteration": None}
                passed = failed = False
                continue
            for key, pattern in (("error", ERROR_RE), ("watchdog", WATCHDOG_RE), ("iteration", ITERATION_RE)):
                if flags[key] is None and pattern.search(line):
                    flags[key] = line.strip()[:2000]
            failed |= bool(FAIL_RE.search(line))
            passed |= bool(PASS_RE.search(line))
            match = COUNT_RE.search(line)
            if match:
                failed |= int(match.group(1)) > 0
                passed |= int(match.group(1)) == 0
    flags["test"] = "failed" if failed else "passed" if passed else "inconclusive"
    return flags


def simulate(rtl_path, tb_path, staged, top, log, trace, tools, args):
    mirror, files, _ = staged
    log.parent.mkdir(parents=True, exist_ok=True)
    trace.unlink(missing_ok=True)
    log.write_text(f"RTL: {rtl_path}\nTestbench: {tb_path}\nSeed: {args.seed}\n", encoding="utf-8")
    stage = "setup"
    try:
        with tempfile.TemporaryDirectory(prefix="rtl-rerun-") as temp:
            run = Path(temp)
            for name, blob in files.items():
                p = run.joinpath(*PurePosixPath(name).parts)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(blob)
            cwd = run.joinpath(*mirror.parts)
            # Source filenames are short. The working directory mirrors the repo,
            # so relative memory paths resolve the same way as in a normal run.
            rtl_name = "dut" + rtl_path.suffix.lower()
            tb_name = "tb" + tb_path.suffix.lower()
            stage = "compile"
            result = None
            try:
                for command, arguments in (("vlib", ["work"]),
                                           ("vlog", ["-sv", "-work", "work", rtl_name, tb_name])):
                    rc, timeout = run_tool(tools[command], arguments, cwd, args.compile_timeout, log)
                    flags = transcript_flags(log)
                    if timeout or rc != 0 or flags["error"]:
                        result = ("compile_timeout" if timeout else "compile_error",
                                  None, f"{command} exceeded {args.compile_timeout}s" if timeout
                                  else flags["error"] or f"{command} exit code {rc}")
                        break
                if result is None:
                    stage = "simulation"
                    rc, timeout = run_tool(
                        tools["vsim"],
                        ["-c", "-sv_seed", str(args.seed), "-lib", "work", top,
                         "-do", "onerror {quit -code 1 -f}; run -all; quit -f"],
                        cwd, args.simulation_timeout, log)
                    flags = transcript_flags(log)
                    if timeout:
                        result = ("timeout", None, f"vsim exceeded {args.simulation_timeout}s (wall clock)")
                    elif flags["watchdog"]:
                        result = ("watchdog_timeout", None, flags["watchdog"])
                    elif flags["iteration"]:
                        result = ("simulation_error", None, flags["iteration"])
                    elif rc != 0 or flags["error"]:
                        result = ("simulation_error", None, flags["error"] or f"vsim exit code {rc}")
                    else:
                        result = ("completed", flags["test"], None)
            finally:
                generated = cwd / "output.txt"
                if generated.is_file():
                    shutil.copy2(generated, trace)
            return result
    except (OSError, ValueError, RuntimeError) as exc:
        with log.open("a", encoding="utf-8") as f:
            f.write(f"\n{type(exc).__name__}: {exc}\n")
        return {"setup": "setup_error", "compile": "compile_error",
                "simulation": "simulation_error"}[stage], None, str(exc)


def trace_rows(path, deadline):
    """Read sampled outputs, allowing the logger's trailing comma."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)

        def clean(row):
            row = [v.strip() for v in row]
            if row and not row[-1]:
                row.pop()
            return row

        header = clean(next(reader, []))
        if (len(header) < 2 or header[0].casefold() != "time"
                or any(not item for item in header)
                or len(set(header)) != len(header)):
            raise ValueError("Invalid trace header")
        yield header[1:]
        previous = None
        for raw in reader:
            if time.monotonic() > deadline:
                raise TimeoutError("Trace comparison time limit exceeded")
            if not raw or not any(v.strip() for v in raw):
                continue
            values = clean(raw)
            if len(values) != len(header) or any(not v for v in values):
                raise ValueError(f"Malformed trace row {reader.line_num}")
            try:
                stamp = Decimal(values[0])
            except InvalidOperation as exc:
                raise ValueError(f"Invalid timestamp: {values[0]}") from exc
            if not stamp.is_finite() or (previous is not None and stamp <= previous):
                raise ValueError(f"Duplicate or non-increasing timestamp: {values[0]}")
            previous = stamp
            yield stamp, values[0], values[1:]
        if previous is None:
            raise ValueError("Trace contains no samples")


def validate_trace(path, seconds):
    if not path.is_file():
        return "output.txt was not generated."
    try:
        for _ in trace_rows(path, time.monotonic() + seconds):
            pass
    except (ValueError, OSError, TimeoutError, csv.Error) as exc:
        return str(exc)
    return None


def compare(reference, mutant, limit, seconds):
    """Compare by timestamp and compress consecutive equal-value mismatches.

    Count every differing signal/sample, including missing timestamps.
    Retain only the first limit events, preserving the cleaned JSON schema.
    """
    deadline = time.monotonic() + seconds
    a, b = trace_rows(reference, deadline), trace_rows(mutant, deadline)
    count = event_count = 0
    details = []
    active = {}

    def record(stamp, signal_name, expected, actual):
        nonlocal count, event_count
        count += 1
        pair = (expected.casefold(), actual.casefold())
        previous = active.get(signal_name)
        if previous and previous[0] == pair:
            if previous[1] is not None:
                previous[1]["end_time"] = stamp
            return
        event_count += 1
        event = None
        if len(details) < limit:
            event = {"start_time": stamp, "end_time": stamp, "signal": signal_name,
                     "expected": expected, "actual": actual}
            details.append(event)
        active[signal_name] = (pair, event)

    try:
        signals = next(a)
        if signals != next(b):
            raise ValueError("Reference and mutant output columns differ.")
        left, right = next(a, None), next(b, None)
        while left is not None or right is not None:
            if time.monotonic() > deadline:
                raise TimeoutError("Trace comparison time limit exceeded.")
            if right is None or (left is not None and left[0] < right[0]):
                for name in signals:
                    active.pop(name, None)
                record(left[1], "$sample", "present", "missing")
                left = next(a, None)
            elif left is None or right[0] < left[0]:
                for name in signals:
                    active.pop(name, None)
                record(right[1], "$sample", "missing", "present")
                right = next(b, None)
            else:
                active.pop("$sample", None)
                for name, x, y in zip(signals, left[2], right[2]):
                    if x.casefold() != y.casefold():
                        record(left[1], name, x, y)
                    else:
                        active.pop(name, None)
                left, right = next(a, None), next(b, None)
    finally:
        a.close()
        b.close()
    return count, event_count, details


def clean_diagnostic(message):
    if not message:
        return None
    # Keep portable diagnostics. Full machine-specific reports are in the log.
    text = str(message).replace("\\", "/")
    if re.search(r"(?i)\b[A-Z]:/|(?<![\w/])//[^\s]|(?<![\w/])/(?:[^\s/]+/)+[^\s]*", text):
        return "See the local simulation log for the diagnostic."
    return text[:2000]


def classify(execution, trace, original, ref_trace, args):
    status, test, message = execution
    result = {}
    if test:
        result["testbench_status"] = test
    if status != "completed":
        result["status"] = status
    elif original and test != "passed":
        result["status"] = "reference_test_failed"
        message = ("Original testbench reported failure; reference is not trusted."
                   if test == "failed" else "No explicit passing result; reference is not trusted.")
    else:
        error = validate_trace(trace, args.comparison_timeout)
        if error:
            result["status"] = "reference_trace_unavailable" if original else "trace_unavailable"
            message = error
        elif original:
            result["status"] = "reference_design"
        else:
            try:
                count, events, details = compare(ref_trace, trace, args.max_mismatch_details,
                                                 args.comparison_timeout)
                if count:
                    result["status"] = "observable_mutation"
                    result["mismatches"] = details
                    if events > len(details):
                        result["details_truncated"] = True
                        result["mismatch_event_count"] = events
                elif test == "failed":
                    result["status"] = "testbench_failure"
                    message = "Testbench reported failure despite identical recorded outputs."
                else:
                    result["status"] = "undetected_mutation"
            except (OSError, ValueError, TimeoutError, csv.Error) as exc:
                say(f"Comparison failed: {exc}")
                result["status"] = "comparison_error"
                message = str(exc)
    if message:
        result["error_message"] = clean_diagnostic(message)
    # Preserve the normal field order of the compact dataset.
    return {"status": result.pop("status"), **result}


def update_entry(entry, result, code=None):
    # Keep path, buggy_line, optional variant and all other dataset metadata.
    for key in RESULT_KEYS:
        entry.pop(key, None)
    if code is not None:
        entry["code"] = code
    entry.update(result)


def signature(staged, args, baseline=None):
    _, files, external = staged
    return object_digest({
        "runner": RUNNER_VERSION,
        "inputs": {p: digest(b) for p, b in sorted(files.items())},
        "external_inputs": external,
        "seed": args.seed, "simulation_timeout": args.simulation_timeout,
        "compile_timeout": args.compile_timeout, "comparison_timeout": args.comparison_timeout,
        "detail_limit": args.max_mismatch_details,
        "reference": baseline,
    })


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def cached(record, sig, entry, trace=None):
    if not record or record.get("signature") != sig or record.get("entry") != object_digest(entry):
        return False
    if trace is not None:
        try:
            return record.get("trace") == file_hash(trace)
        except OSError:
            return False
    return True


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("Must be a positive integer.")
    return n


def load_state(path, identity):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if data.get("identity") == identity and isinstance(data.get("records"), dict):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return {"identity": identity, "records": {}}


def resolve_tools(bin_dir):
    tools = {}
    for name in ("vlib", "vlog", "vsim"):
        if bin_dir is None:
            tools[name] = shutil.which(name)
        else:
            tools[name] = next((str(p.resolve()) for p in
                                (bin_dir / (name + ".exe"), bin_dir / name) if p.is_file()), None)
    if not all(tools.values()):
        missing = ", ".join(k for k, v in tools.items() if not v)
        raise ValueError(f"Questa executable(s) not found: {missing}. Add Questa to PATH or use --questa-bin.")
    return tools


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, default=Path("later.json"))
    parser.add_argument("--root", type=Path, default=Path("RTLLM"), help="RTLLM directory (or its parent).")
    parser.add_argument("--tb-name", default="new_testbench_enhanced.v", help="Corrected testbench filename in every design folder.")
    parser.add_argument("--design", nargs="+", help="Run only these design names, e.g. --design traffic_light instr_reg")
    parser.add_argument("--output", type=Path, help="Local logs, traces and resume state (default: later_rerun_results).")
    parser.add_argument("--questa-bin", type=Path, help="Questa win64/bin directory if tools are not on PATH.")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--compile-timeout", type=positive, default=120)
    parser.add_argument("--simulation-timeout", type=positive, default=120)
    parser.add_argument("--comparison-timeout", type=positive, default=120)
    parser.add_argument("--max-mismatch-details", type=positive, default=30)
    parser.add_argument("--force", action="store_true", help="Ignore cached results and rerun selected designs.")
    parser.add_argument("--dry-run", action="store_true", help="List selected cases and missing RTL/TB files. No writes or simulations.")
    args = parser.parse_args()

    root = args.root.resolve()
    if (root / "RTLLM").is_dir() and not (root / "Arithmetic").is_dir():
        root = root / "RTLLM"
    if not root.is_dir():
        parser.error(f"RTLLM directory not found: {root}")
    if Path(args.tb_name).name != args.tb_name or args.tb_name in ("", ".", ".."):
        parser.error("--tb-name must be a filename in each design folder.")
    target = args.json.resolve()
    output = (args.output or target.parent / (target.stem + "_rerun_results")).resolve()
    state_path = output / "resume_state.json"
    if target == state_path:
        parser.error("JSON and resume-state paths must be different.")

    report = Report(target)
    selected = {s.replace("\\", "/").casefold() for s in (args.design or [])}
    groups = validate_groups(report, root, selected)
    # Filter the work list only. The original report keeps every record.
    pending_groups = []
    for name, path, group in groups:
        pending = [m for m in group["mutants"] if m.get("status") == "reference_unavailable"]
        if pending:
            pending_groups.append((name, path, dict(group, mutants=pending)))
    groups = pending_groups
    if not groups:
        say("No reference_unavailable mutants found. Nothing changed.")
        return 0
    total_mutants = sum(len(g["mutants"]) for _, _, g in groups)
    say(f"Selected {len(groups)} reference(s), {total_mutants} mutant(s) from {target.name}")
    if args.dry_run:
        missing_count = 0
        for name, ref_path, group in groups:
            tb = ref_path.parent / args.tb_name
            missing = [p for p in (ref_path, tb, *(project_file(root, e) for e in group["mutants"]))
                       if not is_file(p)]
            say(f"  {name}: {len(group['mutants'])} mutant(s), {'READY' if not missing else 'MISSING FILES'}")
            for p in missing:
                say(f"    Missing: {p}")
            missing_count += len(missing)
        say(f"Dry run finished. {missing_count} missing file(s). No changes made.")
        return 1 if missing_count else 0

    tools = resolve_tools(args.questa_bin)
    identity = {"target": str(target), "root": str(root), "runner": RUNNER_VERSION,
                "tools": {k: str(v) for k, v in tools.items()}}
    state = load_state(state_path, identity)
    records = state["records"]
    stats = Counter()
    done = 0
    for gi, (name, ref_path, group) in enumerate(groups, 1):
        ref_entry = group["reference"]
        mutants = group["mutants"]
        tb = ref_path.parent / args.tb_name
        say(f"\n[{gi}/{len(groups)}] {name} ({len(mutants)} mutants)")
        if not is_file(ref_path) or not is_file(tb):
            say(f"  SKIPPED: missing reference or testbench: {ref_path} / {tb}")
            stats["missing_reference_or_testbench"] += 1
            stats["mutants_blocked"] += len(mutants)
            continue
        # Snapshot the corrected testbench once for the entire group.
        try:
            tb_data, rtl_data = read_bytes(tb), read_bytes(ref_path)
            top_match = MODULE_RE.search(strip_comments(decode(tb_data)))
            if top_match is None:
                raise ValueError("Cannot determine testbench top module.")
            top = top_match.group(1)
            staged = collect_inputs(ref_path, tb, rtl_data, tb_data, ref_path.parent, root)
        except (OSError, ValueError) as exc:
            say(f"  SKIPPED: could not prepare reference: {exc}")
            stats["missing_reference_or_testbench"] += 1
            stats["mutants_blocked"] += len(mutants)
            continue
        log, ref_trace = run_paths(output, name, ref_entry, ref_entry, True)
        ref_key = ref_entry["path"]
        ref_sig = signature(staged, args)
        ref_reusable = (not args.force and ref_entry.get("status") == "reference_design"
                        and cached(records.get(ref_key), ref_sig, ref_entry, ref_trace))
        if ref_reusable:
            say("  Reference already passed; using its saved output trace.")
            stats["reference_reused"] += 1
        else:
            say("  Running reference...")
            execution = simulate(ref_path, tb, staged, top, log, ref_trace, tools, args)
            result = classify(execution, ref_trace, True, None, args)
            update_entry(ref_entry, result, decode(rtl_data))
            records.pop(ref_key, None)
            report.save()
            records[ref_key] = {"signature": ref_sig, "entry": object_digest(ref_entry)}
            if ref_entry["status"] == "reference_design":
                records[ref_key]["trace"] = file_hash(ref_trace)
            atomic_json(state_path, state)
            say(f"  Reference: {ref_entry['status']} ({ref_entry.get('testbench_status', 'not_run')})")
            stats["reference_passed" if ref_entry["status"] == "reference_design" else "reference_failed:" + ref_entry["status"]] += 1
        if ref_entry["status"] != "reference_design":
            stats["mutants_blocked"] += len(mutants)
            say(f"  Reference unavailable. Leaving {len(mutants)} mutants pending. See {log}")
            continue
        baseline = {"signature": ref_sig, "trace": records[ref_key]["trace"]}
        for mi, mutant in enumerate(mutants, 1):
            rtl = project_file(root, mutant)
            key = mutant["path"]
            try:
                data = read_bytes(rtl)
                code = decode(data)
                inputs = collect_inputs(rtl, tb, data, tb_data, ref_path.parent, root)
            except (OSError, ValueError) as exc:
                say(f"  [{mi}/{len(mutants)}] {rtl.name}: setup_error - {exc}")
                records.pop(key, None)
                update_entry(mutant, {"status": "setup_error", "error_message": clean_diagnostic(str(exc))})
                report.save()
                atomic_json(state_path, state)
                stats["setup_error"] += 1
                done += 1
                continue
            # If the user edited a mutant, retain its ground-truth label but
            # warn about line-number drift (e.g. inserting a reset assignment).
            label = mutant.get("buggy_line")
            old_code = mutant.get("code")
            if isinstance(label, str) and isinstance(old_code, str) and old_code.splitlines() != code.splitlines():
                match = re.fullmatch(r"line\s+(\d+)\s*:\s*(.*)", label, re.I | re.S)
                if match:
                    n, line = int(match.group(1)), match.group(2)
                    lines = code.splitlines()
                    if not (1 <= n <= len(lines)) or " ".join(lines[n-1].split()) != " ".join(line.split()):
                        stats["buggy_line_review"] += 1
                        say(f"  WARNING: {rtl.name}: edited RTL may no longer match {label}. Label preserved for review.")

            sig = signature(inputs, args, baseline)
            mlog, mtrace = run_paths(output, name, ref_entry, mutant, False)
            say(f"  [{mi}/{len(mutants)}] {rtl.name} ...")
            execution = simulate(rtl, tb, inputs, top, mlog, mtrace, tools, args)
            result = classify(execution, mtrace, False, ref_trace, args)
            update_entry(mutant, result, code)
            report.save()
            records[key] = {"signature": sig, "entry": object_digest(mutant)}
            atomic_json(state_path, state)
            stats[result["status"]] += 1
            done += 1
            say(f"    {result['status']} ({result.get('testbench_status', 'not_run')})")

    say("\nFinished.")
    say(f"JSON: {target}")
    if report.backup.exists():
        say(f"Original backup: {report.backup}")
    say(f"Logs and traces: {output}")
    say(f"Mutants newly processed: {done}")
    for name, count in sorted(stats.items()):
        say(f"  {name}: {count}")
    return 1 if stats["mutants_blocked"] or stats["missing_reference_or_testbench"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        say("\nStopped. Finished cases were saved. Run the same command to resume.")
        sys.exit(130)
    except (OSError, ValueError, RuntimeError) as exc:
        say(f"ERROR: {exc}")
        sys.exit(1)
