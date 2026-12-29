#!/usr/bin/env python3

"""Resumable production QuestaSim runner for RTLLM.

Runs only selected unfinished cases by default, retaining existing enriched
records. No experiment-only limit or test_*.json output. Python 3.9+.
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
import tempfile
import time

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


# ============================================================
# Configuration
# ============================================================

ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = ROOT / "RTLLM"

CATEGORIES = (
    "Arithmetic",
    "Control",
    "Memory",
    "Miscellaneous"
)

ERROR_RE = re.compile(
    r"^\s*#?\s*\*\*\s*(?:Error|Fatal):.*",
    re.I | re.M
)

WATCHDOG_RE = re.compile(
    r"^.*\[Watchdog\].*Timeout.*$",
    re.I | re.M
)

ITERATION_RE = re.compile(
    r"^.*(?:iteration limit.*(?:reached|exceeded)"
    r"|(?:reached|exceeded).*iteration limit).*$",
    re.I | re.M
)


# ============================================================
# General helpers
# ============================================================

def say(message):
    print(message, flush=True)


def read_text(path):
    return path.read_text(
        encoding="utf-8-sig",
        errors="replace"
    )


def atomic_json(path, obj):

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    fd, name = tempfile.mkstemp(
        prefix="." + path.name,
        suffix=".tmp",
        dir=path.parent
    )

    try:

        with os.fdopen(
            fd, "w", encoding="utf-8"
        ) as handle:

            json.dump(
                obj,
                handle,
                ensure_ascii=False,
                indent=2,
                allow_nan=False
            )

            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())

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


def positive(value):

    value = int(value)

    if value < 1:
        raise argparse.ArgumentTypeError(
            "Value must be positive."
        )

    return value


def source_path(path):

    return (
        "RTLLM/"
        + path.resolve()
        .relative_to(SOURCE_ROOT.resolve())
        .as_posix()
    )


def portable_path(value):

    if not value:
        return None

    text = str(value).replace("\\", "/")

    marker = re.search(
        r"(?:^|/)RTLLM/",
        text,
        re.I
    )

    if marker:

        text = "RTLLM/" + text[marker.end():]

    elif text.split("/")[0] in CATEGORIES:

        text = "RTLLM/" + text

    else:

        return None

    if any(
        part in ("", ".", "..")
        for part in text.split("/")
    ):
        return None

    return text


def logic_value(value):

    value = str(value).strip().lower()

    if re.fullmatch(r"[0-9a-f]+", value):
        return int(value, 16)

    # Preserve Verilog X and Z values
    return value


def timestamp_value(value):

    value = Decimal(value)

    if value == value.to_integral_value():
        return int(value)

    return float(value)


def digest(path):

    if not path.is_file():
        return None

    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


# ============================================================
# Discover RTL designs and mutants
# ============================================================

@dataclass(frozen=True)
class Case:

    category: str
    design: str
    directory: Path
    tb: Path
    rtl: Path
    variant: str
    top: str

    @property
    def original(self):

        return self.variant == "original"


def discover_designs():

    designs = []

    testbenches = sorted(
        SOURCE_ROOT.rglob(
            "new_testbench_enhanced.v"
        ),
        key=lambda p: str(p).casefold()
    )

    for tb in testbenches:

        relative = tb.parent.relative_to(
            SOURCE_ROOT
        )

        if len(relative.parts) < 2:
            continue

        if relative.parts[0] not in CATEGORIES:
            continue

        if any(
            part.casefold() in (
                "mantra",
                "buggy_versions"
            )
            for part in relative.parts[1:]
        ):
            continue

        designs.append(tb)

    return designs


def discover_cases(design_name):

    testbenches = discover_designs()

    matches = [
        tb for tb in testbenches
        if tb.parent.name.casefold()
        == design_name.casefold()
    ]

    if not matches:

        matches = [
            tb for tb in testbenches
            if design_name.casefold()
            in tb.parent.name.casefold()
        ]

    if len(matches) != 1:

        say("Could not uniquely identify design.")

        say("Matching designs:")

        for tb in matches:
            say(f"  {source_path(tb)}")

        say("Available designs:")

        for tb in testbenches:
            say(f"  {tb.parent.name}")

        raise RuntimeError(
            "Specify the exact design name."
        )

    tb = matches[0]

    directory = tb.parent

    relative = directory.relative_to(
        SOURCE_ROOT
    )

    category = relative.parts[0]
    design = directory.name

    tb_text = remove_comments(
        read_text(tb)
    )

    top_match = re.search(
        r"\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)",
        tb_text
    )

    if not top_match:
        raise RuntimeError(
            "Could not identify testbench module."
        )

    top = top_match.group(1)

    original_rtl = directory / f"{design}.v"

    if not original_rtl.is_file():
        raise FileNotFoundError(original_rtl)

    original = Case(
        category=category,
        design=design,
        directory=directory,
        tb=tb,
        rtl=original_rtl,
        variant="original",
        top=top
    )

    mutant_files = sorted(
        (
            path
            for path in directory.rglob("*.v")

            if "mantra" in [
                part.casefold()
                for part in path.relative_to(
                    directory
                ).parts[:-1]
            ]

            and not path.name.lower().endswith(
                "_origin.v"
            )

            and path.name.lower()
            != "new_testbench_enhanced.v"
        ),
        key=lambda p: str(p).casefold()
    )

    counts = Counter(
        path.stem.casefold()
        for path in mutant_files
    )

    mutants = []

    for rtl in mutant_files:

        variant = rtl.stem

        if counts[variant.casefold()] > 1:

            suffix = hashlib.sha256(
                str(
                    rtl.relative_to(directory)
                ).encode()
            ).hexdigest()[:10]

            variant += "__" + suffix

        mutants.append(
            Case(
                category=category,
                design=design,
                directory=directory,
                tb=tb,
                rtl=rtl,
                variant=variant,
                top=top
            )
        )

    return original, mutants


# ============================================================
# Load historical results and buggy-line labels
# ============================================================

def load_existing_dataset():

    labels = {}
    historical = {}

    candidates = [
        ROOT / "RTLLM_enriched.json",
        ROOT / "RTLLM.json",
        ROOT / "RTLLM2.json",
        ROOT / "RTLLM_original.json",
        ROOT / "RTLLM.json.before_bug_reports.bak",
        ROOT / "RTLLM_bug_reports.json",
        ROOT / "RTLLM_labels.json"
    ]

    for path in candidates:

        if not path.is_file():
            continue

        say(f"Reading labels/results: {path.name}")

        with path.open(
            encoding="utf-8-sig"
        ) as handle:

            dataset = json.load(handle)

        if not isinstance(dataset, dict):
            continue

        # Original dataset format
        for entry in dataset.get("files", []):

            rtl_path = portable_path(
                entry.get("path")
            )

            buggy_line = entry.get("buggy_line")

            if rtl_path and buggy_line is not None:

                labels.setdefault(
                    rtl_path,
                    buggy_line
                )

        # Explicit label index
        for rtl_path, buggy_line in (
            dataset.get("labels", {}).items()
        ):

            rtl_path = portable_path(rtl_path)

            if rtl_path and buggy_line is not None:

                labels.setdefault(
                    rtl_path,
                    buggy_line
                )

        # Compact grouped report
        report = dataset.get(
            "bug_reports",
            dataset
        )

        for group in report.get("designs", []):

            entries = []

            if group.get("reference"):
                entries.append(
                    group["reference"]
                )

            entries.extend(
                group.get("mutants", [])
            )

            for entry in entries:

                rtl_path = portable_path(
                    entry.get("path")
                )

                if not rtl_path:
                    continue

                historical.setdefault(
                    rtl_path,
                    entry
                )

                buggy_line = entry.get(
                    "buggy_line"
                )

                if buggy_line is not None:

                    labels.setdefault(
                        rtl_path,
                        buggy_line
                    )

    return labels, historical


# ============================================================
# Verilog parsing helpers
# ============================================================

def remove_comments(text):

    return re.sub(
        r"/\*.*?\*/|//[^\r\n]*",
        "",
        text,
        flags=re.S
    )


def matching_parenthesis(text, opening):

    depth = 1
    cursor = opening + 1

    while cursor < len(text):

        char = text[cursor]

        if char == "(":
            depth += 1

        elif char == ")":
            depth -= 1

        if depth == 0:
            return cursor

        cursor += 1

    raise ValueError(
        "Unterminated parenthesis."
    )


def split_top_level(text):

    parts = []
    start = 0
    depth = 0

    for index, char in enumerate(text):

        if char in "([{":
            depth += 1

        elif char in ")]}":
            depth -= 1

        elif char == "," and depth == 0:

            parts.append(
                text[start:index].strip()
            )

            start = index + 1

    parts.append(text[start:].strip())

    return parts


def module_ports(rtl_text, module_name):

    cleaned = remove_comments(rtl_text)

    match = re.search(
        r"\bmodule\s+"
        + re.escape(module_name)
        + r"\b",
        cleaned
    )

    if not match:

        raise ValueError(
            f"Module {module_name} not found."
        )

    body = cleaned[match.end():]

    # Skip optional parameter declaration
    body = body.lstrip()

    if body.startswith("#"):

        opening = body.find("(")

        closing = matching_parenthesis(
            body,
            opening
        )

        body = body[closing + 1:]

    opening = body.find("(")

    if opening < 0:
        raise ValueError("No module port list.")

    closing = matching_parenthesis(
        body,
        opening
    )

    port_text = body[opening + 1:closing]

    ordered_ports = []
    input_ports = []
    direction = None

    for item in split_top_level(port_text):

        direction_match = re.match(
            r"(input|output|inout)\b",
            item
        )

        if direction_match:

            direction = direction_match.group(1)

        # Remove packed widths
        item = re.sub(
            r"\[[^\]]*\]",
            "",
            item
        )

        # Remove default assignments
        item = item.split("=")[0]

        identifiers = re.findall(
            r"[A-Za-z_][A-Za-z0-9_$]*",
            item
        )

        if not identifiers:
            continue

        port = identifiers[-1]

        ordered_ports.append(port)

        if direction == "input":
            input_ports.append(port)

    # Non-ANSI Verilog declarations
    if not input_ports:

        module_body = body[closing + 1:]

        module_body = module_body.split(
            "endmodule",
            1
        )[0]

        declarations = re.findall(
            r"\binput\b([^;]*);",
            module_body,
            re.S
        )

        for declaration in declarations:

            for item in split_top_level(
                declaration
            ):

                item = re.sub(
                    r"\[[^\]]*\]",
                    "",
                    item
                )

                names = re.findall(
                    r"[A-Za-z_][A-Za-z0-9_$]*",
                    item
                )

                if names:
                    input_ports.append(names[-1])

    return (
        ordered_ports,
        list(dict.fromkeys(input_ports))
    )


def testbench_connections(
    tb_text,
    module_name,
    ordered_ports
):

    cleaned = remove_comments(tb_text)

    pattern = (
        r"\b"
        + re.escape(module_name)
        + r"\b\s*"
    )

    for instance in re.finditer(
        pattern,
        cleaned
    ):

        remaining = cleaned[
            instance.end():
        ].lstrip()

        # Skip optional parameter override
        if remaining.startswith("#"):

            opening = remaining.find("(")

            if opening < 0:
                continue

            closing = matching_parenthesis(
                remaining,
                opening
            )

            remaining = remaining[
                closing + 1:
            ].lstrip()

        instance_match = re.match(
            r"[A-Za-z_][A-Za-z0-9_$]*\s*\(",
            remaining
        )

        if not instance_match:
            continue

        opening = remaining.find("(")

        closing = matching_parenthesis(
            remaining,
            opening
        )

        port_text = remaining[
            opening + 1:closing
        ]

        connections = {}

        # Named port connections
        if port_text.lstrip().startswith("."):

            for item in split_top_level(
                port_text
            ):

                match = re.match(
                    r"\.([A-Za-z_][A-Za-z0-9_$]*)"
                    r"\s*\((.*)\)\s*$",
                    item,
                    re.S
                )

                if match:

                    connections[match.group(1)] = (
                        match.group(2).strip()
                    )

        # Positional port connections
        else:

            expressions = split_top_level(
                port_text
            )

            connections = dict(
                zip(
                    ordered_ports,
                    expressions
                )
            )

        if connections:
            return connections

    raise ValueError(
        f"Could not locate {module_name} "
        "instance in testbench."
    )


# ============================================================
# Add stimulus monitor to temporary testbench
# ============================================================

def stimulus_monitor(case):

    tb_text = read_text(case.tb)

    # Always use original interface to identify
    # the intended testbench input signals.
    original_rtl = (
        case.directory / f"{case.design}.v"
    )

    ordered_ports, input_ports = module_ports(
        read_text(original_rtl),
        case.design
    )

    connections = testbench_connections(
        tb_text,
        case.design,
        ordered_ports
    )

    signals = []

    for port in input_ports:

        expression = connections.get(port)

        if not expression:

            raise ValueError(
                f"Input {port} is not connected."
            )

        signals.append(
            (port, expression)
        )

    if not signals:

        raise ValueError(
            "No DUT input signals found."
        )

    headers = ",".join(
        f"stimulus.{port}"
        for port, _ in signals
    )

    format_string = ",".join(
        ["%0d"] + ["%h"] * len(signals)
    ) + "\\n"

    arguments = ", ".join(
        ["$time"]
        + [
            expression
            for _, expression in signals
        ]
    )

    monitor = f"""

// Automatically generated stimulus monitor.
// Does not drive or modify DUT inputs.

integer rtllm_stimulus_file;

initial begin

    rtllm_stimulus_file =
        $fopen("stimuli.txt", "w");

    if (rtllm_stimulus_file == 0) begin
        $display("ERROR opening stimuli.txt");
        $finish;
    end

    $fwrite(
        rtllm_stimulus_file,
        "time,{headers}\\n"
    );

    // Capture settled initial values.
    $fstrobe(
        rtllm_stimulus_file,
        "{format_string}",
        {arguments}
    );

    forever begin

        #1;

        $fstrobe(
            rtllm_stimulus_file,
            "{format_string}",
            {arguments}
        );

    end

end

"""

    # Locate the endmodule belonging to the
    # selected testbench top module.
    module_match = re.search(
        r"\bmodule\s+"
        + re.escape(case.top)
        + r"\b",
        tb_text
    )

    if not module_match:

        raise ValueError(
            "Testbench top module not found."
        )

    end_match = re.search(
        r"\bendmodule\b",
        tb_text[module_match.end():]
    )

    if not end_match:

        raise ValueError(
            "Testbench endmodule not found."
        )

    position = (
        module_match.end()
        + end_match.start()
    )

    return (
        tb_text[:position]
        + monitor
        + tb_text[position:]
    )


# ============================================================
# QuestaSim execution helpers
# ============================================================

def terminate(process):

    if process.poll() is not None:
        return

    if os.name == "nt":

        try:

            subprocess.run(
                [
                    "taskkill",
                    "/PID",
                    str(process.pid),
                    "/T",
                    "/F"
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False
            )

        except (
            OSError,
            subprocess.TimeoutExpired
        ):
            pass

    else:

        try:

            os.killpg(
                process.pid,
                signal.SIGKILL
            )

        except ProcessLookupError:
            pass

    if process.poll() is None:
        process.kill()

    process.wait(timeout=10)


def run_tool(
    executable,
    arguments,
    cwd,
    timeout,
    transcript
):

    with transcript.open(
        "ab",
        buffering=0
    ) as log:

        command = [
            executable,
            *arguments
        ]

        log.write(
            (
                "\n>>> "
                + subprocess.list2cmdline(command)
                + "\n"
            ).encode()
        )

        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            **(
                {
                    "creationflags":
                    subprocess.CREATE_NEW_PROCESS_GROUP
                }
                if os.name == "nt"
                else {
                    "start_new_session": True
                }
            )
        )

        try:

            return (
                process.wait(timeout=timeout),
                False
            )

        except subprocess.TimeoutExpired:

            terminate(process)

            log.write(
                f"\nTimeout after {timeout}s\n"
                .encode()
            )

            return None, True

        except BaseException:

            terminate(process)
            raise


def transcript_flags(path):

    result = {
        "error": None,
        "watchdog": None,
        "iteration": None,
        "test": "inconclusive"
    }

    passed = False
    failed = False

    with path.open(
        encoding="utf-8",
        errors="replace"
    ) as handle:

        for line in handle:

            patterns = [
                ("error", ERROR_RE),
                ("watchdog", WATCHDOG_RE),
                ("iteration", ITERATION_RE)
            ]

            for label, pattern in patterns:

                match = pattern.search(line)

                if match and result[label] is None:

                    result[label] = (
                        match.group().strip()[:2000]
                    )

            if re.search(r"watchdog timeout", line, re.I):
                result["watchdog"] = line.strip()

            if re.search(
                r"\b(?:test|your design)\s+failed\b"
                r"|\bfail(?:ed)? at\b"
                r"|={3,}\s*(?:failed|error)\s*={3,}",
                line,
                re.I
            ):
                failed = True

            if re.search(
                r"\b(?:your design passed|test passed)\b",
                line,
                re.I
            ):
                passed = True

            match = re.search(
                r"test completed with\s+(\d+)"
                r"(?:\s*/\s*\d+)?"
                r"\s+(?:failures?|errors?)",
                line,
                re.I
            )

            if match:

                errors = int(match.group(1))

                failed |= errors > 0
                passed |= errors == 0

    if failed:
        result["test"] = "failed"

    elif passed:
        result["test"] = "passed"

    return result


def copy_memory_inputs(
    case,
    run_source,
    log
):

    for file in (case.rtl, case.tb):

        references = re.findall(
            r'\$(?:readmemh|readmemb)'
            r'\s*\(\s*"([^"]+)"',
            read_text(file)
        )

        for reference in references:

            ref = Path(
                reference.replace("\\", "/")
            )

            if ref.is_absolute():

                raise ValueError(
                    f"Absolute memory input: "
                    f"{reference}"
                )

            intended = (
                case.directory / ref
            ).resolve()

            relative = intended.relative_to(
                SOURCE_ROOT
            )

            actual = intended

            if not actual.is_file():

                candidates = list(
                    case.directory.rglob(ref.name)
                )

                if len(candidates) != 1:

                    raise FileNotFoundError(
                        reference
                    )

                actual = candidates[0]

            destination = run_source / relative

            destination.parent.mkdir(
                parents=True,
                exist_ok=True
            )

            shutil.copy2(
                actual,
                destination
            )

            with log.open(
                "a",
                encoding="utf-8"
            ) as handle:

                handle.write(
                    f"Memory input: {actual}\n"
                )


# ============================================================
# Run one RTL simulation
# ============================================================

def simulate(case, output, tools, args):

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    name = case.variant

    if len(name) > 100 or len(str(output / (name + ".stimuli.csv"))) > 230:

        name = (
            name[:60]
            + "__"
            + hashlib.sha256(
                name.encode()
            ).hexdigest()[:16]
        )

    log = output / f"{name}.log"

    output_trace = (
        output / f"{name}.outputs.csv"
    )

    stimulus_trace = (
        output / f"{name}.stimuli.csv"
    )

    output_trace.unlink(missing_ok=True)
    stimulus_trace.unlink(missing_ok=True)

    log.write_text(
        f"Variant: {case.variant}\n"
        f"RTL: {case.rtl}\n"
        f"Testbench: {case.tb}\n"
        f"Questa seed: {args.seed}\n",
        encoding="utf-8"
    )

    status = "setup_error"
    test = "not_run"
    message = None
    stage = "setup"

    run_root = Path(
        tempfile.mkdtemp(
            prefix="questa-run-"
        )
    )

    run_source = run_root / "RTLLM"

    cwd = (
        run_source
        / case.directory.relative_to(
            SOURCE_ROOT
        )
    )

    try:

        cwd.mkdir(
            parents=True,
            exist_ok=True
        )

        copy_memory_inputs(
            case,
            run_source,
            log
        )

        instrumented_tb = (
            cwd / "instrumented_testbench.v"
        )

        instrumented_tb.write_text(
            stimulus_monitor(case),
            encoding="utf-8"
        )

        stage = "compile"

        compile_commands = [

            (
                "vlib",
                ["work"]
            ),

            (
                "vlog",
                [
                    "-sv",
                    "-work",
                    "work",
                    "+incdir+" + str(
                        case.tb.parent
                    ),
                    str(case.rtl),
                    str(instrumented_tb)
                ]
            )
        ]

        for tool, arguments in compile_commands:

            say(f"    {tool} ...")

            code, timeout = run_tool(
                tools[tool],
                arguments,
                cwd,
                args.compile_timeout,
                log
            )

            flags = transcript_flags(log)

            if timeout:

                status = "compile_timeout"

                message = (
                    f"{tool} exceeded "
                    f"{args.compile_timeout}s"
                )

                break

            if code != 0 or flags["error"]:

                status = "compile_error"

                message = (
                    flags["error"]
                    or f"{tool} exit code {code}"
                )

                break

        else:

            stage = "simulation"

            say("    vsim ...")

            code, timeout = run_tool(
                tools["vsim"],
                [
                    "-c",
                    "-sv_seed",
                    str(args.seed),
                    "-lib",
                    "work",
                    case.top,
                    "-do",
                    (
                        "onerror {quit -code 1 -f}; "
                        "run -all; quit -f"
                    )
                ],
                cwd,
                args.simulation_timeout,
                log
            )

            flags = transcript_flags(log)

            test = flags["test"]

            if timeout:

                status = "timeout"

                message = (
                    "Simulation exceeded "
                    f"{args.simulation_timeout}s"
                )

            elif flags["watchdog"]:

                status = "watchdog_timeout"
                message = flags["watchdog"]

            elif flags["iteration"]:

                status = "simulation_error"
                message = flags["iteration"]

            elif code != 0 or flags["error"] or not re.search(r"\$finish\s*:", read_text(log), re.I):

                status = "simulation_error"

                message = (
                    flags["error"]
                    or (f"vsim exit code {code}" if code != 0 else "Simulation exited without a testbench finish marker")
                )

            else:

                status = "completed"

    except Exception as exc:

        status = {
            "setup": "setup_error",
            "compile": "compile_error",
            "simulation": "simulation_error"
        }[stage]

        message = (
            f"{type(exc).__name__}: {exc}"
        )

    finally:

        generated_outputs = cwd / "output.txt"

        generated_stimuli = cwd / "stimuli.txt"

        if generated_outputs.is_file():

            shutil.copy2(
                generated_outputs,
                output_trace
            )

        if generated_stimuli.is_file():

            shutil.copy2(
                generated_stimuli,
                stimulus_trace
            )

        shutil.rmtree(
            run_root,
            ignore_errors=True
        )

    return {
        "simulation_status": status,
        "testbench_status": test,
        "error_message": message,
        "output_trace": output_trace,
        "stimulus_trace": stimulus_trace,
        "log": log
    }


# ============================================================
# Load simulation traces
# ============================================================

def load_trace(path, timeout=120):

    if not path.is_file():

        raise FileNotFoundError(path)

    deadline = (
        time.monotonic() + timeout
    )

    rows = {}

    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as handle:

        reader = csv.reader(handle)

        def clean(row):

            values = [
                value.strip()
                for value in row
            ]

            if values and not values[-1]:
                values.pop()

            return values

        headers = clean(
            next(reader, [])
        )

        if (
            len(headers) < 2
            or headers[0].casefold() != "time"
        ):

            raise ValueError(
                f"Invalid trace header: {path}"
            )

        if len(set(headers)) != len(headers):

            raise ValueError(
                f"Duplicate trace columns: {path}"
            )

        previous = None

        for raw in reader:

            if time.monotonic() > deadline:

                raise TimeoutError(
                    "Trace loading timed out."
                )

            if not raw or not any(
                value.strip()
                for value in raw
            ):
                continue

            row = clean(raw)

            if len(row) != len(headers):

                raise ValueError(
                    f"Malformed CSV row "
                    f"{reader.line_num}: {path}"
                )

            stamp = Decimal(row[0])

            if not stamp.is_finite() or stamp < 0 or stamp != stamp.to_integral_value():

                raise ValueError(
                    "Invalid timestamp."
                )

            if (
                previous is not None
                and stamp != previous + 1
            ):

                raise ValueError(
                    f"Missing, duplicate or unordered "
                    f"timestamp: {stamp}"
                )

            previous = stamp

            rows[stamp] = dict(
                zip(
                    headers[1:],
                    row[1:]
                )
            )

    if not rows:

        raise ValueError(
            f"Empty trace: {path}"
        )

    return rows


def load_stimuli(path, timeout=120):

    raw = load_trace(
        path,
        timeout
    )

    stimuli = {}

    for stamp, values in raw.items():

        inputs = {}

        for name, value in values.items():

            if not name.startswith(
                "stimulus."
            ):

                raise ValueError(
                    f"Invalid stimulus column: "
                    f"{name}"
                )

            port = name[len("stimulus."):]

            inputs[port] = logic_value(value)

        stimuli[stamp] = inputs

    return stimuli


def compress_stimuli(stimuli):

    history = []
    previous = None

    for stamp, values in sorted(
        stimuli.items()
    ):

        # Save only changes in input values.
        if values != previous:

            history.append({
                "time_ns": timestamp_value(stamp),
                **values
            })

        previous = values.copy()

    return history


def is_clock(name):

    return bool(
        re.fullmatch(
            r"(?:clk|clock)(?:_?(?:in|tb|\d+))?",
            name,
            re.I
        )
    )


def clean_signal(name):

    return re.sub(
        r"\s*\[[^\]]+\]\s*$",
        "",
        name
    ).strip()


# ============================================================
# Compare reference and mutant stimuli
# ============================================================

def compare_stimuli(
    reference_stimuli,
    mutant_stimuli
):

    common = (
        set(reference_stimuli)
        & set(mutant_stimuli)
    )

    differences = []

    for stamp in sorted(common):

        expected = reference_stimuli[stamp]
        actual = mutant_stimuli[stamp]

        if expected != actual:

            differences.append({
                "time_ns": timestamp_value(stamp),
                "reference": expected,
                "mutant": actual
            })

    same_duration = (
        set(reference_stimuli)
        == set(mutant_stimuli)
    )

    return {
        "match": (
            bool(common)
            and not differences
            and same_duration
        ),
        "common_samples_match": (
            bool(common)
            and not differences
        ),
        "same_duration": same_duration,
        "difference_count": len(differences),
        "differences": differences
    }


# ============================================================
# Compare output traces
# ============================================================

def compare_outputs(
    reference_outputs,
    mutant_outputs,
    reference_stimuli,
    mutant_stimuli
):

    mismatch_count = 0
    mismatch_events = []

    active = {}
    affected_outputs = set()

    reference_columns = set(
        next(iter(reference_outputs.values()))
    )

    mutant_columns = set(
        next(iter(mutant_outputs.values()))
    )

    if reference_columns != mutant_columns:

        raise ValueError(
            "Reference and mutant output "
            "columns differ."
        )

    if set(reference_outputs) != set(mutant_outputs):
        raise ValueError("Reference and mutant output timestamp coverage differs")
    if not set(reference_outputs) <= set(reference_stimuli) or not set(mutant_outputs) <= set(mutant_stimuli):
        raise ValueError("Stimulus trace does not cover every output sample")
    timestamps = sorted(reference_outputs)

    def record(
        stamp,
        output,
        expected,
        actual,
        stimulus
    ):

        nonlocal mismatch_count

        mismatch_count += 1

        # Clock is retained in the full stimulus
        # history, but excluded from grouping.
        grouping_stimulus = {
            name: value
            for name, value in stimulus.items()
            if not is_clock(name)
        }

        key = (
            expected,
            actual,
            json.dumps(
                grouping_stimulus,
                sort_keys=True
            )
        )

        previous = active.get(output)

        if (
            previous is not None
            and previous["key"] == key
            and stamp - previous["stamp"] == 1
        ):

            previous["event"]["end_time_ns"] = (
                timestamp_value(stamp)
            )

            previous["stamp"] = stamp

            return

        event = {
            "start_time_ns": timestamp_value(stamp),
            "end_time_ns": timestamp_value(stamp),
            "stimulus": grouping_stimulus,
            "output": clean_signal(output),
            "expected": expected,
            "actual": actual
        }

        mismatch_events.append(event)

        active[output] = {
            "key": key,
            "stamp": stamp,
            "event": event
        }

    for stamp in timestamps:

        expected_row = reference_outputs.get(
            stamp
        )

        actual_row = mutant_outputs.get(
            stamp
        )

        stimulus = mutant_stimuli.get(
            stamp,
            reference_stimuli.get(stamp, {})
        )

        # Preserve missing samples as a separate
        # type of mismatch.
        if (
            expected_row is None
            or actual_row is None
        ):

            for output in reference_columns:

                active.pop(output, None)

            record(
                stamp,
                "$sample",
                (
                    "missing"
                    if expected_row is None
                    else "present"
                ),
                (
                    "missing"
                    if actual_row is None
                    else "present"
                ),
                stimulus
            )

            continue

        active.pop("$sample", None)

        for output in sorted(reference_columns):

            expected = logic_value(
                expected_row[output]
            )

            actual = logic_value(
                actual_row[output]
            )

            if expected != actual:

                affected_outputs.add(
                    clean_signal(output)
                )

                record(
                    stamp,
                    output,
                    expected,
                    actual,
                    stimulus
                )

            else:

                active.pop(output, None)

    return {
        "mismatch_count": mismatch_count,
        "mismatch_events": mismatch_events,
        "affected_outputs": sorted(
            affected_outputs
        )
    }


# ============================================================
# Build reference JSON entry
# ============================================================

def build_reference(case, execution, args):

    entry = {
        "path": source_path(case.rtl),
        "code": read_text(case.rtl),
        "status": execution["simulation_status"],
        "testbench_status":
            execution["testbench_status"]
    }

    outputs = None
    stimuli = None

    if execution["simulation_status"] != "completed":

        if execution["error_message"]:

            entry["error_message"] = (
                execution["error_message"]
            )

        return entry, outputs, stimuli

    try:

        outputs = load_trace(
            execution["output_trace"],
            args.comparison_timeout
        )

        stimuli = load_stimuli(
            execution["stimulus_trace"],
            args.comparison_timeout
        )

    except Exception as exc:

        entry["status"] = (
            "reference_trace_unavailable"
        )

        entry["error_message"] = str(exc)

        return entry, None, None

    if execution["testbench_status"] != "passed":

        entry["status"] = "reference_test_failed"

        entry["error_message"] = (
            "Original testbench did not explicitly pass."
        )

    else:

        entry["status"] = "reference_design"

    return entry, outputs, stimuli


# ============================================================
# Build mutant JSON entry
# ============================================================

def build_mutant(
    case,
    execution,
    reference,
    reference_outputs,
    reference_stimuli,
    labels,
    args
):

    path = source_path(case.rtl)

    entry = {
        "path": path,
        "code": read_text(case.rtl),
        "buggy_line": labels.get(path),
        "status": execution["simulation_status"],
        "testbench_status":
            execution["testbench_status"],
        "mismatch_count": None,
        "mismatch_events": []
    }

    if execution["simulation_status"] != "completed":

        if execution["error_message"]:

            entry["error_message"] = (
                execution["error_message"]
            )

        return entry

    try:

        mutant_outputs = load_trace(
            execution["output_trace"],
            args.comparison_timeout
        )

        mutant_stimuli = load_stimuli(
            execution["stimulus_trace"],
            args.comparison_timeout
        )

    except Exception as exc:

        entry["status"] = "trace_unavailable"
        entry["error_message"] = str(exc)

        return entry

    if reference_stimuli is not None:

        stimulus_result = compare_stimuli(
            reference_stimuli,
            mutant_stimuli
        )

        entry["stimuli_match_reference"] = (
            stimulus_result["match"]
        )

        if not stimulus_result["match"]:

            entry["stimuli"] = compress_stimuli(
                mutant_stimuli
            )

            entry["stimulus_comparison"] = (
                stimulus_result
            )

    else:

        entry["stimuli_match_reference"] = None

        entry["stimuli"] = compress_stimuli(
            mutant_stimuli
        )

    if (
        reference["status"] != "reference_design"
        or reference_outputs is None
        or reference_stimuli is None
    ):

        entry["status"] = "reference_unavailable"

        return entry

    # Different stimulus values mean the two
    # output traces are not directly comparable.
    #
    # Require the same timestamp coverage as well as input values.
    if not stimulus_result["match"]:

        entry["status"] = "comparison_error"

        entry["error_message"] = (
            "Reference and mutant received "
            "different recorded input values."
        )

        return entry

    try:

        comparison = compare_outputs(
            reference_outputs,
            mutant_outputs,
            reference_stimuli,
            mutant_stimuli
        )

    except Exception as exc:

        entry["status"] = "comparison_error"
        entry["error_message"] = str(exc)

        return entry

    entry["mismatch_count"] = (
        comparison["mismatch_count"]
    )

    entry["mismatch_events"] = (
        comparison["mismatch_events"]
    )

    if entry["mismatch_count"] > 0:

        entry["status"] = "observable_mutation"

    elif execution["testbench_status"] == "failed":

        entry["status"] = "testbench_failure"

    elif execution["testbench_status"] == "passed":

        entry["status"] = "undetected_mutation"

    else:

        entry["status"] = "comparison_error"
        entry["error_message"] = "No recorded mismatches but checker inconclusive"

    return entry


# ============================================================
# Compare against historical JSON
# ============================================================

def expand_mismatch_events(entry):

    """
    Expand compressed mismatch intervals into
    individual signal/time/value observations.

    This allows comparison even if the old and
    new JSON group their events differently.
    """

    events = entry.get("mismatch_events")

    if not events:
        events = entry.get("mismatches", [])

    observations = set()

    for event in events:

        start = event.get(
            "start_time_ns",
            event.get(
                "time_ns",
                event.get(
                    "start_time",
                    event.get("time")
                )
            )
        )

        if start is None:
            continue

        end = event.get(
            "end_time_ns",
            event.get("end_time", start)
        )

        output = event.get(
            "output",
            event.get("signal")
        )

        if output is None:
            continue

        expected = event.get(
            "expected",
            event.get("original")
        )

        actual = event.get(
            "actual",
            event.get("mutant")
        )

        if isinstance(expected, str):
            expected = logic_value(expected)

        if isinstance(actual, str):
            actual = logic_value(actual)

        stamp = Decimal(str(start))
        end = Decimal(str(end))

        while stamp <= end:

            observations.add((
                stamp,
                clean_signal(output),
                expected,
                actual
            ))

            stamp += 1

    return observations


def compare_historical(entry, historical):

    old = historical.get(
        entry["path"]
    )

    if old is None:

        return {
            "historical_result_available": False
        }

    old_events = expand_mismatch_events(old)

    new_events = expand_mismatch_events(entry)

    old_truncated = bool(
        old.get("details_truncated")
        or old.get("mismatches_truncated")
        or old.get("mismatch_events_truncated")
    )

    old_count = old.get("mismatch_count")

    new_count = entry.get("mismatch_count")

    count_matches = None

    if (
        old_count is not None
        and new_count is not None
    ):

        count_matches = old_count == new_count

    return {
        "historical_result_available": True,

        "old_status": old.get("status"),

        "new_status": entry.get("status"),

        "status_matches": (
            old.get("status")
            == entry.get("status")
        ),

        "testbench_status_matches": (
            old.get("testbench_status")
            == entry.get("testbench_status")
        ),

        "old_mismatch_count": old_count,

        "new_mismatch_count": new_count,

        "mismatch_count_matches": count_matches,

        "old_details_truncated": old_truncated,

        "old_recorded_mismatches": len(
            old_events
        ),

        "new_recorded_mismatches": len(
            new_events
        ),

        "matching_mismatch_samples": len(
            old_events & new_events
        ),

        "old_samples_missing_from_new": len(
            old_events - new_events
        ),

        "new_samples_missing_from_old": len(
            new_events - old_events
        ),

        "all_old_mismatches_preserved": (
            old_events.issubset(new_events)
        ),

        "exact_mismatch_match": (
            None
            if old_truncated
            else old_events == new_events
        )
    }


# ============================================================
# Main experiment
# ============================================================


# ============================================================
# Resumable production dataset runner
# ============================================================

RETRY_STATUSES = {
    "timeout", "watchdog_timeout", "simulation_error", "compile_timeout",
    "reference_unavailable", "reference_test_failed", "reference_trace_unavailable",
    "comparison_error", "trace_unavailable", "stimulus_trace_unavailable",
    "setup_error", "runner_error", "testbench_failure"
}
EXCLUDED = {"compile_error", "undetected_mutation"}


def read_json(path):
    return json.loads(read_text(path))


def object_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False).encode("utf-8")).hexdigest()


def load_master(path):
    if not path.exists():
        return {"designs": []}
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("Dataset must be a JSON object")
    if isinstance(data.get("designs"), list):
        return data
    if isinstance(data.get("bug_reports"), dict):
        report = data["bug_reports"]
        if isinstance(report.get("designs"), list):
            return report
    if isinstance(data.get("files"), list):
        # Original label-only dataset. Labels are loaded separately.
        return {"designs": []}
    raise ValueError("Expected grouped designs or original files array")


def path_key(value):
    p = portable_path(value)
    if not p:
        raise ValueError(f"Invalid RTL path: {value}")
    return p.casefold()


def on_disk(value):
    p = portable_path(value)
    if not p:
        raise ValueError(f"Invalid RTL path: {value}")
    file = SOURCE_ROOT.joinpath(*p.split("/")[1:])
    file.resolve().relative_to(SOURCE_ROOT.resolve())
    return file.is_file()


def collect_labels(path, master, explicit=None):
    labels, historical = load_existing_dataset()
    candidates = [read_json(path)] if path.is_file() else []
    if explicit and explicit.is_file():
        candidates.append(read_json(explicit))
    candidates.append(master)
    for dataset in candidates:
        for p, v in dataset.get("labels", {}).items():
            if portable_path(p) and v is not None:
                labels[portable_path(p)] = v
        for entry in dataset.get("files", []):
            p = portable_path(entry.get("path"))
            if p and entry.get("buggy_line") is not None:
                labels[p] = entry["buggy_line"]
        for g in dataset.get("bug_reports", dataset).get("designs", []):
            for entry in g.get("mutants", []):
                p = portable_path(entry.get("path"))
                if p and entry.get("buggy_line") is not None:
                    labels[p] = entry["buggy_line"]
    return {k.casefold():v for k,v in labels.items()}


def fingerprint(case, original, args):
    return {"schema":3, "rtl":digest(case.rtl), "reference_rtl":digest(original.rtl),
            "testbench":digest(case.tb), "seed":args.seed,
            "simulation_timeout":args.simulation_timeout,
            "compile_timeout":args.compile_timeout,
            "comparison_timeout":args.comparison_timeout,
            "assume_ns":case.design.casefold() in {d.casefold() for d in args.assume_ns}}


def reference_compatible(group, reference, stimuli, allow_replace=False):
    old = group.get("reference") or {}
    if old.get("status") == "reference_design" and old.get("code"):
        if old["code"].replace("\r\n", "\n") != reference["code"].replace("\r\n", "\n"):
            if not allow_replace:
                return False, "Reference RTL changed; refusing to mix historical and new data"
    if "stimuli" in group:
        new = compress_stimuli(stimuli)
        if group["stimuli"] != new:
            return False, "Shared stimulus history differs from existing enriched data"
        end = group.get("stimulus_end_time_ns")
        if end is not None and end != timestamp_value(max(stimuli)):
            return False, "Shared stimulus duration differs from existing enriched data"
    return True, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT/"RTLLM")
    parser.add_argument("--json", type=Path, help="Source dataset (default: RTLLM_enriched.json if present, else RTLLM.json)")
    parser.add_argument("--report", type=Path, help="Output dataset; defaults to a separate updated file")
    parser.add_argument("--single-json", action="store_true", help="Update --json itself with a backup")
    parser.add_argument("--labels-json", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT/"questa_production_results")
    parser.add_argument("--category", nargs="+", choices=CATEGORIES, default=CATEGORIES)
    parser.add_argument("--design", help="Run only the exact design directory name")
    parser.add_argument("--variant", help="Run only an exact MANTRA variant")
    parser.add_argument("--status", nargs="+", help="Retry only these existing statuses (e.g. timeout watchdog_timeout)")
    parser.add_argument("--include-new", action="store_true", help="Also discover mutants absent from the input dataset")
    parser.add_argument("--force", action="store_true", help="Ignore resume state; with no --status also rerun valid mutants")
    parser.add_argument("--limit", "--mutants", dest="limit", type=positive, help="Optional maximum mutants per design; default unlimited")
    parser.add_argument("--seed", type=positive, default=1)
    parser.add_argument("--simulation-timeout", type=positive, default=120)
    parser.add_argument("--compile-timeout", type=positive, default=120)
    parser.add_argument("--comparison-timeout", type=positive, default=120)
    parser.add_argument("--checkpoint-every", type=positive, default=1)
    parser.add_argument("--assume-ns", action="append", default=[], metavar="DESIGN")
    parser.add_argument("--list-designs", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Preview selection without running or modifying files")
    parser.add_argument("--restart", action="store_true", help="Discard resume state and initialize the separate report from --json")
    args = parser.parse_args()
    global SOURCE_ROOT
    SOURCE_ROOT = args.root.resolve()
    if not SOURCE_ROOT.is_dir():
        parser.error(f"RTLLM folder not found: {SOURCE_ROOT}")
    discovered = discover_designs()
    if not discovered:
        parser.error("No enhanced testbenches found; check --root")
    if args.list_designs:
        for tb in discovered:
            say(source_path(tb))
        return
    source = (args.json or (ROOT/"RTLLM_enriched.json" if (ROOT/"RTLLM_enriched.json").is_file() else ROOT/"RTLLM.json")).resolve()
    if args.single_json and args.report:
        parser.error("--single-json and --report are mutually exclusive")
    if args.single_json and source.is_file() and not isinstance(read_json(source).get("designs"), list):
        parser.error("--single-json requires an existing grouped dataset; use --report for a label-only source")
    if args.single_json and args.restart:
        parser.error("--restart is only for a separate report")
    default_report = ROOT/("RTLLM_enriched_updated.json" if "enriched" in source.stem else "RTLLM_bug_reports.json")
    target = (source if args.single_json else args.report or default_report).resolve()
    if target == source and not args.single_json:
        parser.error("Use --single-json explicitly to write the source dataset")
    if not args.single_json and target.name in ("RTLLM.json", "RTLLM2.json", "RTLLM_enriched.json"):
        parser.error("Use a separate report filename to avoid overwriting an input dataset")
    state_path = target.with_name(target.stem + "_resume.json")
    audit_path = target.with_name(target.stem + "_run_report.json")
    if SOURCE_ROOT in target.parents or SOURCE_ROOT in args.output.resolve().parents:
        parser.error("Output paths must be outside the RTL tree")
    if args.json and not source.is_file():
        parser.error(f"Specified source dataset does not exist: {source}")
    initial_digest = digest(source)
    state = {"source_sha256":initial_digest, "records":{}}
    if target.exists() and not args.restart:
        if state_path.exists():
            state = read_json(state_path)
            if not args.single_json and state.get("source_sha256") != initial_digest:
                parser.error("Source JSON changed since last run. Choose a new --report or use --restart.")
            master = load_master(target)
        elif target == source:
            master = load_master(source)
        else:
            parser.error("Report already exists without resume state. Use another --report or --restart.")
    else:
        master = load_master(source)
    existing_groups = {}
    for g in master["designs"]:
        p = path_key(g["reference"]["path"])
        if p in existing_groups:
            raise ValueError(f"Duplicate reference path: {p}")
        existing_groups[p] = g
        seen = set()
        for m in g.get("mutants", []):
            k = path_key(m["path"])
            if k in seen: raise ValueError(f"Duplicate mutant path: {k}")
            seen.add(k)
    labels = collect_labels(source, master, args.labels_json)
    has_saved = bool(existing_groups)
    state.setdefault("discover_new", not has_saved)
    if has_saved and not any(on_disk(g["reference"]["path"]) for g in existing_groups.values()):
        parser.error("No saved references found in this RTLLM tree; refusing to remove all designs")
    selected_tbs = [tb for tb in discovered if tb.relative_to(SOURCE_ROOT).parts[0] in args.category and
                    (not args.design or tb.parent.name.casefold() == args.design.casefold())]
    if not selected_tbs:
        parser.error("No matching design")
    if len({tb.parent.name.casefold() for tb in selected_tbs}) != len(selected_tbs):
        parser.error("Ambiguous duplicate design names")
    actions, plans = [], []
    for tb in selected_tbs:
        original, mutants = discover_cases(tb.parent.name)
        if not original.rtl.is_file():
            say(f"SKIP {original.design}: original RTL is missing")
            continue
        rp = path_key(source_path(original.rtl))
        group = existing_groups.get(rp)
        stored = {path_key(m["path"]):m for m in (group or {}).get("mutants", [])}
        selected = []
        for case in mutants:
            k = path_key(source_path(case.rtl))
            old = stored.get(k)
            if args.variant and args.variant.casefold() not in (case.variant.casefold(), case.rtl.stem.casefold()):
                continue
            if args.status:
                if old is None or old.get("status") not in args.status: continue
            elif old is None:
                if not state["discover_new"] and not args.include_new and not args.variant: continue
            elif not args.force and old.get("status") not in RETRY_STATUSES:
                continue
            signature = fingerprint(case, original, args)
            record = state["records"].get(k, {})
            if (not args.force and record.get("signature")==signature and
                record.get("entry_sha256")==object_hash(old)):
                continue
            selected.append((case,k,signature))
            if args.limit and len(selected)>=args.limit: break
        if selected: plans.append((original,rp,group,selected))
    total=sum(len(x[3]) for x in plans)
    say(f"Selected {total} mutants in {len(plans)} designs; completed observations are preserved by default.")
    for original, rp, group, selected in plans:
        say(f"  {original.design}: {len(selected)} mutants")
    if args.dry_run: return
    if not total:
        say("Nothing to run. Use --force to repeat attempted cases or --include-new to discover new mutants.")
        if not target.exists() and not args.single_json:
            atomic_json(target, master)
            atomic_json(state_path,state)
        return
    tools = {n:shutil.which(n) for n in ("vlib","vlog","vsim")}
    if not all(tools.values()): parser.error("Questa vlib/vlog/vsim must be on PATH")
    if args.single_json and source.exists():
        backup = source.with_name(source.name+".before_production.bak")
        if not backup.exists(): shutil.copy2(source, backup)
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    # Filter absent files only after verifying this is the correct source tree.
    removed=0
    for g in list(master["designs"]):
        if not on_disk(g["reference"]["path"]):
            master["designs"].remove(g)
            removed+=len(g.get("mutants",[]))
            continue
        before=len(g["mutants"])
        g["mutants"]=[m for m in g["mutants"] if on_disk(m["path"]) and m.get("status") not in EXCLUDED]
        removed+=before-len(g["mutants"])
    pending=0
    counters=Counter()
    assume={d.casefold() for d in args.assume_ns}
    def checkpoint():
        nonlocal pending
        atomic_json(target, master)
        atomic_json(state_path, state)
        atomic_json(audit_path, {"selected_mutants":total,"removed_missing_or_excluded":removed,
                                 "counts":dict(counters),"actions":actions})
        pending=0
    try:
        for original,rp,group,selected in plans:
            if not re.search(r"`timescale\s*1\s*ns\s*/", remove_comments(read_text(original.tb)), re.I) and original.design.casefold() not in assume:
                actions.append({"design":original.design,"status":"time_unit_unverified"})
                say(f"SKIP {original.design}: verify timescale; use --assume-ns {original.design} only if confirmed")
                continue
            # Unique batch directory prevents replacement of recovered historical CSVs.
            batch = args.output/original.category/original.design/f"batch_{time.time_ns()}"
            say(f"REFERENCE {original.design}")
            execution=simulate(original,batch,tools,args)
            reference, ref_outputs, ref_stimuli=build_reference(original,execution,args)
            if reference["status"]!="reference_design":
                actions.append({"design":original.design,"status":"reference_failed","reference":reference,
                                "log":str(execution["log"])})
                say(f"SKIP {original.design}: {reference['status']}; historical entries retained")
                checkpoint()
                continue
            if not set(ref_outputs) <= set(ref_stimuli):
                actions.append({"design":original.design,"status":"reference_stimuli_incomplete"})
                checkpoint()
                continue
            if group is not None:
                compatible,why=reference_compatible(group,reference,ref_stimuli)
                if not compatible:
                    actions.append({"design":original.design,"status":"incompatible_reference","reason":why})
                    say(f"SKIP {original.design}: {why}")
                    checkpoint()
                    continue
            else:
                group={"reference":reference,"mutants":[]}
                master["designs"].append(group)
            group["reference"]=reference
            # Keep existing shared stimulus fields, if any. New entries carry
            # input values in mismatch_events; complete input CSVs stay on disk.
            current={path_key(m["path"]):m for m in group["mutants"]}
            for case,k,sig in selected:
                counters["attempted"]+=1
                say(f"[{counters['attempted']}/{total}] {case.design}/{case.variant}")
                execution=simulate(case,batch,tools,args)
                # Maintain original path spelling for label lookup.
                label_map={source_path(case.rtl):labels.get(k)}
                entry=build_mutant(case,execution,reference,ref_outputs,ref_stimuli,label_map,args)
                status=entry["status"]
                old=current.get(k)
                if old and old.get("status")=="observable_mutation" and status!="observable_mutation":
                    # A failed retry cannot erase confirmed historical mismatch evidence.
                    applied=old
                elif status in EXCLUDED:
                    current.pop(k,None)
                    applied=None
                else:
                    current[k]=entry
                    applied=entry
                group["mutants"]=list(current.values())
                state["records"][k]={"signature":sig,"entry_sha256":object_hash(applied),
                                     "new_status":status}
                actions.append({"path":entry["path"],"old_status":old.get("status") if old else None,
                                "new_status":status,"retained":applied is not None,
                                "mismatch_count":entry.get("mismatch_count"),"log":str(execution["log"]),
                                "error_message":entry.get("error_message")})
                counters[status]+=1
                say(f"    {status} | mismatches={entry.get('mismatch_count')}")
                pending+=1
                if pending>=args.checkpoint_every: checkpoint()
            checkpoint()
    except KeyboardInterrupt:
        say("Interrupted: saving completed results.")
    finally:
        checkpoint()
    say("Summary: "+json.dumps(dict(counters)))
    say(f"Dataset: {target}\nResume: {state_path}\nAudit: {audit_path}")


if __name__ == "__main__":
    main()
