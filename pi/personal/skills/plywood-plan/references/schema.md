# Project spec JSON schema

Pass a JSON file with this structure to `scripts/build_plan.py`. All measurements are in inches.

```json
{
  "slug": "plywood-cubby",
  "title": "Plywood cubby table",
  "subtitle": "15 × 15 × 26 in · ½ in plywood",
  "overall": { "width": 15.0, "depth": 15.0, "height": 26.0 },
  "stock": {
    "thickness": 0.5,
    "thickness_label": "½ in",
    "sheet_width": 48.0,
    "sheet_length": 96.0,
    "kerf": 0.125,
    "cnc_gap": 0.75,
    "cnc_margin": 1.0
  },
  "groups": ["Lower cubby", "Divider & top", "Upper cubby"],
  "face_markers": [
    { "id": "faceA", "text": "Face A · Upper open side", "pos": [0.0, -13.4, 14.5] },
    { "id": "faceB", "text": "Face B · Lower open side", "pos": [14.5, -13.4, 0.0] }
  ],
  "assembly_steps": [
    "Fit the lower back between the two lower walls.",
    "Glue the top to the upper assembly."
  ],
  "elevations": [
    { "title": "Face A · Upper open side", "axis": "z", "clear_label": "7 in clear", "clear_y": [18.5, 25.5] },
    { "title": "Face B · Lower open side", "axis": "x", "clear_label": "15 in clear", "clear_y": [3.0, 18.0] }
  ],
  "parts": [
    {
      "id": "lower-wall-a",
      "name": "Lower wall · Face A",
      "short": "Lower wall A",
      "group": "Lower cubby",
      "strip": "Strip A",
      "dim_label": "15 × 18 in",
      "cut_w": 15.0,
      "cut_h": 18.0,
      "box": [0.0, 15.0, 0.0, 18.0, 14.5, 15.0],
      "thick_axis": "z",
      "explode": [0.0, -1.5, 6.5],
      "fit": "Sits flush on Face A. Its side edge shows on the left of Face B."
    }
  ],
  "table_saw": {
    "intro": "Rip all strips first, then crosscut parts that share a length.",
    "safety": "Never use the rip fence directly as a stop for crosscuts.",
    "active_length": 48.0,
    "breakdown_label": "Step 1 cut · 48 in",
    "strips": [
      {
        "id": "A",
        "width": 15.0,
        "width_label": "15 in",
        "cuts": [
          { "part_id": "lower-wall-a", "label": "Lower wall · Face A", "dim": "15 × 18", "length": 18.0 }
        ]
      }
    ],
    "steps": [
      {
        "num": 1,
        "type": "breakdown",
        "title": "Break down the sheet",
        "setup": "Store saw or hand saw · 48 in",
        "cut_at": 48.0,
        "tool_mode": "rough",
        "note": "Rough cut · lands in scrap tails",
        "bullets": ["Ask the store to cut the 48 × 96 in sheet at 48 in on a panel saw."],
        "yield": "One 48 × 48 in active half sheet with three factory edges."
      },
      {
        "num": 2,
        "type": "rip",
        "title": "Rip two 15 in strips (A and B)",
        "setup": "Rip fence · 15 in",
        "panel_width": 48.0,
        "panel_length": 48.0,
        "rip_width": 15.0,
        "rip_label": "15 in",
        "passes": 2,
        "strip_labels": ["Strip A", "Strip B"],
        "leftover_label": "17¾ in",
        "leftover_sub": "left",
        "footer": "2 passes · lock fence once",
        "push_block": false,
        "bullets": ["Lock the rip fence at 15 in."],
        "yield": "Strip A (15 × 48 in) and Strip B (15 × 48 in)."
      },
      {
        "num": 5,
        "type": "crosscut",
        "title": "Crosscut three 18 in lower walls",
        "setup": "Sled stop · 18 in",
        "cut_length": 18.0,
        "strip_width": 15.0,
        "rem_right": 29.875,
        "stop_label": "18 in",
        "part_label": "Lower wall",
        "dim_label": "15 × 18 in",
        "badge": "3 cuts: A ×2, C ×1",
        "is_final_scrap": false,
        "bullets": ["Move the rip fence away, and set the crosscut sled stop to 18 in."],
        "yield": "Three 18 in walls."
      }
    ]
  }
}
```

## Required invariants enforced by `build_plan.py`

- Each part in `parts` has exact thickness `stock.thickness` along `thick_axis`, and its other two dimensions match `(cut_w, cut_h)`.
- No two 3D boxes overlap in interior volume.
- The multiset of `(strip.width, cut.length)` across `table_saw.strips` matches `parts` 1-to-1.
- Total strip widths plus kerfs fit inside `stock.sheet_width`. Each strip's total cut lengths plus kerfs fit inside `table_saw.active_length`.
- All CNC cut profiles fit inside `stock.sheet_width × stock.sheet_length` with at least `stock.cnc_margin` border and `stock.cnc_gap` clearance between parts.
- All user-visible prose passes ASD-STE100 checks (no `-ing` words, no contractions, no exclamation marks, step bullets 20 words or fewer).

## Shared blanks and bevels

The bundled builder assumes rectangular parts and one CNC profile per part. It does not validate shared blanks or bevel geometry. Use a custom plan for those cases.

If two French cleat halves share one blank, map the blank to both finished part IDs. Check the 45° bevel, kerf, and end trim separately. Do not export the finished halves as extra CNC profiles.
