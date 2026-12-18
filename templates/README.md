# Templates

You must create your own templates from screenshots of your own game window. The repo does not ship Roblox/BSS image assets. `templates/tokens/*.png` and `templates/buffs/*.png` are gitignored; only this README and the `.gitkeep` files are tracked.

## Folder layout

```
templates/
  tokens/<token_key>.png    # field token icons, native on-screen size
  buffs/<buff_key>.png      # buff-bar icons, normally resized to 38x38
```

File names must match catalog keys (common aliases are also accepted). A file whose stem is not a known key is skipped; the diagnostics line reports how many files were skipped, and unknown token keys are never sent to the planner.

### Token keys (common ones)

`red_boost`, `blue_boost`, `white_boost`, `target_practice`, `precise_mark`, `honey_mark`, `pollen_mark`, `inferno`, `flame_fuel`, `red_bomb`, `buzz_bomb`, `pollen_haze`, `fuzz_bombs`, `triangulate`, `impale`, `mark_surge`, `mind_hack`, `glitch`, `map_corruption`, `focus`, `haste`, `melody`, `baby_love`, `rage`, `token_link`, `festive_mark`, `bear_morph`, `inspire`, `coconut_combo`, `smiley`, `bloom`, `pink_petal`, `red_petal`, `scarlet_petal`, `periwinkle_petal`, `marigold_petal`, `green_petal`, `violet_petal`, `yellow_petal`, `cyan_petal`, `black_petal`, `white_petal`, `blue_petal`, `grey_petal`.

Run `python -m precise_macro calibrate list` for the authoritative list from `precise_macro/catalog.py`.

Minimum useful set for the red boost: `red_boost`, `target_practice`, `precise_mark`, `smiley`, `pink_petal`, `red_petal`, `bear_morph`, `inferno` (plus any other petals/blooms you want tracked).

### Buff keys

`red_boost`, `blue_boost`, `white_boost`, `precision`, `precise_mark`, `flame_heat`, `scorching_star`, `star_saw`, `focus`, `haste`, `melody`, `baby_love`, `rage`, `honey_mark`, `pollen_mark`, `festive_mark`, `flame_fuel`, `pollen_haze`, `bear_morph`, `inspire`, `coconut_combo`, `pink_petal`, `red_petal`, `scarlet_petal`, `periwinkle_petal`, `marigold_petal`, `green_petal`, `violet_petal`, `yellow_petal`, `cyan_petal`, `black_petal`, `white_petal`, `blue_petal`, `grey_petal`, `guiding_star`, `super_smoothie`, `field_boost`, `purple_potion`, `festive_blessing`.

The demo uses a smaller subset with generated synthetic icons; `calibrate list` shows all known names.

## Token template rules

- Capture at the same Roblox window size, camera distance and UI scale you will boost with.
- Crop tightly around the icon. Use the icon's natural pixel size — do **not** resize token templates. `vision.scales` handles small size variation at runtime.
- Solid background around the icon is fine, but cropping closer to the round token improves accuracy. PNG alpha is supported: transparent pixels below `alpha_threshold` are masked out of the match.
- One PNG per key. If a token has different art at different times, pick the most common current version.
- Keep the buff bar and hotbar outside `vision.token_roi` so they are never mistaken for field tokens.

## Buff template rules

- Crop the **icon only**, not the "x10" stack label below it. The default `inset: [0.14, 0.06, 0.86, 0.68]` ignores the bottom text area.
- Resize buff icons to `38x38` (the default `buff_bar.icon_size`), or set `icon_size` to your icon size and keep templates at that size.
- Set `buff_bar.x` and `buff_bar.y` to the top-left pixel of the first buff icon in the row. Icons are scanned left-to-right at a fixed stride of `icon_size` for up to `max_icons` slots, with `search_px` jitter.
- All templates should have the same dimensions. If threshold matching is unreliable, raise `buff_bar.threshold` slightly or lower it if buffs are missed.

## Step-by-step calibration

```powershell
# 1. Screenshot with tokens visible in your boost field
python -m precise_macro calibrate screenshot --out calibration/shot.png

# 2. Pixel grid for finding boxes
python -m precise_macro calibrate grid --image calibration/shot.png --step 50

# 3. Token crop (box x1,y1,x2,y2; do not resize)
python -m precise_macro calibrate crop --image calibration/shot.png --box 430,270,476,316 --out templates/tokens/red_boost.png

# 4. Buff crop from a screenshot with buffs active (resize to 38x38)
python -m precise_macro calibrate crop --image calibration/shot.png --box 14,42,52,80 --out templates/buffs/red_boost.png --resize 38x38

# 5. Check detection and save an annotated image
python -m precise_macro check --config config.yaml --image calibration/shot.png --out logs/debug/check.png
```

Then adjust in `config.yaml`:

- Missing tokens: lower `vision.token_threshold` slightly, add/adjust `vision.scales`, try `downscale: 1.0`, check `token_roi`.
- False token boxes: raise `token_threshold`, improve the crop, or raise `nms_iou` a little.
- Missing buffs: check `buff_bar.x`/`y`, `icon_size`, `threshold`, `search_px`, and whether the crop is 38x38.
- Wrong token positions on clicks: remember token boxes are mapped from the downscaled ROI; check the annotated image and actual click coordinates in the dry-run log.

You can also make templates with any image editor: crop the icon region, save as PNG, and place it in the right folder with the key as the file name. The `calibrate` commands just make this quicker.

## Demo templates

`python -m precise_macro demo` generates synthetic token/buff templates itself under a temporary directory (or `--workdir`). Do not copy demo templates into `templates/` for real play — they are colored letter icons for the synthetic game, not BSS art.
