"""Default game knowledge: token classes, buff timers and template aliases.

Mechanics come from the Bee Swarm Simulator Wiki and community red-boost guides.
See docs/RESEARCH.md for sources and for the parts that are configurable.
"""

from __future__ import annotations

from .models import BuffSpec, TokenSpec


# Token categories:
#   boost      - counts toward Scorching Star (every 30th boost token)
#   battle     - counts toward X-Flame (every 25th battle token while off cooldown)
#   target     - Precise Bee Target Practice (also a battle token)
#   mark       - marks placed on the field
#   buff       - normal buff token
#   hold       - buff token that should wait for Scorching Star
#   lineup     - Smiley / lineup token
#   petal      - bloom petal
#   bloom      - whole bloom
#   support    - useful utility token
#   other      - small bonus


def _spec(
    key: str,
    label: str,
    category: str,
    base: float,
    *,
    buff: str | None = None,
    stacks: int = 1,
    counts: tuple[str, ...] = (),
    hold: bool = False,
    needs_pink: bool = False,
    ignore_zones: bool = False,
    field_mark: bool = False,
    life: float = 8.0,
    min_conf: float = 0.62,
) -> TokenSpec:
    return TokenSpec(
        key=key,
        label=label,
        category=category,
        base_priority=base,
        min_confidence=min_conf,
        buff=buff,
        buff_stacks=stacks,
        counts=counts,
        hold_for_scorch=hold,
        needs_pink_petal=needs_pink,
        ignore_target_zones=ignore_zones,
        is_field_mark=field_mark,
        token_life_s=life,
    )


TOKENS: dict[str, TokenSpec] = {
    # --- boost tokens -----------------------------------------------------
    "red_boost": _spec("red_boost", "Red Boost", "boost", 74, buff="red_boost", counts=("boost",), life=4),
    "blue_boost": _spec("blue_boost", "Blue Boost", "boost", 56, buff="blue_boost", counts=("boost",), life=4),
    "white_boost": _spec("white_boost", "White Boost", "boost", 56, buff="white_boost", counts=("boost",), life=4),
    # --- Precise Bee ------------------------------------------------------
    "target_practice": _spec(
        "target_practice", "Target Practice", "target", 86, counts=("battle",), life=8, min_conf=0.6
    ),
    "precise_mark": _spec(
        "precise_mark", "Precise Mark", "mark", 90, buff="precise_mark", field_mark=True, life=8, min_conf=0.6
    ),
    "honey_mark": _spec("honey_mark", "Honey Mark", "mark", 62, buff="honey_mark", life=8),
    "pollen_mark": _spec("pollen_mark", "Pollen Mark", "mark", 54, buff="pollen_mark", life=8),
    # --- battle tokens (X-Flame fuel) ------------------------------------
    "inferno": _spec("inferno", "Inferno", "battle", 64, counts=("battle",)),
    "flame_fuel": _spec("flame_fuel", "Flame Fuel", "battle", 58, buff="flame_fuel", counts=("battle",)),
    "red_bomb": _spec("red_bomb", "Red Bomb", "battle", 42, counts=("battle",), life=5),
    "buzz_bomb": _spec("buzz_bomb", "Buzz Bomb", "battle", 38, counts=("battle",), life=5),
    "pollen_haze": _spec("pollen_haze", "Pollen Haze", "battle", 52, counts=("battle",)),
    "fuzz_bombs": _spec("fuzz_bombs", "Fuzz Bombs", "battle", 46, counts=("battle",)),
    "triangulate": _spec("triangulate", "Triangulate", "battle", 56, counts=("battle",)),
    "impale": _spec("impale", "Impale", "battle", 34, counts=("battle",)),
    "mark_surge": _spec("mark_surge", "Mark Surge", "battle", 58, counts=("battle",)),
    "mind_hack": _spec("mind_hack", "Mind Hack", "battle", 36, counts=("battle",)),
    "glitch": _spec("glitch", "Glitch", "battle", 42, counts=("battle",), life=10),
    "map_corruption": _spec("map_corruption", "Map Corruption", "battle", 40, counts=("battle",), life=10),
    # --- regular buff tokens ---------------------------------------------
    "focus": _spec("focus", "Focus", "buff", 46, buff="focus", life=8),
    "haste": _spec("haste", "Haste", "buff", 44, buff="haste", life=8),
    "melody": _spec("melody", "Melody", "buff", 50, buff="melody", life=8),
    "baby_love": _spec("baby_love", "Baby Love", "buff", 54, buff="baby_love", life=8),
    "rage": _spec("rage", "Rage", "buff", 48, buff="rage", life=8),
    "token_link": _spec("token_link", "Token Link", "support", 68, life=8),
    "pollen_haze_buff": _spec("pollen_haze_buff", "Pollen Haze Buff", "buff", 38, buff="pollen_haze", life=8),
    "festive_mark": _spec("festive_mark", "Festive Mark", "mark", 46, buff="festive_mark", life=8),
    # --- buffs that wait for Scorching Star ------------------------------
    "bear_morph": _spec(
        "bear_morph", "Bear Morph", "hold", 58, buff="bear_morph", counts=("battle",), hold=True, life=15
    ),
    "inspire": _spec("inspire", "Inspire", "hold", 52, buff="inspire", hold=True, life=8),
    "coconut_combo": _spec(
        "coconut_combo", "Coconut Combo", "hold", 66, buff="coconut_combo", stacks=10, hold=True, life=10
    ),
    "smiley": _spec(
        "smiley",
        "Smiley",
        "lineup",
        44,
        hold=True,
        needs_pink=True,
        ignore_zones=False,
        life=5,
        min_conf=0.58,
    ),
    # --- blooms and petals ------------------------------------------------
    "bloom": _spec("bloom", "Bloom", "bloom", 112, life=20, min_conf=0.58),
    "pink_petal": _spec(
        "pink_petal", "Pink Petal", "petal", 98, buff="pink_petal", life=10, min_conf=0.58
    ),
    "red_petal": _spec(
        "red_petal", "Red Petal", "petal", 92, buff="red_petal", life=10, min_conf=0.58
    ),
    "scarlet_petal": _spec("scarlet_petal", "Scarlet Petal", "petal", 64, buff="scarlet_petal"),
    "periwinkle_petal": _spec("periwinkle_petal", "Periwinkle Petal", "petal", 68, buff="periwinkle_petal"),
    "marigold_petal": _spec("marigold_petal", "Marigold Petal", "petal", 72, buff="marigold_petal"),
    "green_petal": _spec("green_petal", "Green Petal", "petal", 54, buff="green_petal"),
    "violet_petal": _spec("violet_petal", "Violet Petal", "petal", 58, buff="violet_petal"),
    "yellow_petal": _spec("yellow_petal", "Yellow Petal", "petal", 38, buff="yellow_petal"),
    "cyan_petal": _spec("cyan_petal", "Cyan Petal", "petal", 26, buff="cyan_petal"),
    "black_petal": _spec("black_petal", "Black Petal", "petal", 28, buff="black_petal"),
    "white_petal": _spec("white_petal", "White Petal", "petal", 34, buff="white_petal"),
    "blue_petal": _spec("blue_petal", "Blue Petal", "petal", 20, buff="blue_petal"),
    "grey_petal": _spec("grey_petal", "Grey Petal", "petal", 34, buff="grey_petal"),
}


def _buff(
    key: str,
    label: str,
    duration: float,
    max_stacks: int = 1,
    *,
    target: float = 0.0,
    margin: float = 2.5,
    stack_refresh: bool = True,
    positional: bool = False,
) -> BuffSpec:
    return BuffSpec(
        key=key,
        label=label,
        duration_s=duration,
        max_stacks=max_stacks,
        target_uptime=target,
        refresh_margin_s=margin,
        stack_refresh=stack_refresh,
        depends_on_position=positional,
    )


BUFFS: dict[str, BuffSpec] = {
    # Core red-boost buffs
    "red_boost": _buff("red_boost", "Red Boost x10", 15, 10, target=0.93, margin=3.2),
    "blue_boost": _buff("blue_boost", "Blue Boost", 15, 10, target=0.0, margin=3.2),
    "white_boost": _buff("white_boost", "White Boost", 15, 10, target=0.0, margin=3.2),
    "precision": _buff("precision", "Precision x10", 60, 10, target=0.86, margin=6.0),
    "precise_mark": _buff("precise_mark", "Precise Mark x3", 22, 3, target=0.8, margin=4.0, positional=True),
    "flame_heat": _buff("flame_heat", "Flame Heat", 20, 1, target=0.55, margin=4.0, positional=True),
    "scorching_star": _buff("scorching_star", "Scorching Star", 45, 1, target=0.2, margin=0.0, stack_refresh=False),
    "star_saw": _buff("star_saw", "Star Saw", 30, 1, target=0.75, margin=2.0),
    # Ability buffs seen in the buff bar
    "focus": _buff("focus", "Focus", 20, 10, target=0.45, margin=3.5),
    "haste": _buff("haste", "Haste", 20, 10, target=0.55, margin=3.0),
    "melody": _buff("melody", "Melody", 20, 3, target=0.55, margin=3.0),
    "baby_love": _buff("baby_love", "Baby Love", 30, 3, target=0.5, margin=3.5),
    "rage": _buff("rage", "Rage", 20, 3, target=0.45, margin=3.0),
    "honey_mark": _buff("honey_mark", "Honey Mark x3", 22, 3, target=0.45, margin=3.5, positional=True),
    "pollen_mark": _buff("pollen_mark", "Pollen Mark x3", 22, 3, target=0.3, margin=3.5, positional=True),
    "festive_mark": _buff("festive_mark", "Festive Mark", 22, 1, target=0.2, margin=3.0, positional=True),
    "flame_fuel": _buff("flame_fuel", "Flame Fuel", 15, 1, target=0.15, margin=2.0),
    "pollen_haze": _buff("pollen_haze", "Pollen Haze", 10, 1, target=0.0, margin=2.0),
    # Delayed buffs
    "bear_morph": _buff("bear_morph", "Bear Morph", 30, 3, target=0.25, margin=3.0),
    "inspire": _buff("inspire", "Inspire", 5, 51, target=0.2, margin=1.0),
    "coconut_combo": _buff("coconut_combo", "Coconut Combo", 30, 100, target=0.2, margin=0.0),
    # Petals (10 second stacks, up to 100)
    "pink_petal": _buff("pink_petal", "Pink Petal", 10, 100, target=0.3, margin=2.0),
    "red_petal": _buff("red_petal", "Red Petal", 10, 100, target=0.7, margin=2.0),
    "scarlet_petal": _buff("scarlet_petal", "Scarlet Petal", 10, 100, target=0.35, margin=2.0),
    "periwinkle_petal": _buff("periwinkle_petal", "Periwinkle Petal", 10, 100, target=0.2, margin=2.0),
    "marigold_petal": _buff("marigold_petal", "Marigold Petal", 10, 100, target=0.2, margin=2.0),
    "green_petal": _buff("green_petal", "Green Petal", 10, 100, target=0.2, margin=2.0),
    "violet_petal": _buff("violet_petal", "Violet Petal", 10, 100, target=0.2, margin=2.0),
    "yellow_petal": _buff("yellow_petal", "Yellow Petal", 10, 100, target=0.1, margin=2.0),
    "cyan_petal": _buff("cyan_petal", "Cyan Petal", 10, 100, target=0.0, margin=2.0),
    "black_petal": _buff("black_petal", "Black Petal", 10, 100, target=0.0, margin=2.0),
    "white_petal": _buff("white_petal", "White Petal", 10, 100, target=0.0, margin=2.0),
    "blue_petal": _buff("blue_petal", "Blue Petal", 10, 100, target=0.0, margin=2.0),
    "grey_petal": _buff("grey_petal", "Grey Petal", 10, 100, target=0.0, margin=2.0),
    # Items and other buff-bar entries
    "guiding_star": _buff("guiding_star", "Guiding Star", 600, 1, target=0.5, margin=0.0, stack_refresh=False),
    "super_smoothie": _buff("super_smoothie", "Super Smoothie", 1200, 1, target=0.58, margin=0.0, stack_refresh=False),
    "field_boost": _buff("field_boost", "Field Boost", 900, 1, target=0.38, margin=0.0, stack_refresh=False),
    "purple_potion": _buff("purple_potion", "Purple Potion", 900, 1, target=0.2, margin=0.0, stack_refresh=False),
    "festive_blessing": _buff("festive_blessing", "Festive Blessing", 300, 1, target=0.1, margin=0.0, stack_refresh=False),
}


# The buffs that the field-marks model also owns when no buff-bar template is installed.
FIELD_MARK_BUFF = "precise_mark"

TOKEN_ALIASES: dict[str, str] = {
    "redboost": "red_boost",
    "blueboost": "blue_boost",
    "whiteboost": "white_boost",
    "target": "target_practice",
    "targetpractice": "target_practice",
    "precision": "target_practice",
    "precisemark": "precise_mark",
    "honeymark": "honey_mark",
    "pollenmark": "pollen_mark",
    "inferno": "inferno",
    "flamefuel": "flame_fuel",
    "redbomb": "red_bomb",
    "buzzbomb": "buzz_bomb",
    "pollenhaze": "pollen_haze",
    "fuzzbombs": "fuzz_bombs",
    "triangulate": "triangulate",
    "impale": "impale",
    "marksurge": "mark_surge",
    "mindhack": "mind_hack",
    "glitch": "glitch",
    "mapcorruption": "map_corruption",
    "tokenlink": "token_link",
    "bear": "bear_morph",
    "bearmorph": "bear_morph",
    "coconut": "coconut_combo",
    "coconutcombo": "coconut_combo",
    "smile": "smiley",
    "smiley": "smiley",
    "pink": "pink_petal",
    "pinkpetal": "pink_petal",
    "redpetal": "red_petal",
    "scarlet": "scarlet_petal",
    "scarletpetal": "scarlet_petal",
    "periwinkle": "periwinkle_petal",
    "periwinklepetal": "periwinkle_petal",
    "marigold": "marigold_petal",
    "marigoldpetal": "marigold_petal",
    "greenpetal": "green_petal",
    "violetpetal": "violet_petal",
    "yellowpetal": "yellow_petal",
    "cyanpetal": "cyan_petal",
    "blackpetal": "black_petal",
    "whitepetal": "white_petal",
    "bluepetal": "blue_petal",
    "greypetal": "grey_petal",
    "graypetal": "grey_petal",
    "baby": "baby_love",
    "babylove": "baby_love",
    "guide": "guiding_star",
    "guidingstar": "guiding_star",
    "scorch": "scorching_star",
    "scorchingstar": "scorching_star",
    "starsaw": "star_saw",
    "smoothie": "super_smoothie",
    "supersmoothie": "super_smoothie",
    "purplepotion": "purple_potion",
    "fieldboost": "field_boost",
    "festiveblessing": "festive_blessing",
    "festivemark": "festive_mark",
}


def normalize_template_name(stem: str) -> str:
    return "".join(ch for ch in stem.lower().strip() if ch.isalnum())


def token_key_for_template(stem: str) -> str | None:
    """Map a template filename to a known token key or alias."""
    norm = normalize_template_name(stem)
    if norm in TOKENS:
        return norm
    return TOKEN_ALIASES.get(norm)


def buff_key_for_template(stem: str) -> str | None:
    norm = normalize_template_name(stem)
    if norm in BUFFS:
        return norm
    mapped = TOKEN_ALIASES.get(norm)
    if mapped in BUFFS:
        return mapped
    return None
