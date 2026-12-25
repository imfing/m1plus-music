# AGENTS.md

Firmware mods for the Shanling M1 Plus built from official V2.3 into a TF-card `update.bin`
([README](README.md)). CLAUDE.md symlinks here. The build compiles `patch/` C into fixed-address MIPS
payloads in `demo`, `hciplayer` and `bluealsa`, applies pinned `tools/mod_*.py` edits and repacks squashfs
(rootfs <= stock size). Registries (`tools/pod_pages.py`), payload/hooks (`tools/pod.py`) and pins
(`tools/pod_pins.py`) live in Python, not C.

## What to read

Read only matching rows and needed sections (`grep -n '^## '`); never load `docs/history.md` or
whole large files.

| Work | Read |
|---|---|
| New page, setting row, hook or source file; where a registry lives | [Change recipes](docs/recipes.md) |
| Commands, worktrees, tests, formatting, releases | [Workflow](docs/workflow.md) |
| Runtime changes | [Safety](docs/modules/safety.md), [architecture](docs/architecture.md) (module index) |
| Binary searches or patches | [Payload](docs/modules/payload.md), [addresses](docs/modules/addresses.md) |
| UI changes | [UI rules](docs/modules/ui-rules.md), [UI reference](docs/ui.md), the feature's module |
| Test boundaries | [Validation](docs/modules/validation.md) |
| Install, restore, firmware | [Install](docs/install.md), [firmware](docs/firmware.md) |

## Setup and toolchain

- Run `make setup` (`uv sync --locked`, Python 3.15 `.venv`) per checkout/worktree (own `work/`, `out/`).
  `tools/paths.py` shares firmware, fonts and stock tree read-only from the main checkout.
  `make doctor` checks inputs and Unicorn JIT.
- Fresh setup needs `firmware/M1 Plus Firmware V2.3.bin` plus `tools/mod_font.py --fetch` and
  `tools/mod_wpa.py --fetch`. Always run direct Python tools via `uv run python -I`.
- Needs MIPS LLVM/LLD (`LLVM_BIN`, `LLD_BIN`; default `/opt/homebrew/opt/llvm/bin`, not Apple clang) and
  `mksquashfs` with `-tailends`. Unicorn SIGILL = sandbox blocks native JIT.
- Query stock symbols, disasm, callers, strings, UI via `uv run python -I tools/stock.py`
  (`syms`, `sym`, `addr`, `callers`, `strings`, `ui`).

## Working fast

- Start from the recipe and precedent (`git show --stat <sha>`), not searches. Edit with edit tool or
  `tools/sub.py`; no heredocs, multi-line `sed -i` or `cd X &&` chains (outside a worktree use
  `make -C <worktree>`, `git -C`). Stage explicit paths (no `-A`).
- Run builds/tests in foreground, never backgrounded or sleep-polled. Pass vars as make args
  (`make test TEST=docs`), never `VAR=value cmd` prefixes.
- Size checks ([workflow](docs/workflow.md)):
  - `make test TEST=<module>/<section>` (comma-separated or `TEST=<module>`). List: `uv run python -I tools/check.py --list`.
    Rerun failed sections only.
  - Docs-only: `make test TEST=docs`, no `make dev`.
  - `make test`/`make dev` skip instruction-budget/stress checks unless `PERF=1`; `make check`/`make accept` always run them.
  - `make dev` once after the last edit (no full `make test` first). It reuses an identical passing build
    (no `FRESH=1`). On failure: fix, rerun failed sections, one `make dev`; never loop.
- `make format` after C edits. `make test` runs `lint` (`ruff check` F/E9) only; `make dev`/`make check`
  also run `format-check`. Never run `ruff format`.
- Before `make dev`, `make check` or full `make test`, wait while `pgrep -f '[t]ools/check.py --dev'`
  matches (keep brackets, else deadlock).
- `make flash`/`make ota` never rebuild (push last passing `make dev`). Tests are Unicorn with mocked
  stock calls (not hardware proof); crop previews with `tools/peek.py`.

## Subagents

- Subagents run targeted `TEST=` sections only: never `make dev`, `make check` or full `make test`; no
  commits unless told. Caller runs `make dev` after hand-back. One fresh agent per stage (well under
  ~60 turns); handover in module doc (stripped before merge).
- Brief: worktree/branch and `make setup` done; recipe + precedent sha, files/functions, <=1 module doc
  (sections); known facts (addresses, hook numbers, names, strings) marked verified or not; exact `TEST=`
  sections incl. collateral. Ask for <=200-word hand-back (files, pass/fail, deviations); don't paste these rules.

## Rules

- Never execute extracted firmware or reference-clone code; clone references outside the repo. Credit
  borrowed code in file headers/module docs and q2-pod in README acknowledgements.
- Pin every binary edit and fail on mismatch. Hooks fall back to stock. A pinned boot-reachable hook
  doing bounded work and falling back is an approved path.
- Never widen global paint scope (only palette's three hooks, [accent](docs/modules/accent.md)) or
  main-loop scope. Keep crash guard and `/mnt/mmc/m1plus-off` kill switch. Never write bootloader or recovery kernel.
- UI bug fixes need a reproducer (test or capture); look-only tweaks need a preview. Previews use the
  shared layout/text model and built font (`make preview`).
- Keep widget names. Hidden widgets are also made insensitive.
- Feature branches leave `VERSION` (`tools/build.py`), goldens (`test/golden.sha256`) and
  `docs/history.md` unchanged (integration owns them: bump, `make check`, `make accept`).
- No compatibility flags or old-package-only paths. Exception: on a released settings record format
  change, also read the last released format to keep user settings (mark temporary, drop later).
- Bluetooth work only for approved features ([Bluetooth](docs/modules/bluetooth.md)). `hciplayer` is
  patched only for PEQ, Mono / Crossfeed, Crossfade, the read-only VU tap, the read-only radio ICY
  metadata tap, the non-MQA probe skip and the Bluetooth skip drop
  (docs/modules/{peq,stereo,crossfade,vu,radio,mqa}.md). Any other Bluetooth or `hciplayer`
  change needs a decision first.
- Module docs state current behaviour, interfaces, constraints, sources (plus known gaps, brief
  "possible improvements"). Leave no planning on main: no handover, phases, decision logs,
  "not done"/next steps, device-test status, history or test inventories (`TEST=docs` rejects such headings on main).

## Keeping instructions current

- New registries, touchpoints or recurring steps update [recipes](docs/recipes.md) in the same commit
  (removals delete its lines).
- Merge or replace rules instead of appending: `make test TEST=docs` (`test/docs.py`) checks byte budgets,
  links, module index and named paths/symbols/commits here, in `docs/workflow.md` and in `docs/recipes.md`.
