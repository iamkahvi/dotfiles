# Design system

All pages and diagrams share one warm birch-and-cream studio aesthetic.

## Palette

| Token | Hex | Role |
|---|---|---|
| Page background | `#f4efe6` | Outer canvas background |
| Card surface | `#fffdf9` | Panels, SVG backgrounds, sidebar |
| Plywood fill | `#e9cfa5` | Active kept parts |
| Plywood stroke | `#785939` | Part outlines and wood accents |
| Offcut fill | `#f3e6cf` | Uncut panel or spare half sheet |
| Scrap fill | `#e7e1d7` | Waste tails and glue-block scrap |
| Cavity shade | `#a98057` | Recessed cubby shadows in elevations |
| Saw table | `#ded9cf` | Cast-iron table saw top |
| Rip fence | `#3c3832` | Steel rip fence and straightedge |
| Crosscut sled | `#f1e8d9` | Sled base with `#786248` rear fence |
| Stop & highlight | `#275b84` | Stop blocks, push blocks, selected 3D part |
| Blade & kerf | `#b3261e` | Saw blade, cut lines, safety accent |
| Primary ink | `#232018` | Headings, labels, feed arrows |
| Accent button | `#503721` | Primary links, step badges, active view buttons |

## Bird's-eye diagram rules

- Use uniform scale within each technical diagram so squares look square.
- Orient all table saw views with the operator at the bottom and outfeed at the top (`Outfeed ↑`, `Operator`).
- Place the rip fence to the right of the blade for rip cuts. Place the dimension callout above the top fence rail in clean white space.
- Remove the rip fence for all crosscut diagrams. Show a crosscut sled, a blue stop block clamped left of the blade, and two push arrows away from the blade slot.
- Show a push block icon on any rip cut of 2 in or narrower.
- Keep zero overlap between labels, dimension bars, and cut lines. Use leader lines for narrow parts.

## 3D model rules

- Render flat faces with warm procedural birch veneer grain and cut edges with 5-ply dark-and-light stripes along the stock thickness axis.
- Keep the 3D table unobstructed at center screen. Route part labels to clean left and right callout columns with SVG leader lines and anchor dots.
- Dim unselected parts to a translucent warm ghost (`alpha 0.45`) with visible edge outlines (`alpha 0.42`) when a user clicks or hovers a part.
- Provide preset camera buttons (`Photo angle`, `Face A`, `Face B`, `Back`, `Underside`), an **Exploded view** toggle, an **Explode parts** slider, and an **Assembly order** slider.

## Copy rules (ASD-STE100)

- Use active voice and short sentences (20 words or fewer for steps, 25 words or fewer for descriptions).
- Use no `-ing` verb forms, no contractions, no idioms, and no exclamation points.
- State stock thickness assumptions plainly (for example: "Measure the plywood first. These widths assume exact ½ in stock.").
