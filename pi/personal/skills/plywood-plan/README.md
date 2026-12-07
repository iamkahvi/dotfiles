# Plywood Plan

[Open the live demo][demo] to see a wall-mounted shelf with an interactive 3D view, cut list, table saw diagrams, and print layout.

The demo uses this photo as its design reference.

![Reference photo of a wall-mounted shelf with a front retainer bar](assets/wall-book-ledge-reference.jpg)

## Use the skill

In Pi, run `/skill:plywood-plan` with a photo, sketch, written dimensions, or an existing plan. Specify the actual plywood thickness and sheet size if you know them.

## Output

A new plan has four files by default:

| File | Purpose |
|---|---|
| `<slug>-cuts.svg` | Full-scale CNC cut profiles |
| `<slug>-preview.svg` | Plywood layout, elevations, and assembly steps |
| `<slug>.html` | Strip map and table saw cut order |
| `<slug>-3d.html` | Interactive 3D assembly view |

You can also ask for a single offline studio or a printable shop plan. The demo shows both.

See [SKILL.md](SKILL.md) for the workflow and checks.

[demo]: https://wall-book-ledge-studio.iamkahvi.workers.dev/?w=32&d=4.25&h=10&t=0.5&s=24x48#cut-list
