---
name: plywood-plan
description: Create or revise plywood plans from photos, sketches, written dimensions, or existing files. Use for cut lists, CNC SVGs, table saw plans, interactive 3D views, and printable shop plans. Use the actual sheet size, including project panels such as 24 × 48 in. Scope is plywood sheet builds only.
---

# Plywood plan

For a new plywood plan, create these four linked files by default:

1. `<slug>-cuts.svg` — full-scale CNC outside profiles (96 SVG units per inch, closed paths only, no labels or sheet border).
2. `<slug>-preview.svg` — labeled plywood sheet nest, orthographic views, and assembly steps.
3. `<slug>.html` — cut plan webpage with a bird's-eye plywood strip map and a step-by-step bird's-eye cut order.
4. `<slug>-3d.html` — interactive 3D WebGL model with birch veneer grain, multi-ply edges, separated callout labels, explode slider, and assembly-order slider.

Scope: **plywood sheet builds only**. Use the actual sheet size, from 24 × 48 in project panels to full sheets. Do not use this workflow for solid lumber or other materials.

Read `references/design-system.md` and `references/schema.md` before you build the spec.

## New plan workflow

1. **Inspect the source.** Read the reference image, sketch, or written dimensions. Identify outside proportions, exposed ply edges, shelves, and cleats. Use butt joints unless the user asks for another joint. Note the face grain direction.
2. **Confirm ambiguous constraints.** Call `ask_user` before you calculate panel sizes whenever outside dimensions, plywood thickness, sheet size, or available tools are unclear. Keep questions focused and independent.
   - If a photo is the only source, recommend outside dimensions that match its proportions.
   - Ask for nominal vs actual plywood thickness (for example: ½ in nominal, 15/32 in, ¾ in, 23/32 in, 12 mm, or 18 mm).
   - Check whether the user has a circular saw, a table saw only, or a CNC. If the user has no circular saw, specify a store panel-saw cut or a hand-saw breakdown for Step 1.
3. **Design exact plywood geometry.** Write a JSON project spec that follows `references/schema.md`.
   - Verify every butt joint sums to the exact outside dimensions with the chosen plywood thickness.
   - Assign 3D box coordinates `[x0, x1, y0, y1, z0, z1]` with zero interior overlap.
   - Group table saw rip widths so one fence position cuts all equal-width strips.
   - Group table saw crosscut lengths so one stop-block position cuts all equal-length panels.
   - Keep rough breakdown edges in the scrap tails so every part uses a factory edge or a freshly squared cut.
4. **Generate and verify outputs.** Run the bundled builder from this skill directory:

   ```sh
   python3 /ABSOLUTE/SKILL/DIR/scripts/build_plan.py /tmp/<slug>-spec.json --out-dir "$HOME/Downloads"
   ```

   The script asserts 1-to-1 part parity across CNC, table saw, and 3D views, zero 3D box collisions, kerf fit inside the plywood sheet, minimum CNC bit clearance, and ASD-STE100 copy checks.
5. **Inspect visually in Chromium.** Do not skip visual checks.
   - Open `file://<out-dir>/<slug>.html#table-saw` with `browser_navigate` and inspect with `browser_screenshot` (`fullPage: true`). Confirm zero label overlaps on the strip map and every bird's-eye step diagram.
   - Open `file://<out-dir>/<slug>-3d.html`, inspect the default assembled view, click **Exploded view**, click one inner part, and confirm with `browser_screenshot` and `browser_console` that WebGL renders cleanly with zero console errors.
   - Fix any visual or layout issue before you finish.
6. **Open for the user.** Open the finished HTML pages in the user's browser with `/usr/bin/open` and summarize the cut order and file paths briefly.

## Revise an existing plan

1. Inspect the current files and identify the source of part dimensions. Preserve the existing file format unless the user asks for a change.
2. For a live plan, derive all views and exports from one model. Keep separate part IDs for parts with equal dimensions.
3. Check part IDs, quantities, and dimensions across the model, cut list, strip map, saw steps, checklist, and CNC export. Check sheet fit after each design change.
4. For live controls, verify the default size and one other valid size. If the plan uses URL parameters, verify that they restore the selected dimensions.

## Printable shop plan

1. Confirm the paper size and project dimensions if they are unclear. For a live plan, use the selected dimensions when the user selects Print.
2. Reuse the cut list, assembly steps, strip map, saw diagrams, and finished-parts checklist. State the project dimensions, sheet size, and stock thickness.
3. Keep stock warnings and safety notes visible. Omit interactive controls. Tell the reader to use the listed dimensions, not the diagrams.
4. Inspect the PDF at the selected paper size. Check for clipped labels, split saw steps, and blank pages.

## Live plan example

[Wall book ledge studio](https://wall-book-ledge-studio.iamkahvi.workers.dev/?w=32&d=4.25&h=10&t=0.5&s=24x48#cut-list) opens the cut list for a 32 in ledge on a 24 × 48 in panel. It shows how one model drives the 3D view, cut list, saw diagrams, CNC export, and print layout.

Use it as a reference for custom single-file plans. It is not a builder template or a required resource.

## Safety rules to include

Include only crucial, non-obvious table saw safety notes on the cut plan webpage:

- Never use the rip fence directly as a stop for crosscuts. Use a crosscut sled stop block, or clamp a clearance block to the rip fence ahead of the blade.
- Use a push block or push stick for narrow rips (2 in or narrower).
- Do not feed a full 4 × 8 ft plywood sheet solo on a table saw without firm outfeed and side support.
