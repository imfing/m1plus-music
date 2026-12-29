#!/usr/bin/env python3
"""Freshness and size checks for the agent instructions and the docs (AGENTS.md "Docs").

  uv run python -I test/docs.py

- Every relative link in README.md, AGENTS.md and docs/ resolves, with its #anchor, and so does a
  section named after a link: [x](y.md) "Section".
- Every module doc is linked from the module index (docs/architecture.md).
- The instruction files (AGENTS.md, docs/workflow.md, docs/recipes.md) name only paths, code
  symbols and commits that still exist.
- Size budgets: the instruction files and every doc stay under a byte cap, so that new rules
  replace or merge into old ones instead of piling up.
"""
import os, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTRUCTIONS = ('AGENTS.md', 'docs/workflow.md', 'docs/recipes.md')
BUDGET = {'AGENTS.md': 5500, 'docs/workflow.md': 8500, 'docs/recipes.md': 10000, 'docs/modules/addresses.md': 34000}
DOC_CAP = 20000   # any other doc
# Headings and header lines that only belong to an implementation in progress (AGENTS.md "Docs").
# Known limitations, gaps and "Possible improvements" are allowed.
# Only markers that cannot be a feature's own topic: headings, never prose.
PLANNING = re.compile(r'^#{2,} .*\b(handover|phase \d+[a-z]?|todo|not done|next steps|open (device )?questions|device checks( still open)?|decisions \(final\))\b'
                      r'|^#{2,} (tests|validation)\s*$|^\*\*Tests?:\*\*', re.I)
CODE_DIRS = ('patch', 'tools', 'test')

ok = fail = 0


def expect(name, cond):
    global ok, fail
    if cond: ok += 1
    else: fail += 1; print(f'FAIL {name}')


def docs():
    return [ROOT / 'README.md', ROOT / 'AGENTS.md', *sorted((ROOT / 'docs').rglob('*.md'))]


def prose(path):
    """The text of a doc outside fenced blocks."""
    return re.sub(r'```.*?```', '', path.read_text(), flags=re.S)


def links(path):
    """(file, anchor) of every relative link; the file is '' for a link inside the doc."""
    for target in re.findall(r'\]\(([^)\s]+)\)', prose(path)):
        if not re.match(r'[a-z]+:', target):
            f, _, anchor = target.partition('#')
            yield f, anchor


def headings(path): return re.findall(r'^#+ (.+)$', prose(path), re.M)


def anchors(path):
    """GitHub's anchor of every heading (a repeated one gets -1, -2, ...)."""
    seen, out = {}, set()
    for h in headings(path):
        h = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', h).replace('`', '').strip().lower()
        slug = re.sub(r'[^\w\- ]', '', h).replace(' ', '-')
        n = seen.get(slug, 0); seen[slug] = n + 1
        out.add(f'{slug}-{n}' if n else slug)
    return out


def code_files():
    return subprocess.run(['git', '-C', str(ROOT), 'ls-files', *CODE_DIRS, 'Makefile'], capture_output=True, text=True, check=True).stdout.split()


def code_text(files=None):
    files = code_files() if files is None else files
    return '\n'.join((ROOT / f).read_text(errors='replace') for f in files if (ROOT / f).is_file() and not f.endswith(('.png', '.bin', '.ttf', '.otf')))


def spans(path):
    """The inline code spans of a doc, outside fenced blocks."""
    return re.findall(r'`([^`\n]+)`', prose(path))


def is_path(s): return re.fullmatch(r'[\w.-]+(/[\w.-]+)+/?|[\w-]+\.(py|c|h|md|inc)', s) is not None and not s.endswith('.json')


def path_exists(s, code, sections, basenames=None):
    if re.fullmatch(r'\w+/\w+_tests', s): return s in sections   # a test section
    if '/' not in s:   # a bare file name: anywhere in the code dirs, or a generated file the code names
        if basenames is not None: return s in basenames or s in code
        return any((ROOT / d).rglob(s) for d in CODE_DIRS) or s in code
    return (ROOT / s.rstrip('/')).exists() or (ROOT / 'docs' / s).exists()
def is_symbol(s): return re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{3,}', s) is not None and ('_' in s or s != s.lower())


def main():
    for d in docs():
        rel = d.relative_to(ROOT)
        for target, anchor in links(d):
            to = d.parent / target if target else d
            expect(f'{rel}: link {target}{"#" + anchor if anchor else ""} resolves', to.exists() and (not anchor or to.suffix != '.md' or anchor in anchors(to)))
        for target, name in re.findall(r'\]\(([^)#\s]+\.md)\)\s+"([^"\n]+)"', prose(d)):
            to = d.parent / target
            expect(f'{rel}: section "{name}" is in {target}', to.exists() and any(name.lower() in h.lower() for h in headings(to)))
    index = (ROOT / 'docs/architecture.md').read_text()
    for m in sorted((ROOT / 'docs/modules').glob('*.md')):
        expect(f'docs/modules/{m.name} is listed in docs/architecture.md', f'modules/{m.name})' in index)
    cfiles = code_files()
    code = code_text(cfiles)
    words = set(re.findall(r'[A-Za-z_][A-Za-z0-9_]{3,}', code))
    basenames = {os.path.basename(f) for f in cfiles}
    for d in CODE_DIRS:
        for _, _, fs in os.walk(ROOT / d): basenames.update(fs)
    sys.path.insert(0, str(ROOT / 'tools'))
    import check
    sections = {t.removeprefix('patch:') for t in check.ALL_TESTS}
    for name in INSTRUCTIONS:
        p = ROOT / name
        for s in spans(p):
            s = s.strip()
            if '_/' in s or '<' in s: continue   # an abbreviation or a placeholder
            if is_path(s) and not s.startswith(('/', 'out/', 'work/', 'tree/')):
                expect(f'{name}: path `{s}` exists', path_exists(s, code, sections, basenames))
            elif is_symbol(s):
                expect(f'{name}: symbol `{s}` is still in {"/".join(CODE_DIRS)}', s in words)
        for sha in re.findall(r'git show (?:--stat )?([0-9a-f]{7,40})', p.read_text()):
            r = subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e', sha + '^{commit}'], capture_output=True)
            expect(f'{name}: commit {sha} exists', r.returncode == 0)
    branch = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', '--abbrev-ref', 'HEAD'], capture_output=True, text=True).stdout.strip()
    strict = branch == 'main' or bool(os.environ.get('M1_DOCS_STRICT'))   # feature branches may carry a handover until the squash merge
    for d in sorted((ROOT / 'docs/modules').glob('*.md')):
        for n, line in enumerate(d.read_text().splitlines(), 1):
            if PLANNING.search(line):
                msg = f'docs/modules/{d.name}:{n}: planning left in a module doc ({line.strip()[:60]})'
                if strict: expect(msg, False)
                else: print('note:', msg, '(fails on main)')
    for d in docs():
        rel = str(d.relative_to(ROOT)); cap = BUDGET.get(rel, DOC_CAP)
        expect(f'{rel}: {d.stat().st_size} bytes within the {cap} byte budget (merge or prune instead of adding)', d.stat().st_size <= cap)
    print(f'{ok} passed, {fail} failed')
    sys.exit(1 if fail else 0)


if __name__ == '__main__': main()
