#!/usr/bin/env python3
"""LVGL (https://github.com/lvgl/lvgl, MIT) for the payload: the pinned source and its static library.

  lvgl.py --fetch    download the pinned v9.6.1 tarball into work/cache/lvgl (111 MB; data only, nothing in it is executed)

tools/pod.py calls build(): LVGL's C files and the page's own patch/lvgl/*.c compiled with the payload's flags into
liblvgl.a, which patch/link.ld places (its .bss in .scratch). The software renderer is -O2, the rest -Oz. The library is cached by
its inputs, so only a change of LVGL, patch/lvgl, the headers it shares or the flags compiles it again. docs/modules/lvgl.md.
"""
import concurrent.futures, hashlib, os, pathlib, shutil, subprocess, sys, tarfile, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths, workflow
from modlib import sha256

VERSION = '9.6.1'
URL = f'https://github.com/lvgl/lvgl/archive/refs/tags/v{VERSION}.tar.gz'
SHA = '5ceff62b9d773b9c7b6e4f5ff062433c38283a5cc902ebff31dcc8ff19d9d7b8'
ROOT = pathlib.Path(__file__).resolve().parent.parent
PATCH = ROOT / 'patch'
OWN = PATCH / 'lvgl'          # lv_conf.h, the pages and the 64-bit division helpers
SHARED = [PATCH / n for n in ('lvpage.h', 'lvcc_view.h', 'offsets.inc')]   # the payload's headers patch/lvgl includes
CACHE = ROOT / 'work' / 'cache' / 'lvgl'
# parts for other chips, operating systems and file formats: never compiled
SKIP = ('/drivers/', '/libs/', '/draw/vg_lite', '/draw/nxp', '/draw/renesas', '/draw/eve', '/draw/nema_gfx', '/draw/opengles', '/draw/espressif', '/draw/dma2d',
        '/draw/nanovg', '/draw/gigadevice', '/draw/sifli', '/osal/lv_linux.c', '/debugging/', '/font/tiny_ttf', '/font/freetype')
FAST = '/draw/sw/'            # the renderer's inner loops
OWN_FAST = {'lvamb.c', 'lvfast.c'}   # pixel-loop files compiled at -O2 alongside draw/sw/


def tarball():
    """The fetched tarball: this checkout's, else the main checkout's (read-only)."""
    name = f'v{VERSION}.tar.gz'
    for base in (CACHE, pathlib.Path(paths.MAIN) / 'work' / 'cache' / 'lvgl'):
        if (base / name).exists(): return base / name
    return CACHE / name


def fetch():
    import urllib.request
    path = tarball()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        with urllib.request.urlopen(URL) as r, open(tmp, 'wb') as f: shutil.copyfileobj(r, f)
        os.replace(tmp, path)
    if sha256(path.read_bytes()) != SHA: raise SystemExit(f'{path}: SHA-256 mismatch')
    print(f'{path}: ok')


def source():
    """The unpacked src/ and include/ (and lvgl.h), checked against SHA as they are unpacked."""
    out = CACHE / f'src-{SHA[:16]}'
    if out.is_dir(): return out
    path = tarball()
    if not path.exists(): raise SystemExit(f'missing {path}: run `uv run python -I tools/lvgl.py --fetch`')
    if sha256(path.read_bytes()) != SHA: raise SystemExit(f'{path}: SHA-256 mismatch')
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='.src-', dir=CACHE))
    top = f'lvgl-{VERSION}/'
    with tarfile.open(path) as t:
        for m in t:
            rel = m.name.removeprefix(top)
            if m.isfile() and (rel.startswith(('src/', 'include/')) or '/' not in rel and rel.endswith(('.h', '.txt'))):
                m.name = rel; t.extract(m, tmp, filter='data')
    try: tmp.rename(out)
    except OSError:
        shutil.rmtree(tmp)   # another build unpacked it first
        if not out.is_dir(): raise
    return out


def build(clang, ar, flags):
    """The path of liblvgl.a for these compiler flags (the payload's, tools/pod.py FLAGS)."""
    own = sorted(p for p in OWN.iterdir() if p.suffix in ('.c', '.h'))
    parts = [workflow.environment().get('clang', ''), SHA, *flags, sha256(pathlib.Path(__file__).read_bytes())]
    for p in SHARED + own: parts += [p.name, sha256(p.read_bytes())]
    lib = CACHE / hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:24] / 'liblvgl.a'
    if lib.exists(): return lib
    src = source()
    files = sorted(p for p in (src / 'src').rglob('*.c') if not any(s in f'/{p.relative_to(src)}' for s in SKIP))
    base = [f for f in flags if f not in ('-Oz', '-Wall', '-Wextra', '-Werror')]
    inc = ['-DLV_CONF_INCLUDE_SIMPLE', f'-I{OWN}', f'-I{PATCH}', '-isystem', str(src), '-isystem', str(src / 'src')]
    lib.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=lib.parent) as d:
        jobs = [(p, ['-O2' if FAST in str(p) else '-Oz', '-w']) for p in files] + [(p, ['-O2' if p.name in OWN_FAST else '-Oz', '-Wall', '-Wextra', '-Werror']) for p in own if p.suffix == '.c']
        objs = [os.path.join(d, f'{i:03}-{p.stem}.o') for i, (p, _) in enumerate(jobs)]
        def one(i):
            p, extra = jobs[i]
            subprocess.run([clang, *base, *extra, *inc, '-c', str(p), '-o', objs[i]], check=True)
        with concurrent.futures.ThreadPoolExecutor(workflow.SLOTS) as pool: list(pool.map(one, range(len(jobs))))
        tmp = os.path.join(d, 'liblvgl.a')
        subprocess.run([ar, 'rcsD', tmp, *objs], check=True)
        os.replace(tmp, lib)
    old = sorted((p for p in CACHE.iterdir() if (p / 'liblvgl.a').exists()), key=lambda p: (p / 'liblvgl.a').stat().st_mtime)
    for p in old[:-6]: shutil.rmtree(p, ignore_errors=True)
    return lib


if __name__ == '__main__':
    if sys.argv[1:] != ['--fetch']: sys.exit(__doc__)
    fetch()
