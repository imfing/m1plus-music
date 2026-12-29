# Documentation

## Guides

| Guide | Use it for |
|---|---|
| [Install](install.md) | Prepare the card, update the player, disable the mod or restore stock |
| [User guide](guide.md) | Use the player: eleven chapters, also built as the PDF |
| [Development](workflow.md) | Set up uv, build, test, format and prepare releases |
| [Manual build](manual/README.md) | Edit the chapters, build the PDF and its screenshots |

## References

| Reference | Contents |
|---|---|
| [Change recipes](recipes.md) | Checklists for a new page, setting row, hook or source file; where each registry lives |
| [Architecture](architecture.md) | Build overview and the index of every module doc |
| [UI](ui.md) | The two UIs, where their rules are, how to see a change |
| [Firmware](firmware.md) | Stock hashes, updater behaviour, partitions and space recovery |
| [History](history.md) | Milestones, device findings and lessons |
| [Payload](modules/payload.md) | Segment layout, trampolines, stock calls and hooks |
| [Addresses](modules/addresses.md) | Stock symbols, offsets and record layouts |
| [Safety](modules/safety.md) | Allowed entry points and required invariants |
| [Validation](modules/validation.md) | Test boundaries and what they prove |

Read the relevant module doc before changing a feature.

## Source layout

| Directory | Contents |
|---|---|
| `tools/` | Host build, validation, assets, previews and binary analysis |
| `patch/` | Runtime C payload, stock offsets and linker script; `patch/lvgl/` draws our pages |
| `test/` | MIPS/host tests and package goldens |
| `assets/` | Fonts, icon sources, boot logo and wallpaper |

Use `tools/pod.py` for current pins and sources.
