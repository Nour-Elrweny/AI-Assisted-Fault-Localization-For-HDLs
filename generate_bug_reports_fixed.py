#!/usr/bin/env python3
"""Resumable Questa runner for the cleaned RTLLM layout. Python 3.9+, stdlib only."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

COMPARISON_FORMAT = 'consecutive_signal_events_v2'

CATEGORIES = ('Arithmetic', 'Control', 'Memory', 'Miscellaneous')
ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = ROOT / "RTLLM"
ERROR_RE = re.compile(r'^\s*#?\s*\*\*\s*(?:Error|Fatal):.*', re.I | re.M)
WATCHDOG_RE = re.compile(r'^.*\[Watchdog\].*Timeout.*$', re.I | re.M)
ITERATION_RE = re.compile(r'^.*(?:iteration limit.*(?:reached|exceeded)|(?:reached|exceeded).*iteration limit).*$' , re.I | re.M)
FOOTER_RE = re.compile(r'Simulation status: ([^\r\n]+)\r?\nTestbench status: ([^\r\n]+)\r?\nTrace status: ([^\r\n]+)\r?\nClassification: ([^\r\n]+)\s*\Z')


def say(message):
    print(message, flush=True)


def read_text(path):
    return path.read_text(encoding='utf-8-sig', errors='replace')


def atomic_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(obj, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        # Windows indexing/antivirus may temporarily lock the destination.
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


def key(row):
    return tuple(str(row[x]).casefold() for x in ('category', 'design', 'variant'))


def stored(path):
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path.resolve())


def source_path(path):
    return 'RTLLM/' + path.resolve().relative_to(SOURCE_ROOT).as_posix()


def absolute(path):
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


@dataclass(frozen=True)
class Case:
    category: str
    design: str
    directory: Path
    tb: Path
    rtl: Path
    variant: str
    top: str
    legacy_ok: bool = True

    @property
    def id(self):
        return (self.category.casefold(), self.design.casefold(), self.variant.casefold())

    @property
    def original(self):
        return self.variant == 'original'


def discover(source, categories, design, variant):
    cases = []
    for tb in sorted(source.rglob('new_testbench_enhanced.v'), key=lambda p: str(p).casefold()):
        rel = tb.parent.relative_to(source)
        if len(rel.parts) < 2 or rel.parts[0].casefold() not in categories:
            continue
        if any(p.casefold() in ('mantra', 'buggy_versions') for p in rel.parts[1:]):
            continue
        name = tb.parent.name
        if design and name.casefold() != design.casefold():
            continue
        text = read_text(tb)
        top = re.search(r'^\s*module\s+([A-Za-z_][A-Za-z0-9_$]*)', text, re.M)
        top = top.group(1) if top else ''
        original = Case(rel.parts[0], name, tb.parent, tb, tb.parent / (name + '.v'), 'original', top)
        mutants = sorted((p for p in tb.parent.rglob('*.v')
                          if 'mantra' in [x.casefold() for x in p.relative_to(tb.parent).parts[:-1]]
                          and not p.name.lower().endswith('_origin.v')
                          and p.name.lower() != 'new_testbench_enhanced.v'), key=lambda p: str(p).casefold())
        counts = Counter(p.stem.casefold() for p in mutants)
        selected = []
        for rtl in mutants:
            unique = counts[rtl.stem.casefold()] == 1 and rtl.stem.casefold() != 'original'
            label = rtl.stem if unique else rtl.stem + '__' + hashlib.sha256(rtl.relative_to(tb.parent).as_posix().encode()).hexdigest()[:10]
            if not variant or variant.casefold() in (rtl.stem.casefold(), label.casefold()):
                selected.append(Case(rel.parts[0], name, tb.parent, tb, rtl, label, top, unique))
        if not variant or variant.casefold() == 'original' or selected:
            cases.append(original)
        if not variant or variant.casefold() != 'original':
            cases.extend(selected)
    if not cases:
        raise ValueError('No matching new_testbench_enhanced.v testbenches / variants found.')
    if len({c.id for c in cases}) != len(cases):
        raise ValueError('Duplicate category/design/variant keys; cannot safely update existing JSON schema.')
    return cases


def paths_for(case, output):
    directory = output / case.category / case.design
    # Very long mutation filenames can exceed Windows path limits; use a stable short name.
    name = case.variant
    if len(str(directory / (name + '.outputs.csv'))) > 235 or len(name) > 160:
        name = name[:65] + '__' + hashlib.sha256(name.encode()).hexdigest()[:16]
    return directory / (name + '.log'), directory / (name + '.outputs.csv'), directory / (name + '.result.json')


def source_digest(path):
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(case, args):
    # A mutant's result depends on both RTL versions and the common testbench.
    return {'rtl': source_digest(case.rtl), 'testbench': source_digest(case.tb),
            'original_rtl': source_digest(case.directory / (case.design + '.v')),
            'seed': args.seed, 'simulation_timeout_seconds': args.simulation_timeout,
            'compile_timeout_seconds': args.compile_timeout, 'max_mismatch_details': args.max_mismatch_details,
            'comparison_timeout_seconds': args.comparison_timeout, 'schema': 2}


def terminate(process):
    if process.poll() is not None:
        return
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'Could not terminate tool PID {process.pid}; inspect it manually.')


def run_tool(exe, arguments, cwd, timeout, transcript):
    # Redirect to disk instead of accumulating simulator stdout or waiting on pipe readers.
    with transcript.open('ab', buffering=0) as log:
        log.write(('\n>>> ' + subprocess.list2cmdline([exe, *arguments]) + '\n').encode())
        process = subprocess.Popen([exe, *arguments], cwd=str(cwd), stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT,
                                   **({'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt'
                                      else {'start_new_session': True}))
        try:
            return process.wait(timeout=timeout), False
        except subprocess.TimeoutExpired:
            terminate(process)
            log.write(f'\nTool exceeded {timeout} seconds.\n'.encode())
            return None, True
        except BaseException:
            terminate(process)
            raise


def transcript_flags(path):
    # Full transcript stays on disk; only relevant diagnostics are held in memory.
    result = {'error': None, 'watchdog': None, 'iteration': None, 'test': 'inconclusive'}
    passed = failed = False
    with path.open(encoding='utf-8', errors='replace') as log:
        for line in log:
            for label, pattern in [('error', ERROR_RE), ('watchdog', WATCHDOG_RE), ('iteration', ITERATION_RE)]:
                m = pattern.search(line)
                if m and result[label] is None:
                    result[label] = m.group().strip()[:2000]
            if re.search(r'\b(?:test|your design)\s+failed\b|\bfailed at\b|={3,}\s*(?:failed|error)\s*={3,}', line, re.I):
                failed = True
            if re.search(r'=+\s*(?:your design passed|test passed)\s*=+', line, re.I):
                passed = True
            m = re.search(r'test completed with\s+(\d+)(?:\s*/\s*\d+)?\s+(?:failures?|errors?)', line, re.I)
            if m:
                failed |= int(m.group(1)) > 0
                passed |= int(m.group(1)) == 0
    result['test'] = 'failed' if failed else 'passed' if passed else 'inconclusive'
    return result


def copy_memory_inputs(case, source, run_source, cwd, log):
    for file in (case.rtl, case.tb):
        for reference in re.findall(r'\$(?:readmemh|readmemb)\s*\(\s*"([^"]+)"', read_text(file)):
            ref = Path(reference.replace('\\', '/'))
            if ref.is_absolute():
                raise ValueError(f'Absolute memory input needs manual configuration: {reference}')
            intended = (case.directory / ref).resolve()
            rel = intended.relative_to(source)
            actual = intended
            if not actual.is_file():
                candidates = list(case.directory.rglob(ref.name))
                if len(candidates) != 1 or not candidates[0].is_file():
                    raise FileNotFoundError(f'Could not uniquely locate simulation input {reference}')
                actual = candidates[0]
            destination = run_source / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(actual, destination)
            with log.open('a', encoding='utf-8') as f:
                f.write(f'Using memory input {actual} for {reference}\n')


def named_connections(text, module_name):
    cleaned = re.sub(r'/\*.*?\*/|//[^\r\n]*', '', text, flags=re.S)
    instance = re.search(r'\b' + re.escape(module_name) + r'\s+[A-Za-z_][A-Za-z0-9_$]*\s*\(', cleaned)
    if not instance:
        raise ValueError(f'Could not find the {module_name} instance in the enhanced testbench')
    opening = cleaned.find('(', instance.start())
    depth = 1
    end = opening + 1
    while end < len(cleaned) and depth:
        depth += (cleaned[end] == '(') - (cleaned[end] == ')')
        end += 1
    if depth:
        raise ValueError(f'Unterminated {module_name} instance port list')
    port_text = cleaned[opening + 1:end - 1]
    connections = {}
    cursor = 0
    while cursor < len(port_text):
        match = re.search(r'\.([A-Za-z_][A-Za-z0-9_$]*)\s*\(', port_text[cursor:])
        if not match:
            break
        name = match.group(1)
        value_start = cursor + match.end()
        value_end = value_start
        nesting = 1
        while value_end < len(port_text) and nesting:
            nesting += (port_text[value_end] == '(') - (port_text[value_end] == ')')
            value_end += 1
        if nesting:
            raise ValueError(f'Unterminated connection for {module_name}.{name}')
        connections[name] = port_text[value_start:value_end - 1].strip()
        cursor = value_end
    if not connections:
        raise ValueError(f'No named ports found on the {module_name} instance')
    return connections


def module_input_ports(rtl_text, module_name):
    cleaned = re.sub(r'/\*.*?\*/|//[^\r\n]*', '', rtl_text, flags=re.S)
    match = re.search(r'\bmodule\s+' + re.escape(module_name) + r'\b([\s\S]*?)\bendmodule', cleaned)
    if not match:
        raise ValueError(f'Could not find module {module_name} in its RTL')
    body = match.group(1)
    opening = body.find('(')
    if opening < 0:
        return []
    depth = 1
    end = opening + 1
    while end < len(body) and depth:
        depth += (body[end] == '(') - (body[end] == ')')
        end += 1
    if depth:
        raise ValueError(f'Unterminated port list for module {module_name}')

    inputs = []
    direction = None
    for item in body[opening + 1:end - 1].split(','):
        item = item.strip()
        direction_match = re.match(r'(input|output|inout)\b', item)
        if direction_match:
            direction = direction_match.group(1)
        if direction == 'input':
            names = re.findall(r'[A-Za-z_][A-Za-z0-9_$]*', item)
            if names:
                port = names[-1]
                if port not in ('wire', 'reg', 'logic', 'signed', 'input'):
                    inputs.append(port)
    if inputs:
        return list(dict.fromkeys(inputs))

    declarations = re.findall(r'\binput\b([^;]*);', body[end - 1:], re.S)
    for declaration in declarations:
        for item in declaration.split(','):
            names = re.findall(r'[A-Za-z_][A-Za-z0-9_$]*', item)
            if names:
                inputs.append(names[-1])
    return list(dict.fromkeys(inputs))


def stimulus_monitor(case):
    tb_text = read_text(case.tb)
    connections = named_connections(tb_text, case.design)
    input_ports = module_input_ports(read_text(case.rtl), case.design)
    signals = []
    for port in input_ports:
        expression = connections.get(port)
        if not expression:
            raise ValueError(f'Input port {case.design}.{port} is not connected in the testbench')
        identifiers = [port, *re.findall(r'[A-Za-z_][A-Za-z0-9_$]*', expression)]
        if any(re.fullmatch(r'(?i)(?:clk|clock)(?:_?in)?', name) for name in identifiers):
            continue
        signals.append((port, expression))
    if not signals:
        raise ValueError(f'No non-clock input ports found for {case.design}')

    headers = ','.join(f'stimulus.{port}' for port, _ in signals)
    format_string = ', '.join(['%0d'] + ['%h'] * len(signals)) + ',\\n'
    arguments = ', '.join(['$time'] + [expression for _, expression in signals])
    monitor = f'''
integer stimulus_file;
initial begin
    stimulus_file = $fopen("stimuli.txt", "w");
    if (stimulus_file == 0) begin
        $display("ERROR opening stimuli.txt");
        $finish;
    end
    $fwrite(stimulus_file, "time,{headers}\\n");
    forever begin
        #1;
        $fstrobe(stimulus_file, "{format_string}", {arguments});
    end
end
'''
    endmodule = list(re.finditer(r'\bendmodule\b', tb_text, re.I))
    if not endmodule:
        raise ValueError(f'No endmodule found in testbench {case.tb}')
    end = endmodule[-1].start()
    return tb_text[:end] + monitor + tb_text[end:]


def simulate(case, source, output, tools, args):
    log, trace, sidecar = paths_for(case, output)
    stimulus_trace = trace.with_name(trace.stem + '.stimuli.csv')
    log.parent.mkdir(parents=True, exist_ok=True)
    # Old result cannot describe new files if execution is interrupted.
    sidecar.unlink(missing_ok=True)
    trace.unlink(missing_ok=True)
    stimulus_trace.unlink(missing_ok=True)
    log.write_text(f'Variant: {case.variant}\nRTL: {case.rtl}\nTestbench: {case.tb}\nQuesta random seed: {args.seed}\n', encoding='utf-8')
    status, test, message, stage = 'setup_error', 'not_run', None, 'setup'
    run_root = Path(tempfile.mkdtemp(prefix='questa-run-'))
    cwd = run_root / 'RTLLM' / case.directory.relative_to(source)
    try:
        cwd.mkdir(parents=True)
        if not case.top:
            raise ValueError('Could not determine testbench top module')
        if not case.rtl.is_file():
            raise FileNotFoundError(str(case.rtl))
        copy_memory_inputs(case, source, run_root / 'RTLLM', cwd, log)
        instrumented_tb = cwd / ('instrumented_' + case.tb.name)
        instrumented_tb.write_text(stimulus_monitor(case), encoding='utf-8')
        stage = 'compile'
        for tool, arguments in [('vlib', ['work']),
                                ('vlog', ['-sv', '-work', 'work', '+incdir+' + str(case.tb.parent),
                                          str(case.rtl), str(instrumented_tb)])]:
            say(f'    {tool} ...')
            code, timeout = run_tool(tools[tool], arguments, cwd, args.compile_timeout, log)
            flags = transcript_flags(log)
            if timeout or code != 0 or flags['error']:
                status = 'compile_timeout' if timeout else 'compile_error'
                message = f'{tool} exceeded {args.compile_timeout}s' if timeout else flags['error'] or f'{tool} exit code {code}'
                break
        else:
            stage = 'simulation'
            say('    vsim ...')
            code, timeout = run_tool(tools['vsim'], ['-c', '-sv_seed', str(args.seed), '-lib', 'work', case.top,
                                                     '-do', 'onerror {quit -code 1 -f}; run -all; quit -f'],
                                     cwd, args.simulation_timeout, log)
            flags = transcript_flags(log)
            if timeout:
                status, message = 'timeout', f'vsim exceeded {args.simulation_timeout}s (wall clock)'
            elif flags['watchdog']:
                status, message = 'watchdog_timeout', flags['watchdog']
            elif flags['iteration']:
                status, message = 'simulation_error', flags['iteration']
            elif code != 0 or flags['error']:
                status, message = 'simulation_error', flags['error'] or f'vsim exit code {code}'
            else:
                status, test = 'completed', flags['test']
    except Exception as exc:
        status = {'setup': 'setup_error', 'compile': 'compile_error', 'simulation': 'simulation_error'}[stage]
        message = f'{type(exc).__name__}: {exc}'
    finally:
        generated = cwd / 'output.txt'
        if generated.is_file():
            try:
                shutil.copy2(generated, trace)
            except OSError as exc:
                with log.open('a', encoding='utf-8') as f:
                    f.write(f'\nCould not retain output trace: {exc}\n')
        generated_stimuli = cwd / 'stimuli.txt'
        if generated_stimuli.is_file():
            try:
                shutil.copy2(generated_stimuli, stimulus_trace)
            except OSError as exc:
                with log.open('a', encoding='utf-8') as f:
                    f.write(f'\nCould not retain stimulus trace: {exc}\n')
        try:
            shutil.rmtree(run_root)
        except OSError as exc:
            say(f'    Warning: temporary directory retained: {run_root}: {exc}')
    return status, test, message, log, trace


def trace_rows(path, deadline):
    """Stream rows in timestamp order, allowing insignificant trailing CSV separators."""
    with path.open(encoding='utf-8-sig', newline='') as file:
        reader = csv.reader(file)
        def clean(row):
            row = [x.strip() for x in row]
            if row and not row[-1]:
                row.pop()
            return row
        headers = clean(next(reader, []))
        if len(headers) < 2 or headers[0].casefold() != 'time' or len(set(headers)) != len(headers):
            raise ValueError(f'Invalid trace header: {path}')
        yield headers[1:]
        previous = None
        for row in reader:
            if time.monotonic() > deadline:
                raise TimeoutError('Trace comparison exceeded its time limit')
            if not row or not any(x.strip() for x in row):
                continue
            values = clean(row)
            if len(values) != len(headers):
                raise ValueError(f'Malformed trace row {reader.line_num}: {path}')
            try:
                stamp = Decimal(values[0])
            except InvalidOperation as exc:
                raise ValueError(f'Invalid timestamp {values[0]}') from exc
            if not stamp.is_finite() or (previous is not None and stamp <= previous):
                raise ValueError(f'Duplicate or non-increasing timestamp: {values[0]}')
            previous = stamp
            yield stamp, values[0], values[1:]
        if previous is None:
            raise ValueError(f'No samples: {path}')


def json_logic_value(value):
    if re.fullmatch(r'[0-9a-fA-F]+', value):
        return int(value, 16)
    return value


def timestamp_value(stamp):
    if stamp == stamp.to_integral_value():
        return int(stamp)
    return float(stamp)


def load_stimuli(path, deadline):
    if not path.is_file():
        raise ValueError(f'Missing stimulus trace: {path}')
    rows = trace_rows(path, deadline)
    headers = next(rows)
    if not headers or any(not header.startswith('stimulus.') for header in headers):
        raise ValueError(f'Invalid stimulus trace header: {path}')
    stimuli = {}
    for stamp, _, values in rows:
        stimuli[stamp] = {name[len('stimulus.'):]: json_logic_value(value)
                          for name, value in zip(headers, values)}
    return stimuli


def validate_trace(path, seconds):
    if not path.is_file():
        return 'missing', None
    try:
        for _ in trace_rows(path, time.monotonic() + seconds):
            pass
        return 'available', None
    except (ValueError, OSError, TimeoutError, csv.Error) as exc:
        return 'invalid', str(exc)


def compare(reference, mutant, reference_stimulus_trace, mutant_stimulus_trace, limit, seconds):
    """Count all differing samples, but retain only the first `limit` events.

    An event is consecutive sampled rows of the same signal and same value pair.
    Matching rows and missing samples break an output signal's event.
    """
    deadline = time.monotonic() + seconds
    count, event_count, details = 0, 0, []
    affected = set()
    active = {}
    stimulus_events = []
    active_stimuli = {}
    stimuli = load_stimuli(reference_stimulus_trace, deadline)
    mutant_stimuli = load_stimuli(mutant_stimulus_trace, deadline)
    if stimuli != mutant_stimuli:
        raise ValueError('Reference and mutant stimulus traces differ')

    def record(stamp, signal, expected, actual):
        nonlocal count, event_count
        count += 1
        stimulus = stimuli.get(Decimal(stamp))
        if stimulus is None:
            raise ValueError(f'No stimulus sample at mismatch time {stamp}')
        pair = (expected.casefold(), actual.casefold(), json.dumps(stimulus, sort_keys=True))
        previous = active_stimuli.get(signal)
        if previous and previous[0] == pair and Decimal(stamp) - previous[2] == 1:
            previous[1]['end_time_ns'] = timestamp_value(Decimal(stamp))
            active_stimuli[signal] = (pair, previous[1], Decimal(stamp))
        else:
            stimulus_event = {
                'time_ns': timestamp_value(Decimal(stamp)),
                'stimulus': stimulus,
                'output': re.sub(r'\s*\[[^\]]+\]\s*$', '', signal).strip(),
                'expected': json_logic_value(expected),
                'actual': json_logic_value(actual),
            }
            stimulus_events.append(stimulus_event)
            active_stimuli[signal] = (pair, stimulus_event, Decimal(stamp))
        if signal != '$sample':
            affected.add(signal)
        pair = (expected.casefold(), actual.casefold())
        prior = active.get(signal)
        if prior is not None and prior[0] == pair:
            event = prior[1]
            if event is not None:
                event['end_time'] = stamp
                event['mismatch_samples'] += 1
            return
        event_count += 1
        event = None
        if len(details) < limit:
            event = {'start_time': stamp, 'end_time': stamp, 'signal': signal,
                     'expected': expected, 'actual': actual, 'mismatch_samples': 1}
            details.append(event)
        active[signal] = (pair, event)

    a, b = trace_rows(reference, deadline), trace_rows(mutant, deadline)
    try:
        signals = next(a)
        if signals != next(b):
            raise ValueError('Reference and mutant trace columns do not match')
        left, right = next(a, None), next(b, None)
        while left is not None or right is not None:
            if time.monotonic() > deadline:
                raise TimeoutError('Trace comparison exceeded its time limit')
            if right is None or (left is not None and left[0] < right[0]):
                for signal in signals:
                    active.pop(signal, None)
                    active_stimuli.pop(signal, None)
                record(left[1], '$sample', 'present', 'missing')
                left = next(a, None)
            elif left is None or right[0] < left[0]:
                for signal in signals:
                    active.pop(signal, None)
                    active_stimuli.pop(signal, None)
                record(right[1], '$sample', 'missing', 'present')
                right = next(b, None)
            else:
                active.pop('$sample', None)
                active_stimuli.pop('$sample', None)
                for signal, x, y in zip(signals, left[2], right[2]):
                    if x.casefold() != y.casefold():
                        record(left[1], signal, x, y)
                    else:
                        active.pop(signal, None)
                        active_stimuli.pop(signal, None)
                left, right = next(a, None), next(b, None)
    finally:
        a.close(); b.close()
    return count, details, event_count, sorted(affected), stimulus_events


def recover_legacy(case, output, args):
    """Reuse only old logs with the original script's complete final status footer."""
    if not case.legacy_ok or args.no_recover_legacy:
        return None
    directory = output / case.category / case.design
    log, trace = directory / (case.variant + '.log'), directory / (case.variant + '.outputs.csv')
    stimulus_trace = trace.with_name(trace.stem + '.stimuli.csv')
    if not log.is_file() or not case.rtl.is_file() or not case.tb.is_file():
        return None
    try:
        if log.stat().st_mtime < max(case.rtl.stat().st_mtime, case.tb.stat().st_mtime):
            return None
        # Old logs could be large; header + footer are sufficient for identification.
        with log.open('rb') as f:
            head = f.read(16384).decode('utf-8-sig', errors='replace')
            f.seek(max(0, log.stat().st_size - 16384))
            tail = f.read().decode('utf-8', errors='replace')
        footer = FOOTER_RE.search(tail)
        if not footer:
            return None
        status, test, old_trace, _ = footer.groups()
        # Check the paths, seed and freshness, not merely the simulation number.
        for label, expected in [('RTL', case.rtl), ('Testbench', case.tb)]:
            m = re.search(r'^' + label + r': (.+)$', head, re.M)
            if not m or os.path.normcase(os.path.normpath(m.group(1).strip())) != os.path.normcase(str(expected)):
                return None
        seed = re.search(r'^Questa random seed: (\d+)', head, re.M)
        if not seed or int(seed.group(1)) != args.seed:
            return None
        if status == 'completed' and (old_trace not in ('available', 'incompatible')
                                      or not trace.is_file() or not stimulus_trace.is_file()):
            return None
        if status == 'completed' and trace.stat().st_mtime < max(case.rtl.stat().st_mtime, case.tb.stat().st_mtime):
            return None
        flags = transcript_flags(log)
        message = flags['error'] or flags['iteration'] or flags['watchdog']
        if flags['watchdog'] and status == 'completed':
            status, message = 'watchdog_timeout', flags['watchdog']
        elif flags['iteration'] and status == 'completed':
            status, message = 'simulation_error', flags['iteration']
        if status == 'timeout':
            m = re.search(r'exceeded the (\d+)-second timeout', tail)
            if not m or int(m.group(1)) != args.simulation_timeout:
                return None
            message = f'vsim exceeded {m.group(1)}s (recovered log)'
        if status not in ('completed', 'compile_error', 'simulation_error', 'timeout', 'watchdog_timeout'):
            return None
        if status != 'completed' and not message:
            message = 'See recovered simulation transcript for details.'
        return status, test, message, log, trace
    except (OSError, ValueError):
        return None


def make_result(case, execution, baseline, args, origin, signature):
    status, test, message, log, trace = execution
    stimulus_trace = trace.with_name(trace.stem + '.stimuli.csv')
    trace_status, trace_error = validate_trace(trace, args.comparison_timeout)
    classification, comparison_status = 'reference_design', 'not_applicable'
    mismatch, count, details = None, None, []
    mismatch_events = []
    event_count, affected = None, None
    reference_path = baseline.get('trace_path') if baseline else None
    reference_stimulus_path = baseline.get('stimulus_trace_path') if baseline else None
    ref_test = baseline.get('testbench_status') if baseline else None
    if status != 'completed':
        classification, comparison_status = status, 'not_run'
    else:
        stimulus_status, stimulus_error = validate_trace(stimulus_trace, args.comparison_timeout)
        if stimulus_status != 'available':
            classification, comparison_status = 'stimulus_trace_unavailable', 'invalid'
            trace_error = stimulus_error or f'Stimulus trace {stimulus_status}: {stimulus_trace}'
        elif case.original:
            if test == 'failed':
                classification, comparison_status = 'reference_test_failed', 'reference_invalid'
            elif trace_status != 'available':
                classification, comparison_status = 'reference_trace_unavailable', trace_status
            else:
                mismatch, count, comparison_status = False, 0, 'reference'
                event_count, affected = 0, []
        elif trace_status != 'available':
            classification, comparison_status = 'trace_unavailable', trace_status
        elif (not baseline or baseline.get('comparison_status') != 'reference'
              or not reference_path or not reference_stimulus_path):
            classification, comparison_status = 'reference_unavailable', 'reference_unavailable'
        else:
            try:
                count, details, event_count, affected, mismatch_events = compare(
                    absolute(reference_path), trace, absolute(reference_stimulus_path),
                    stimulus_trace, args.max_mismatch_details, args.comparison_timeout)
                mismatch = count > 0
                classification = ('observable_mutation' if mismatch else
                                  'testbench_failure' if test == 'failed' else 'undetected_mutation')
                comparison_status = 'compared'
            except (ValueError, OSError, TimeoutError, csv.Error) as exc:
                classification, comparison_status = 'comparison_error', 'incompatible_traces'
                trace_error = str(exc)
    error_type = None if classification in ('reference_design', 'undetected_mutation') else ('functional_mismatch' if mismatch else classification)
    return {'category': case.category, 'design': case.design, 'variant': case.variant,
            'variant_path': source_path(case.rtl), 'simulation_timeout_seconds': args.simulation_timeout,
            'simulation_status': status, 'testbench_status': test,
            'observable_mismatch': mismatch, 'mismatch_count': count, 'mismatches': details,
            'mismatch_events': mismatch_events, 'mismatch_events_truncated': False,
            'mismatch_event_count': event_count, 'affected_outputs': affected,
            'mismatches_truncated': event_count is not None and event_count > len(details),
            'comparison_format': COMPARISON_FORMAT, 'mismatch_detail_limit': args.max_mismatch_details,
            'classification': classification, 'error_type': error_type, 'error_message': message or trace_error or ('Original testbench reported failure; reference is not trusted.' if classification == 'reference_test_failed' else 'Testbench reported failure despite identical recorded outputs.' if classification == 'testbench_failure' else None),
            'comparison_status': comparison_status, 'trace_status': trace_status, 'trace_error': trace_error,
            'reference_testbench_status': ref_test, 'reference_trace_path': reference_path,
            'stimulus_trace_path': stored(stimulus_trace) if stimulus_trace.is_file() else None,
            'reference_validation': ('checker_passed' if ref_test == 'passed' else 'checker_inconclusive' if ref_test == 'inconclusive' else None),
            'expected_trace_path': reference_path, 'actual_trace_path': stored(trace) if trace.is_file() and not case.original else None,
            'trace_path': stored(trace) if trace.is_file() else None, 'log_path': stored(log),
            'result_source': origin, 'fingerprint': signature}


def simulation_signature(signature):
    if not isinstance(signature, dict):
        return signature
    return {k: v for k, v in signature.items()
            if k not in ('max_mismatch_details', 'comparison_timeout_seconds')}


def comparable_baseline(identity):
    if not isinstance(identity, dict):
        return identity
    return {**identity, 'fingerprint': simulation_signature(identity.get('fingerprint'))}


def load_sidecar(path, case, signature, baseline, fallback=None):
    try:
        result = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else fallback
        if not isinstance(result, dict):
            return None
        if key(result) != case.id or simulation_signature(result.get('fingerprint')) != simulation_signature(signature):
            return None
        if not absolute(result['log_path']).is_file():
            return None
        if result.get('trace_path') and not absolute(result['trace_path']).is_file():
            return None
        if result.get('stimulus_trace_path') and not absolute(result['stimulus_trace_path']).is_file():
            return None
        return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def baseline_identity(baseline):
    if baseline is None:
        return None
    p = baseline.get('trace_path')
    stat = absolute(p).stat() if p and absolute(p).is_file() else None
    stimulus_path = baseline.get('stimulus_trace_path')
    stimulus_stat = absolute(stimulus_path).stat() if stimulus_path and absolute(stimulus_path).is_file() else None
    return {'fingerprint': baseline.get('fingerprint'), 'classification': baseline.get('classification'),
            'trace_path': p, 'trace_size': stat.st_size if stat else None,
            'trace_mtime_ns': stat.st_mtime_ns if stat else None,
            'stimulus_trace_path': stimulus_path,
            'stimulus_trace_size': stimulus_stat.st_size if stimulus_stat else None,
            'stimulus_trace_mtime_ns': stimulus_stat.st_mtime_ns if stimulus_stat else None}



def portable_path(value):
    """Canonical repo-relative path, never an absolute host location."""
    if not value:
        return None
    text = str(value).replace('\\', '/')
    if text.startswith('RTLLM/'):
        path = text
    else:
        marker = re.search(r'(?:^|/)RTLLM/', text, re.I)
        if marker:
            path = 'RTLLM/' + text[marker.end():]
        elif text.split('/')[0] in CATEGORIES:
            path = 'RTLLM/' + text
        else:
            return None
    if any(part in ('', '.', '..') for part in path.split('/')) or ':' in path:
        return None
    return path


def clean_diagnostic(message):
    """Keep compiler details but remove personal/temporary directory prefixes.

    If an unrecognized absolute path remains, suppress the diagnostic rather
    than accidentally publishing a machine-specific path. Full logs stay local.
    """
    if not message:
        return None
    text = str(message).replace('\\', '/')
    # Known tree names, including a project with spaces in its directory name.
    text = re.sub(r'(?i)(?:[A-Z]:/|//|(?<![\w/])/(?!/))[^\r\n]*?/(?=(?:RTLLM|questa_results)/)', '', text)
    # A root path can occur without a child. Unknown absolute paths stay local.
    if re.search(r'(?i)\b[A-Z]:/|(?<![\w/])//[^\s]|(?<![\w/])/(?:[^\s/]+/)+[^\s]*', text):
        return 'Diagnostic contains a machine-specific path; see the local simulation log.'
    return text


def legacy_events(row):
    """Conservatively compress saved samples (not the omitted tail of a trace)."""
    events, active = [], {}
    for item in row.get('mismatches') or []:
        signal = item['signal']
        stamp = str(item['time'])
        expected = str(item.get('expected', item.get('original')))
        actual = str(item.get('actual', item.get('mutant')))
        prior = active.get(signal)
        contiguous = False
        if prior:
            try:
                contiguous = Decimal(stamp) - Decimal(prior['end_time']) == 1
            except InvalidOperation:
                pass
        if prior and contiguous and prior['expected'] == expected and prior['actual'] == actual:
            prior['end_time'] = stamp
            prior['mismatch_samples'] += 1
        else:
            event = {'start_time': stamp, 'end_time': stamp, 'signal': signal,
                     'expected': expected, 'actual': actual, 'mismatch_samples': 1}
            events.append(event)
            active[signal] = event
    return events


def report_comparison(row, limit):
    if row.get('comparison_status') != 'compared':
        return {'status': row.get('comparison_status', 'not_run')}
    modern = row.get('comparison_format') == COMPARISON_FORMAT
    complete = not row.get('mismatches_truncated', False)
    if modern:
        events = [{k: event.get(k, 1 if k == 'mismatch_samples' else None)
                   for k in ('start_time', 'end_time', 'signal', 'expected', 'actual', 'mismatch_samples')}
                  for event in row.get('mismatches', [])]
        count = row.get('mismatch_event_count')
        affected = row.get('affected_outputs')
        affected_complete = row.get('affected_outputs_complete', affected is not None)
    else:
        events = legacy_events(row)
        count = len(events) if complete else None
        affected = sorted({event['signal'] for event in events if event['signal'] != '$sample'})
        affected_complete = complete
    return {'status': 'compared', 'observable_mismatch': row.get('observable_mismatch'),
            'mismatch_count': row.get('mismatch_count'), 'mismatch_event_count': count,
            'affected_outputs': affected, 'affected_outputs_complete': affected_complete,
            'details_complete': complete and len(events) <= limit,
            'events': events[:limit],
            'mismatch_events': row.get('mismatch_events'),
            'mismatch_events_truncated': row.get('mismatch_events_truncated', False),
            **({'note': 'Legacy details were truncated. Recompare full saved CSV traces to recover complete event counts.'}
               if not modern and not complete else ({'note': row['comparison_note']} if row.get('comparison_note') else {}))}


def dataset_labels(dataset):
    """Join ground-truth labels using full repository-relative paths."""
    labels = {}
    for entry in dataset.get('files', []):
        if not isinstance(entry, dict) or 'buggy_line' not in entry:
            continue
        path = portable_path(entry.get('path'))
        if path is None:
            continue
        if path in labels and labels[path] != entry['buggy_line']:
            raise ValueError(f'Conflicting buggy_line labels for {path}')
        labels[path] = entry['buggy_line']
    return labels


def build_report(rows, limit=30, labels=None, file_order=None):
    """One original reference followed by its mutants, in dataset order."""
    labels = labels or {}
    file_order = file_order or {}
    rows = list(rows)
    groups = defaultdict(list)
    for row in rows:
        groups[(row['category'], row['design'])].append(row)

    def order(row):
        path = portable_path(row.get('variant_path')) or ''
        return (file_order.get(path, len(file_order)), path.casefold())

    def group_order(items):
        original = next((r for r in items if r['variant'] == 'original'), None)
        return order(original) if original else min(map(order, items))

    designs = []
    for members in sorted(groups.values(), key=group_order):
        reference = next((r for r in members if r['variant'] == 'original'), None)
        group = {'reference': None, 'mutants': []}
        for row in sorted(members, key=lambda r: (r['variant'] != 'original', order(r))):
            path = portable_path(row.get('variant_path'))
            if not path:
                raise ValueError(f"Cannot export case without a repository-relative RTL path: {row['variant']}")
            original = row['variant'] == 'original'
            status = row.get('classification') or 'unknown'
            entry = {'path': path}
            if not original:
                entry['buggy_line'] = labels.get(path) if labels.get(path) is not None else row.get('buggy_line')
            entry['status'] = status
            # Checker result and output comparison are independent observations.
            test = row.get('testbench_status')
            if test and test != 'not_run':
                entry['testbench_status'] = test
            if not original and row['variant'] != Path(path).stem:
                entry['variant'] = row['variant']
            message = clean_diagnostic(row.get('error_message'))
            if message and status not in ('reference_design', 'undetected_mutation', 'observable_mutation'):
                entry['error_message'] = message
            if original:
                group['reference'] = entry
                continue
            comparison = report_comparison(row, limit)
            if comparison['status'] == 'compared':
                entry['mismatch_count'] = comparison.get('mismatch_count')
                if comparison['events']:
                    entry['mismatches'] = comparison['events']
                if comparison['mismatch_events'] is not None:
                    entry['mismatch_events'] = comparison['mismatch_events']
                    if comparison['mismatch_events_truncated']:
                        entry['mismatch_events_truncated'] = True
                if not comparison['details_complete']:
                    entry['details_truncated'] = True
                if comparison.get('note'):
                    entry['note'] = comparison['note']
                # The total number of events is useful only if some are omitted.
                total = comparison.get('mismatch_event_count')
                if total is not None and total != len(comparison['events']):
                    entry['mismatch_event_count'] = total
            group['mutants'].append(entry)
        designs.append(group)
    return {'designs': designs}


def positive(value):
    value = int(value)
    if value < 1:
        raise argparse.ArgumentTypeError('must be positive')
    return value


def import_report(report):
    """Accept both the old grouped report and the new flat format."""
    if not isinstance(report, dict):
        raise ValueError('Bug report must be a JSON object.')
    if 'designs' in report:
        # New grouped records use one status field; older grouped records use
        # classification and nested comparison. Accept either without logs.
        for group in report['designs']:
            reference = group.get('reference')
            mutants = group.get('mutants', [])
            sample = reference or (mutants[0] if mutants else {})
            if 'status' in sample:
                yield from import_report({'references': [reference] if reference else [],
                                          'mutants': mutants})
            elif sample:
                yield from import_grouped_report({'designs': [group]})
        return
    if not isinstance(report.get('references'), list) or not isinstance(report.get('mutants'), list):
        raise ValueError('Expected references and mutants arrays in the report.')
    reference_dirs = {}
    for entry in report['references']:
        path = portable_path(entry.get('path'))
        if not path:
            raise ValueError('Invalid reference RTL path.')
        parts = path.split('/')
        reference_dirs['/'.join(parts[:-1])] = (parts[1], parts[-2])
    for original, entries in ((True, report['references']), (False, report['mutants'])):
        for entry in entries:
            path = portable_path(entry.get('path'))
            if not path:
                raise ValueError('Invalid saved RTL path.')
            parts = path.split('/')
            if original:
                category, design = parts[1], parts[-2]
            else:
                matches = [d for d in reference_dirs if path.startswith(d + '/')]
                if matches:
                    category, design = reference_dirs[max(matches, key=len)]
                else:
                    marker = next((i for i, part in enumerate(parts) if part.lower() in ('mantra', 'buggy_versions')), None)
                    if marker is None or marker < 3:
                        raise ValueError(f'Cannot identify design for {path}')
                    category, design = parts[1], parts[marker-1]
            status = entry['status']
            count = entry.get('mismatch_count')
            events = entry.get('mismatches', [])
            truncated = entry.get('details_truncated', False)
            compared = not original and (count is not None or 'mismatch_events' in entry)
            simulation = status if status in ('compile_error', 'compile_timeout', 'simulation_error', 'timeout', 'watchdog_timeout', 'setup_error', 'runner_error') else 'completed'
            comparison = ('reference' if status == 'reference_design' else 'reference_invalid' if status == 'reference_test_failed' else 'not_applicable') if original else ('compared' if compared else 'reference_unavailable' if status == 'reference_unavailable' else 'incompatible_traces' if status == 'comparison_error' else 'not_run')
            yield {'category': category, 'design': design, 'variant': 'original' if original else entry.get('variant', Path(path).stem),
                   'variant_path': path, 'buggy_line': entry.get('buggy_line'),
                   'simulation_status': simulation, 'testbench_status': entry.get('testbench_status') or 'not_run',
                   'classification': status, 'error_type': None if status in ('reference_design', 'undetected_mutation') else 'functional_mismatch' if status == 'observable_mutation' else status,
                   'error_message': entry.get('error_message'), 'comparison_status': comparison,
                   'observable_mismatch': (count > 0 if count is not None else status == 'observable_mutation')
                   if compared else False if status == 'reference_design' else None,
                   'mismatch_count': count, 'mismatch_event_count': entry.get('mismatch_event_count', len(events) if compared and not truncated else None),
                   'affected_outputs': sorted({e['signal'] for e in events if e['signal'] != '$sample'}) if compared else None,
                   'affected_outputs_complete': not truncated, 'mismatches': events, 'mismatches_truncated': truncated,
                   'mismatch_events': entry.get('mismatch_events'),
                   'mismatch_events_truncated': entry.get('mismatch_events_truncated', False),
                   'comparison_note': entry.get('note'), 'comparison_format': COMPARISON_FORMAT, 'result_source': 'imported_json'}


def import_grouped_report(report):
    """Read the portable grouped report without requiring any simulator artifacts."""
    if not isinstance(report, dict) or not isinstance(report.get('designs'), list):
        raise ValueError('Invalid grouped bug report: expected a designs array.')
    for group in report['designs']:
        entries = [(True, group.get('reference'))] + [(False, e) for e in group.get('mutants', [])]
        for original, entry in entries:
            if entry is None:
                continue
            path = portable_path(entry.get('path'))
            if not path:
                raise ValueError('Saved report entry lacks a valid repository-relative RTL path.')
            c = entry.get('comparison') or {}
            error = entry.get('error') or {}
            classification = entry.get('classification')
            yield {'category': group['category'], 'design': group['design'],
                   'variant': 'original' if original else entry.get('variant', Path(path).stem),
                   'variant_path': path, 'buggy_line': entry.get('buggy_line'),
                   'simulation_status': entry.get('simulation_status'),
                   'testbench_status': entry.get('testbench_status') or 'not_run', 'classification': classification,
                   'error_type': error.get('type'), 'error_message': error.get('message'),
                   'comparison_status': ('reference' if classification == 'reference_design' else 'not_applicable') if original else c.get('status', 'not_run'),
                   'observable_mismatch': c.get('observable_mismatch'), 'mismatch_count': c.get('mismatch_count'),
                   'mismatch_event_count': c.get('mismatch_event_count'), 'affected_outputs': c.get('affected_outputs'),
                   'affected_outputs_complete': c.get('affected_outputs_complete', False),
                   'mismatches': c.get('events', []), 'mismatches_truncated': not c.get('details_complete', False),
                   'mismatch_events': entry.get('mismatch_events'),
                   'mismatch_events_truncated': entry.get('mismatch_events_truncated', False),
                   'comparison_note': c.get('note'), 'comparison_format': COMPARISON_FORMAT,
                   'result_source': 'imported_json'}


def same_inputs(row, signature):
    # Timeout/detail settings do not invalidate a completed historical run. A
    # changed source, testbench or seed DOES. Portable reports have no hashes.
    old = row.get('fingerprint')
    return not isinstance(old, dict) or all(old.get(k) == signature.get(k)
        for k in ('rtl', 'testbench', 'original_rtl', 'seed'))


def reusable_json(row, case, signature):
    if not isinstance(row, dict) or row.get('classification') in ('runner_error', 'setup_error'):
        return False
    if not row.get('classification') or not row.get('simulation_status'):
        return False
    path = portable_path(row.get('variant_path'))
    return (path == source_path(case.rtl) and same_inputs(row, signature)
            and isinstance(row.get('mismatch_events'), list))


def reference_trace(row, args):
    if not row or row.get('comparison_status') != 'reference' or not row.get('trace_path'):
        return False
    # A trace from a different checkout must not be located through old host paths.
    p = Path(row['trace_path'])
    return (not p.is_absolute() and not re.match(r'^[A-Za-z]:', str(p))
            and '..' not in p.parts and validate_trace(absolute(p), args.comparison_timeout)[0] == 'available')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT / 'RTLLM')
    parser.add_argument('--json', type=Path, default=ROOT / 'RTLLM.json', help='Existing source dataset; updated only with --single-json.')
    parser.add_argument('--report', type=Path, default=ROOT / 'RTLLM_bug_reports.json', help='Portable compact report output.')
    parser.add_argument('--single-json', action='store_true', help='Update RTLLM.json directly; compact reports keep their top-level designs array.')
    parser.add_argument('--labels-json', type=Path, default=ROOT / 'RTLLM_labels.json', help='Ground-truth path-to-buggy_line index or original full dataset JSON.')
    parser.add_argument('--export-only', action='store_true', help='Export existing JSON/index records without RTL folders or Questa; legacy truncated details remain incomplete.')
    parser.add_argument('--output', type=Path, default=ROOT / 'questa_results')
    parser.add_argument('--category', nargs='+', choices=CATEGORIES, default=CATEGORIES)
    parser.add_argument('--design')
    parser.add_argument('--variant')
    parser.add_argument('--seed', type=positive, default=1)
    parser.add_argument('--simulation-timeout', type=positive, default=120)
    parser.add_argument('--compile-timeout', type=positive, default=120)
    parser.add_argument('--comparison-timeout', type=positive, default=120)
    parser.add_argument('--checkpoint-every', type=positive, default=100)
    parser.add_argument('--max-mismatch-details', type=positive, default=30, help='Maximum compressed mismatch events retained per variant (all samples/events are still counted).')
    parser.add_argument('--recompare-only', action='store_true', help='Update reports from compatible saved results or legacy logs only; never launch Questa.')
    parser.add_argument('--recover-legacy', action='store_true', help='Optionally recover old PowerShell logs for cases missing from JSON.')
    parser.add_argument('--no-recover-legacy', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--force', action='store_true', help='Rerun all selected cases; ignore saved results and legacy logs.')
    args = parser.parse_args()
    args.no_recover_legacy = args.no_recover_legacy or not args.recover_legacy
    if args.recompare_only and args.force:
        parser.error('--recompare-only cannot be combined with --force')
    global SOURCE_ROOT
    source, output, target = args.root.resolve(), args.output.resolve(), args.json.resolve()
    SOURCE_ROOT = source
    report_path = args.report.resolve()
    index_path = output / 'run_index.json'
    if len({target, report_path, index_path}) != 3:
        parser.error('Dataset, report and internal index must be distinct files.')
    with target.open(encoding='utf-8-sig') as file:
        dataset = json.load(file)
    if not isinstance(dataset, dict) or not isinstance(dataset.get('questa_runs', []), list):
        parser.error('RTLLM.json must be an object with an optional questa_runs array.')
    # A compact report IS the target dataset, not a nested report inside it.
    direct_report = isinstance(dataset.get('designs'), list) and 'files' not in dataset
    if direct_report:
        args.single_json = True
    labels = dataset_labels(dataset)
    file_order = {portable_path(entry.get('path')): i for i, entry in enumerate(dataset.get('files', [])) if isinstance(entry, dict)}
    merged = {}
    primary_paths = set()
    primary_rows = {}
    path_keys = {}

    def merge_rows(rows, primary=False):
        for row in rows:
            path = portable_path(row.get('variant_path'))
            if not path:
                raise ValueError('Saved run has no repository-relative RTL path.')
            k = key(row)
            old_key = path_keys.get(path)
            if old_key is not None and old_key != k:
                # Same RTL path is one case even when a legacy variant id differs.
                k = old_key
            if k in merged and portable_path(merged[k].get('variant_path')) != path:
                raise ValueError(f'Different RTL paths share the same case ID: {k}')
            if primary and path in primary_paths:
                raise ValueError(f'Duplicate RTL path in the input report: {path}')
            if k not in merged:
                merged[k] = row
                path_keys[path] = k
            elif not primary:
                # Only enrich matching saved results with local recovery metadata.
                # Never overwrite the report with stale index / legacy results.
                saved = merged[k]
                def evidence(r):
                    return (r.get('classification'), r.get('testbench_status'),
                            None if r.get('variant') == 'original' else r.get('mismatch_count'), r.get('mismatches') or [],
                            bool(r.get('mismatches_truncated')))
                if evidence(saved) == evidence(row) and row.get('fingerprint'):
                    metadata = {name: row[name] for name in (
                        'fingerprint', 'trace_path', 'log_path', 'baseline_identity',
                        'mismatch_detail_limit', 'simulation_timeout_seconds') if name in row}
                    merged[k] = {**saved, **metadata}
            if primary:
                primary_paths.add(path)
                primary_rows[path] = row
            if row.get('buggy_line') is not None:
                labels.setdefault(path, row['buggy_line'])

    if direct_report:
        merge_rows(import_report(dataset), primary=True)
    elif isinstance(dataset.get('bug_reports'), dict):
        merge_rows(import_report(dataset['bug_reports']), primary=True)
    # The explicit label index is authoritative for entries not in the report.
    label_path = args.labels_json.resolve()
    if label_path.is_file():
        with label_path.open(encoding='utf-8-sig') as handle:
            label_data = json.load(handle)
        if 'files' in label_data:
            extra_labels = dataset_labels(label_data)
        else:
            extra_labels = {portable_path(p): value for p, value in label_data.get('labels', {}).items()}
        if not extra_labels:
            parser.error('Label JSON has no path-to-buggy_line labels.')
        for path, value in extra_labels.items():
            if path is not None and (path not in labels or labels[path] is None):
                labels[path] = value
    elif direct_report:
        # A previous full dataset backup can also supply labels.
        for candidate in (target.with_name(target.name + '.before_bug_reports.bak'), ROOT / 'RTLLM_original.json'):
            if candidate.is_file():
                with candidate.open(encoding='utf-8-sig') as handle:
                    for path, value in dataset_labels(json.load(handle)).items():
                        if path not in labels or labels[path] is None:
                            labels[path] = value
        say('Warning: label index not found. New cases without ground-truth labels will have buggy_line=null.')
    # A direct compact report is authoritative. Do not silently import another
    # public report or an obsolete legacy results array into it.
    if not direct_report:
        if report_path.is_file():
            with report_path.open(encoding='utf-8-sig') as handle:
                merge_rows(import_report(json.load(handle)))
        merge_rows(dataset.get('questa_runs', []))
    if index_path.is_file():
        with index_path.open(encoding='utf-8-sig') as handle:
            index = json.load(handle)
        merge_rows(index['questa_runs'])
    original_keys = set(merged)
    backup = target.with_name(target.name + '.before_bug_reports.bak')
    # Preserve the existing group order; within each group preserve the existing
    # variant order, with newly discovered variants following in discovery order.
    if direct_report:
        file_order = {p: i for i, p in enumerate(primary_rows)}

    def write_report():
        report = build_report(merged.values(), args.max_mismatch_details, labels, file_order)
        if args.single_json:
            if not backup.exists():
                shutil.copy2(target, backup)
            if direct_report:
                dataset['designs'] = report['designs']
            else:
                dataset['bug_reports'] = report
                dataset.pop('questa_runs', None)
            atomic_json(target, dataset)
        else:
            atomic_json(report_path, report)
    if args.export_only:
        write_report()
        say(f'Exported {len(merged)} existing runs to {(target if args.single_json else report_path).name}.')
        return
    if not source.is_dir():
        parser.error(f'RTLLM directory does not exist: {source}')
    cases = discover(source, {c.casefold() for c in args.category}, args.design, args.variant)
    case_by_path = {source_path(c.rtl): c for c in cases}
    for k, row in list(merged.items()):
        c = case_by_path.get(portable_path(row.get('variant_path')))
        if c and k != c.id:
            if c.id in merged and portable_path(merged[c.id].get('variant_path')) != source_path(c.rtl):
                raise ValueError(f'Conflicting cached RTL paths for {c.id}')
            merged[c.id] = {**row, 'category': c.category, 'design': c.design, 'variant': c.variant}
            del merged[k]
    for c in cases:
        file_order.setdefault(source_path(c.rtl), len(file_order))
    unknown_labels = [source_path(c.rtl) for c in cases if not c.original and not labels.get(source_path(c.rtl))]
    if unknown_labels:
        say(f'Ground-truth buggy_line unavailable for {len(unknown_labels)} selected mutants; null will be kept rather than guessed.')
    signatures = {c.id: fingerprint(c, args) for c in cases}
    needs_reference = {c.id[:2] for c in cases if not c.original and
                       (args.force or not reusable_json(merged.get(c.id), c, signatures[c.id]))}
    tools = {name: shutil.which(name) for name in ('vlib', 'vlog', 'vsim')}
    if not args.recompare_only and not all(tools.values()):
        parser.error('Questa vlib, vlog and vsim must be on PATH.')
    output.mkdir(parents=True, exist_ok=True)
    pending = 0
    counters = Counter()
    baseline = None
    current_design = None
    def checkpoint(force=False):
        nonlocal pending
        if pending or force:
            atomic_json(index_path, {'questa_runs': list(merged.values())})
            write_report()
            say(f'CHECKPOINT: {pending} updated results; {len(merged)} total entries in {(target if args.single_json else report_path).name}')
            pending = 0
    say(f'Discovered {len(cases)} simulations (originals + MANTRA variants). Checkpoint every {args.checkpoint_every}.')
    try:
        for index, case in enumerate(cases, 1):
            if current_design != case.id[:2]:
                baseline = None
                current_design = case.id[:2]
            say(f'[{index}/{len(cases)}] {case.category}/{case.design}/{case.variant}')
            _, _, sidecar = paths_for(case, output)
            try:
                signature = signatures[case.id]
                cached = merged.get(case.id)
                need_trace = False
                # A previously recorded mutant needs no CSV or log to be skipped.
                # A valid reference is re-created only when new mutants need it.
                if not args.force and not args.recompare_only and reusable_json(cached, case, signature):
                    need_trace = (case.original and case.id[:2] in needs_reference
                                  and cached.get('classification') == 'reference_design'
                                  and not reference_trace(cached, args))
                    if not need_trace:
                        if case.original:
                            baseline = cached
                        counters['saved_json'] += 1
                        say(f"    saved JSON: {cached['classification']} (not simulated again)")
                        continue
                    say('    Saved reference has no usable trace; regenerating reference for unfinished mutants ...')
                row = None if args.force or need_trace else load_sidecar(sidecar, case, signature, baseline, merged.get(case.id))
                if row is not None:
                    origin = 'saved'
                    if (row.get('comparison_format') != COMPARISON_FORMAT
                            or row.get('variant_path') != source_path(case.rtl)
                            or (not case.original and comparable_baseline(row.get('baseline_identity')) != comparable_baseline(baseline_identity(baseline)))
                            or row.get('mismatch_detail_limit') != args.max_mismatch_details
                            or row.get('fingerprint', {}).get('comparison_timeout_seconds') != args.comparison_timeout):
                        # Existing raw CSV files are authoritative, including samples omitted
                        # by the old detail limit. No simulator is launched for this migration.
                        origin = 'recompared'
                        say('    Rebuilding compressed report from saved trace ...')
                        _, default_trace, _ = paths_for(case, output)
                        execution = (row['simulation_status'], row['testbench_status'],
                                     row.get('error_message') if row['simulation_status'] != 'completed' else None,
                                     absolute(row['log_path']),
                                     absolute(row['trace_path']) if row.get('trace_path') else default_trace)
                        updated = make_result(case, execution, baseline, args, origin, signature)
                        if (updated['comparison_status'] == 'incompatible_traces' and row.get('comparison_status') == 'compared'
                                and comparable_baseline(row.get('baseline_identity')) == comparable_baseline(baseline_identity(baseline))):
                            # Preserve the old evidence if recomparison fails.
                            say('    Warning: recomparison failed; retaining previous report: ' + str(updated.get('trace_error')))
                            origin = 'recompare_failed'
                        else:
                            row = {**row, **updated, 'baseline_identity': baseline_identity(baseline)}
                            atomic_json(sidecar, row)
                else:
                    execution = None if args.force else recover_legacy(case, output, args)
                    if execution is not None:
                        origin = 'recovered'
                    else:
                        if args.recompare_only:
                            counters['skipped_no_compatible_cache'] += 1
                            say('    Skipped: no compatible saved result (Questa not started).')
                            continue
                        origin = 'simulated'
                        execution = simulate(case, source, output, tools, args)
                    say('    Comparing / validating trace ...')
                    row = make_result(case, execution, baseline, args, origin, signature)
                    row['baseline_identity'] = baseline_identity(baseline)
                    atomic_json(sidecar, row)
            except Exception as exc:
                # Unexpected per-case filesystem or runner failures must not stop the dataset.
                # Do not label these as a confirmed RTL defect.
                origin = 'runner_error'
                say(f'    Runner error: {type(exc).__name__}: {exc}')
                row = {'category': case.category, 'design': case.design, 'variant': case.variant,
                       'variant_path': source_path(case.rtl), 'simulation_status': 'runner_error',
                       'simulation_timeout_seconds': args.simulation_timeout,
                       'testbench_status': 'not_run', 'observable_mismatch': None,
                       'mismatch_count': None, 'mismatches': [], 'mismatches_truncated': False,
                       'mismatch_events': [], 'mismatch_events_truncated': False,
                       'mismatch_event_count': None, 'affected_outputs': None,
                       'comparison_format': COMPARISON_FORMAT, 'mismatch_detail_limit': args.max_mismatch_details,
                       'classification': 'runner_error', 'error_type': 'runner_error',
                       'error_message': f'{type(exc).__name__}: {exc}', 'comparison_status': 'not_run',
                       'trace_status': 'unknown', 'trace_error': None,
                       'reference_testbench_status': baseline.get('testbench_status') if baseline else None,
                       'reference_trace_path': baseline.get('trace_path') if baseline else None,
                       'trace_path': None, 'log_path': None, 'result_source': origin}
                # Runner errors have no reusable sidecar and will be retried next launch.
            if case.original:
                baseline = row
            # Saved records are also merged if the previous run stopped before its checkpoint.
            if merged.get(case.id) != row:
                merged[case.id] = row
                pending += 1
            counters[origin] += 1
            counters[row['classification']] += 1
            say(f"    {origin}: {row['classification']} | mismatches={row['mismatch_count']} | events={row.get('mismatch_event_count')}")
            if pending >= args.checkpoint_every:
                checkpoint()
    except KeyboardInterrupt:
        say('Interrupted. Saving completed results; incomplete case will be retried.')
    finally:
        checkpoint(force=True)
    say('Summary: ' + json.dumps(dict(counters)))
    say(f'Report: {(target if args.single_json else report_path).name} | Existing entries before run: {len(original_keys)} | Source JSON: {"updated (existing layout preserved)" if args.single_json else "unchanged"}')


if __name__ == '__main__':
    main()
