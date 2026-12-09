#!/usr/bin/env python3
"""Run the payload tests: the real compiled payload executed under Unicorn with the stock functions
and libc it calls mocked (test/pod/harness.py), one module per feature (test/pod/<name>.py, each
with a run(ctx)). Proves the hook's entry/fall-through logic, the trampoline, Cover Flow, Artists,
the album page, Shuffle, the library rows, the boot guard and the launcher on the actual MIPS code,
without a device. Modelled on q2-pod's test/patch.py.

Requires unicorn (venv) and a workdir built by tools/build.py (its podbuild/manifest.json).
Usage: uv run python -I test/patch.py WORKDIR [MODULE[/SECTION]...]     (default: every module; SECTION: one function of
the module's SECTIONS list, run in order for the whole module and as separate tasks by tools/check.py; a module without
the list has a run(ctx))
"""
import datetime, gc, importlib.util, json, os, sys, time, traceback   # noqa: F401 (datetime pre-imported before any test touches sys.path)

HERE = os.path.dirname(os.path.abspath(__file__))
MODULES = sorted(f[:-3] for f in os.listdir(os.path.join(HERE, 'pod')) if f.endswith('.py') and f != 'harness.py')


def load(name, path):
    if name in sys.modules: return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod       # the feature modules star-import 'harness'
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def _run_target(name, ctx):
    mod, _, section = name.partition('/')
    m = load(f'podtest_{mod}', os.path.join(HERE, 'pod', mod + '.py'))
    if section: next(f for f in m.SECTIONS if f.__name__ == section)(ctx)
    elif hasattr(m, 'run'): m.run(ctx)
    else:
        for f in m.SECTIONS: f(ctx)


def run_one(harness, work, name):
    ctx = harness.Ctx(work)
    t = time.time()
    _run_target(name, ctx)
    dt = time.time() - t
    print(f'{name:10} {ctx.passed:4} passed, {ctx.failed} failed  {dt:5.1f}s')
    print(f'{ctx.passed} passed, {ctx.failed} failed  ({dt:.1f}s)')
    return 1 if ctx.failed else 0


def worker(work):
    """Persistent worker loop for tools/check.py: load harness and init once, then run requested
    MODULE[/SECTION] tasks one per JSON line on stdin, redirecting fd 1/2 to each task's log file."""
    ctl_fd = os.dup(1)
    ctl = os.fdopen(ctl_fd, 'w', buffering=1)
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    harness = load('harness', os.path.join(HERE, 'pod', 'harness.py'))
    harness.init(work)
    header = f'harness: entry {harness.PSYMS["m1plus_home_click"]:#x}, hook {harness.MANIFEST["hook"]}\n'
    ctl.write(json.dumps({'ready': True}) + '\n')
    for line in sys.stdin:
        line = line.strip()
        if not line: continue
        req = json.loads(line)
        name, logfile, cmd = req['name'], req['logfile'], req.get('cmd', [])
        if req.get('release_pool'):
            harness.release_pool()
        os.makedirs(os.path.dirname(logfile), exist_ok=True)
        t0 = time.monotonic()
        with open(logfile, 'w') as logf:
            logf.write('command: ' + repr(cmd) + '\n' + header)
            logf.flush()
            sys.stdout.flush(); sys.stderr.flush()
            os.dup2(logf.fileno(), 1); os.dup2(logf.fileno(), 2)
            try:
                rc = run_one(harness, work, name)
            except SystemExit as e:
                if e.code not in (None, 0) and not isinstance(e.code, int):
                    print(e.code, file=sys.stderr)
                rc = 0 if e.code is None else e.code if isinstance(e.code, int) else 1
            except Exception:
                traceback.print_exc()
                rc = 1
            finally:
                sys.stdout.flush(); sys.stderr.flush()
                os.dup2(devnull, 1); os.dup2(devnull, 2)
        dt = time.monotonic() - t0
        if dt >= 0.5 or harness._LIVE_SLOTS > harness._UC_POOL_MAX + 2: gc.collect()
        ctl.write(json.dumps({'rc': rc, 'secs': dt}) + '\n')
    os.close(devnull)


def main():
    if len(sys.argv) < 2: sys.exit(__doc__)
    if sys.argv[1] == '--worker':
        if len(sys.argv) != 3: sys.exit('usage: patch.py --worker WORKDIR')
        worker(sys.argv[2]); return
    work, wanted = sys.argv[1], sys.argv[2:] or MODULES
    harness = load('harness', os.path.join(HERE, 'pod', 'harness.py'))
    harness.init(work)
    ctx = harness.Ctx(work)
    print(f'harness: entry {harness.PSYMS["m1plus_home_click"]:#x}, hook {harness.MANIFEST["hook"]}')
    t0 = time.time()
    for name in wanted:
        before, t = (ctx.passed, ctx.failed), time.time()
        _run_target(name, ctx)
        print(f'{name:10} {ctx.passed - before[0]:4} passed, {ctx.failed - before[1]} failed  {time.time() - t:5.1f}s')
    print(f'{ctx.passed} passed, {ctx.failed} failed  ({time.time() - t0:.1f}s)')
    sys.exit(1 if ctx.failed else 0)


if __name__ == '__main__': main()
