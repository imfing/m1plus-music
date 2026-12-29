# AGENTS.md

Firmware mods for the Shanling M1 Plus, built from official V2.3 and packaged as a TF-card
`update.bin` ([README](README.md)). Personal workflow preferences are not here: read
`AGENTS.local.md` in the main checkout when it exists (never committed).

## What to read

Read only the rows that match the task, and in each file only the sections you need
(`grep -n '^## '` first).

| Work | Read |
|---|---|
| New page, setting row, hook or source file; where a registry lives | [Change recipes](docs/recipes.md) |
| Commands, worktrees, tests, formatting, commits, releases | [Workflow](docs/workflow.md) |
| Runtime changes, hooks, Bluetooth, `hciplayer` | [Safety](docs/modules/safety.md) |
| Binary searches or patches | [Payload](docs/modules/payload.md), [addresses](docs/modules/addresses.md) |
| UI changes | [UI](docs/ui.md), [UI rules](docs/modules/ui-rules.md), [LVGL pages](docs/modules/lvgl.md) |
| A feature | Its module doc, from the index in [architecture](docs/architecture.md) |
| Test boundaries | [Validation](docs/modules/validation.md) |
| Install, restore, firmware | [Install](docs/install.md), [firmware](docs/firmware.md) |

## Safety

- Never execute extracted firmware or code from a reference clone. Clone references outside the repo.
- Pin every binary edit and fail on a mismatch. Hooks fall back to stock. A pinned
  boot-reachable hook that does bounded work and falls back is an approved path.
- Never widen the global paint scope (only the palette's three hooks,
  [accent](docs/modules/accent.md)) or the main-loop scope. Keep the crash guard and the
  `/mnt/mmc/m1plus-off` kill switch. Never write the bootloader or the recovery kernel.
- Bluetooth and `hciplayer` are patched only for the features listed in
  [safety](docs/modules/safety.md#bluetooth-and-hciplayer). Anything else needs a decision first.

## Code

- Work on a branch in a worktree, never on `main`. Feature branches leave `VERSION`, goldens and
  history unchanged; integration owns them.
- Two UIs only: Shanling's stock pages and our LVGL pages. No new AWTK pages, and no AWTK fallback
  behind an LVGL page.
- A UI change works in Dark and Light. Something "like X" shares X's code instead of imitating it.
- UI bug fixes need a reproducer (a test or a capture); look-only tweaks need a preview.
- A regression test must fail without its fix: check that once.
- Never rename or delete a stock widget. Hidden widgets are also made insensitive.
- State about library items lives on the card (`/mnt/mmc/.m1plus/`), device settings in `/mnt/data/m1plus/`.
- No compatibility flags, and no code paths that exist only for old packages. Exception: when a
  released settings record changes format, the loader also reads the last released format; mark it
  temporary and drop it a few releases later.
- Deleting dead code: list the files and symbols first, then delete only those.
- Comments say what the code cannot: why, constraints, stock behaviour, thread and lock rules. No
  copyright headers, credits, banner lines or history.

## Docs

- The code is the source. Don't copy into docs what drifts with it (constants, geometry, signatures,
  call chains, exhaustive lists): name the file or symbol. Write down why, constraints, stock
  behaviour, file formats and limits.
- One owner per fact, a link elsewhere. Module docs describe the present: no planning, history,
  decision logs, credits, test inventories or device-test status.
- User-visible changes update the manual's chapters ([manual](docs/manual/README.md)), the only user guide text.
- A change that adds a registry, a touchpoint or a recurring step updates [recipes](docs/recipes.md) in
  the same commit. A removal deletes its doc lines.
- A new rule here replaces or merges into an existing one. `make test TEST=docs` checks size budgets,
  links and anchors, the module index, and the names used here, in workflow.md and in recipes.md.
- When a budget fails, and at every release, prune this file, workflow.md, recipes.md and the module
  docs changed since the last tag.
