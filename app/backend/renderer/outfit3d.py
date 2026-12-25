"""Dress the 3D mannequin like a game character (plan 19, v6).

Every item type wears a modelled 3D garment (MakeHuman CC0 / CC-BY clothes
in app/infra/clothes, bound to the body through .mhclo in rest pose and
deformed with Anny's bone skinning / rotated frames so offsets follow bent
limbs). The item's photo is taken apart (fabric.py) into an illumination-
flattened base colour, period-aligned seamless tile (mapped at real-world
scale on native 360-degree UVs) and/or unmixed print decals (faded smoothly
to the front). Local BVH/SDF push-out (no cloth simulation) + 360-degree
occlusion and dynamic body-skin hiding eliminate clipping in both the still
render and the baked GLB 3D viewer.
"""
import os
import tempfile
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

import numpy as np

from app.backend.common import layering
from app.backend.renderer import collision, dress, fabric, glb, mhclo, shading, shape, trims

CLOTHES = Path(os.getenv("CLOTHES", "/clothes"))

# Every table by type below is read with `layering.lookup`: a type that isn't
# listed uses its parent's entry (turtleneck -> sweater), None opts out.
def _both(model: str) -> tuple:
    return model, model


_LONG_TEE = _both("mindfront_knitted_sweater_02")   # plain crew neck, long sleeves
_SHIRT = _both("elvs_male_shirt_untucked_bd1")
_JACKET = ("toigo_male_jacket", "toigo_female_jacket")
_DOUBLE = ("toigo_male_blazer_double", "toigo_female_blazer_double")
_FIELD = ("elvs_emt_uniform_jacket_male", "elvs_emt_uniform_jacket_female")
_COAT = _both("punkduck_winter_coat")
_SUIT = _both("culturalibre_hero_suit_1")            # skin-tight, high neck to ankles
_WOOL = _both("toigo_wool_pants")
_CLASSIC = _both("punkduck_male_classic_jeans")
_SHIFT = _both("toigo_shift_dress")
_BIKER = ("mindfront_shoes_biker_boots_male", "mindfront_shoes_biker_boots_female")

# item type -> (model for men, model for women); None: not drawn (nothing close enough)
MODEL = {
    # --- tops
    **dict.fromkeys(["t_shirt", "blouse"], ("elvs_crude_t-shirt_male", "joepal_crude_t-shirt_female")),
    **dict.fromkeys(["tank_top", "undershirt"], _both("mindfront_tank_top_01")),
    "camisole": _both("punkduck_spaghetti_strap_tank_top"),
    "crop_tank": _both("punkduck_sleeveless_crop_top"),
    "muscle_tee": _both("elvs_male_tankshirt1"),
    "halter_top": _both("toigo_turtleneck_halter_top"),
    "tube_top": _both("punkduck_tube_top"),
    "corset": _both("toigo_bodice-style_top"),
    "compression_top": _SUIT,
    "bra": _both("joepal_plain_bra"),
    "sports_bra": _both("punkduck_sport_bra"),
    "polo": _both("namuhekam_male_polo_shirt"),
    "shirt": _SHIRT,
    "pajama_top": _SHIRT,
    **dict.fromkeys(["long_sleeve_polo", "rugby_shirt"], _LONG_TEE),
    "tunic": _both("elvs_male_boho_top1"),
    **dict.fromkeys(["long_sleeve_tee", "raglan_tee", "henley", "thermal_top", "pussy_bow_blouse", "silk_blouse",
                     "wrap_top"], _LONG_TEE),
    "peasant_blouse": _both("elvs_ruffle_sleeve_peasant_blouse_1"),
    "ruffle_blouse": _both("punkduck_retro_top"),
    "off_shoulder_top": _both("punkduck_off-shoulder_long-sleeve_top"),
    "hoodie": _LONG_TEE,                              # its hood, pouch and cords are pieces (TRIMS)
    "zip_hoodie": _both("elvs_hooded_sweat_jacket1"),
    **dict.fromkeys(["sweater", "sweatshirt"], _LONG_TEE),
    "cable_knit": _both("toigo_fisherman_sweater"),
    "fair_isle_sweater": _both("mindfront_lusekofta"),
    "cardigan": _both("mindfront_cardigan_long_open_front"),
    **dict.fromkeys(["kimono", "bathrobe"], _both("mindfront_kimono")),
    # --- outerwear; jackets are cut out of suits (app/infra/clothes/split_parts.py)
    "blazer": ("toigo_male_blazer", "toigo_female_blazer"),
    **dict.fromkeys(["double_breasted_blazer", "peacoat"], _DOUBLE),
    "tuxedo_jacket": ("toigo_dinner_jacket", "toigo_female_blazer"),
    **dict.fromkeys(["jacket", "denim_jacket", "leather_jacket", "bomber", "gilet", "puffer"], _JACKET),
    **dict.fromkeys(["field_jacket", "rain_jacket", "ski_jacket", "parka"], _FIELD),
    "utility_vest": ("mindfront_tactical_vest_male", "mindfront_tactical_vest_female"),
    **dict.fromkeys(["coat", "trench", "long_puffer"], _COAT),
    "poncho": _both("mindfront_cardigan_long_open_front"),
    # --- bottoms
    "jeans": ("punkduck_male_classic_jeans", "elvs_jeans_straight_leg"),
    "skinny_jeans": _both("punkduck_female_tight_jeans"),
    "straight_jeans": _both("elvs_jeans_straight_leg"),
    **dict.fromkeys(["wide_leg_jeans", "baggy_jeans"], _CLASSIC),
    **dict.fromkeys(["bootcut_jeans", "flared_jeans", "flared_trousers"], _both("elvs_jeans_bootcut")),
    "trousers": _WOOL,
    "cigarette_trousers": _both("mindfront_female_trousers_1"),
    **dict.fromkeys(["wide_leg_trousers", "culottes"], _both("elvs_gored_elephant_pants")),
    "harem_pants": _both("toigo_harem_pants"),
    "chinos": ("mindfront_male_trousers_2", "mindfront_female_trousers_1"),
    **dict.fromkeys(["cargo_pants", "work_pants", "ski_pants"],
                    ("elvs_emt_uniform_pants_male", "elvs_emt_uniform_pants_female")),
    "sweatpants": _both("mindfront_male_trousers_1"),
    "pajama_pants": _WOOL,
    **dict.fromkeys(["leggings", "tights"], _SUIT),   # from the waist down (FROM_WAIST)
    "shorts": ("elvs_male_trouser_short_2", "punkduck_female_short_jeans"),
    **dict.fromkeys(["bermuda_shorts", "cargo_shorts"], _both("elvs_male_trouser_short_1")),
    "basketball_shorts": _both("elvs_male_swim_shorts1"),
    "swim_shorts": _both("mindfront_male_swimming_trunks_01"),
    "sweat_shorts": ("mindfront_male_swimming_trunks_01", "elvs_retro_girly_shorts1"),
    **dict.fromkeys(["running_shorts", "boxers"], _both("mindfront_male_swimming_trunks_02")),
    "underwear": ("mindfront_male_swimming_trunks_03", "punkduck_sport_briefs"),
    **dict.fromkeys(["skirt", "midi_skirt", "a_line_skirt"], _both("punkduck_retro_polka_dot_skirt")),
    **dict.fromkeys(["mini_skirt", "leather_skirt"], _both("punkduck_black_mini_skirt")),
    "maxi_skirt": _both("punkduck_skirt_native_american_fashion"),
    "pencil_skirt": _both("elvs_pencil_skirt"),
    **dict.fromkeys(["pleated_skirt", "kilt"], _both("elvs_pleated_plaid_mini_skirt")),
    "denim_skirt": _both("punkduck_jeans_skirt"),
    "wrap_skirt": _both("elvs_asymmetrical_skirt"),
    "slip_skirt": _SHIFT,                             # from the waist down
    "tulle_skirt": _both("toigo_long_full_skirt"),
    "ruffle_skirt": _both("toigo_tiered_mini_skirt"),
    "tiered_skirt": _both("toigo_tiered_skirt"),
    # --- one-pieces
    "dress": _SHIFT,
    "maxi_dress": _both("mindfront_f_dress_07"),
    "cocktail_dress": _both("punkduck_black_cocktail_dress"),
    "evening_gown": _both("punkduck_evening_gown"),
    "wedding_dress": _both("mindfront_f_dress_09"),
    "little_black_dress": _both("mindfront_f_dress_01"),
    "sundress": _both("toigo_camisole_dress_with_full_skirt"),
    "shirt_dress": _SHIRT,
    "wrap_dress": _both("mindfront_f_dress_11"),
    **dict.fromkeys(["slip_dress", "nightgown"], _both("mindfront_f_dress_02")),
    **dict.fromkeys(["bodycon_dress", "strapless_dress"], _both("punkduck_tube_dress")),
    "sweater_dress": _LONG_TEE,
    "t_shirt_dress": ("elvs_crude_t-shirt_male", "joepal_crude_t-shirt_female"),
    **dict.fromkeys(["skater_dress", "pinafore"], _both("toigo_keyhole_neck_dress")),
    "qipao": _both("punkduck_middle_length_qipao"),
    "flapper_dress": _both("aethelraed_flapper_dress"),
    "halter_dress": _both("toigo_halter_dress_midi"),
    "tiered_dress": _both("toigo_dress_with_tiered_skirt"),
    "tennis_dress": _both("punkduck_tennis_dress"),
    "ballet_dress": _both("mindfront_ballet_dress_the_swan"),
    "kaftan": _both("punkduck_medieval_dress"),
    "jumpsuit": ("elvs_male_coveralls_1", "elvs_halter_style_pantsuit1"),
    **dict.fromkeys(["overalls", "boilersuit", "onesie", "ski_suit"], _both("elvs_male_coveralls_1")),
    "romper": _both("punkduck_halterneck_romper"),
    "wetsuit": _SUIT,
    "swimsuit": _both("mindfront_f_one-piece_swimsuit_01"),
    "bikini": _both("mindfront_bikini_01"),
    # --- footwear
    "socks": _both("joepal_crude_low_socks"),
    "knee_socks": _both("joepal_crude_high_socks"),
    "leg_warmers": _both("toigo_leg_warmer_socks"),
    "sneakers": _both("punkduck_running_shoes_01"),
    **dict.fromkeys(["high_tops", "chunky_sneakers"], _both("culturalibre_sneakers")),
    **dict.fromkeys(["canvas_shoes", "slip_ons", "skate_shoes"], _both("punkduck_comfortable_sneakers")),
    "tennis_shoes": _both("punkduck_tennis_shoes"),
    **dict.fromkeys(["cycling_shoes", "football_boots"], _both("punkduck_cycling_shoes")),
    "boots": ("toigo_ankle_boots_male", "toigo_ankle_boots_female"),
    **dict.fromkeys(["combat_boots", "work_boots", "hiking_boots", "biker_boots"], _BIKER),
    "cowboy_boots": _both("culturalibre_hero_boots_3"),
    "knee_boots": ("punkduck_riding_boots", "punkduck_female_knee_boots"),
    "riding_boots": _both("punkduck_riding_boots"),
    "over_knee_boots": _both("culturalibre_heroine_boots_1"),
    "rain_boots": _both("culturalibre_hero_boots_2"),
    **dict.fromkeys(["snow_boots", "sheepskin_boots"], _both("punkduck_winter_boots")),
    "dress_shoes": ("mindfront_shoes_oxford_male", "mindfront_shoes_oxford_female"),
    "loafers": ("mindfront_shoes_monk_strap_male", "mindfront_shoes_monk_strap_female"),
    **dict.fromkeys(["penny_loafers", "tassel_loafers", "boat_shoes", "moccasins"], _both("elvs_flatshoe_plain1")),
    "ballet_flats": _both("toigo_ballet_flats"),
    "mary_janes": _both("toigo_mj_cloth_shoes"),
    **dict.fromkeys(["mules", "espadrilles", "slippers", "clogs"], _both("toigo_flats")),
    "sandals": _both("elvs_male_flip_flop_sandals1"),
    **dict.fromkeys(["sport_sandals", "gladiator_sandals"], _both("elvs_caesar_sandals1")),
    "heels": _both("toigo_stiletto_booties"),
    "heeled_boots": _both("punkduck_female_half-boots"),
    # --- accessories
    "hat": _both("elvs_male_trilby_hat"),
    **dict.fromkeys(["fedora", "panama_hat"], _both("fedora01")),
    **dict.fromkeys(["sun_hat", "cowboy_hat"], _both("culturalibre_cl_don_quixote_hat")),
    "bucket_hat": _both("mindfront_fishing_hat_01"),
    "bowler_hat": _both("culturalibre_cl_bowler_hat"),
    "top_hat": _both("elvs_tophat1"),
    "cloche": _both("aethelraed_unraed_cloche_hat"),
    "chef_hat": _both("elvs_unisex_chef_hat_1"),
    "santa_hat": _both("elvs_santa_hat"),
    "swim_cap": _both("punkduck_swim_cap"),
    "veil": _both("elvs_charity_veil1"),
    "bike_helmet": _both("punkduck_bicycle_helmet_time_trial_aero_helmet"),
    "riding_helmet": _both("punkduck_riding_helmet"),
    "motorcycle_helmet": _both("culturalibre_motorcycle_helmet"),
    "cap": _both("toigo_maga_hat"),                   # a plain baseball cap (its print was dropped)
    "field_cap": _both("mindfront_patrol_cap"),
    "flat_cap": _both("elvs_male_flat_cap1"),
    "visor": _both("punkduck_sun_visor_sports_visor"),
    "beanie": _both("mindfront_knitted_hat_01"),
    "beret": _both("elvs_slouchy_beanie1"),
    "trapper_hat": _both("mindfront_sherpa_hat"),
    "headphones": _both("punkduck_wireless_headset"),
    "glasses": _both("spamrakuen_tbm_glasses_frames_01"),
    "round_glasses": _both("toigo_round_glasses_leopard"),
    "ski_goggles": _both("elvs_covid_goggles1"),
    "swim_goggles": _both("punkduck_goggles"),
    "sunglasses": _both("elvs_ladies_sunglass1"),
    "wayfarers": _both("spamrakuen_sagerfrogs_glasses_01"),
    "sport_sunglasses": _both("punkduck_sport-sunglasses"),
    "face_mask": _both("joepal_medical_mouth_protection"),
    "balaclava": _both("culturalibre_hero-heroine_hood_1"),
    "face_bandana": _both("culturalibre_bandana_mask"),
    "tie": _both("toigo_tie"),
    "bow_tie": _both("toigo_bow_tie"),
    "gloves": _both("toigo_gloves_short"),
    "opera_gloves": _both("toigo_gloves_long"),
    **dict.fromkeys(["bag", "backpack"], _both("punkduck_handbag01")),
    **dict.fromkeys(["shoulder_bag", "crossbody_bag", "messenger_bag"], _both("elvs_sling_purse1")),
    **dict.fromkeys(["briefcase", "suitcase"], _both("culturalibre_suitcase")),
    **dict.fromkeys(["shopping_bag", "tote_bag"], _both("punkduck_shopping_bag01")),
    **dict.fromkeys(["earmuffs", "turban", "belt_bag", "wallet", "drawstring_bag"]),
    **dict.fromkeys(["scarf", "necklace", "earrings", "ring", "brooch", "pocket_square", "suspenders",
                     "hair_clip", "umbrella"]),
}
# no model: a solid 3D band round the body (Band): (height, gap, thickness) in metres
BANDS = {
    "belt": (0.034, 0.0022, 0.0038),
    "wide_belt": (0.060, 0.0022, 0.0038),
    "chain_belt": (0.014, 0.0022, 0.0045),
    "cummerbund": (0.080, 0.0022, 0.0030),
    "watch": (0.022, 0.0025, 0.0035),
    "smartwatch": (0.030, 0.0025, 0.0060),
    "fitness_band": (0.016, 0.0020, 0.0040),
    "bracelet": (0.009, 0.0020, 0.0025),
    "bangle": (0.006, 0.0060, 0.0040),
    "cuff_bracelet": (0.032, 0.0030, 0.0025),
    "wristband": (0.055, 0.0015, 0.0050),
    "anklet": (0.005, 0.0020, 0.0020),
    "choker": (0.014, 0.0015, 0.0020),
    "neck_warmer": (0.080, 0.0060, 0.0090),
    "infinity_scarf": (0.085, 0.0100, 0.0200),
    "headband": (0.035, 0.0020, 0.0025),
}
BUCKLED = {"belt", "wide_belt", "fabric_belt"}

# --- recut (mhclo.recut): the hem and sleeves of a variant come from its
# `length` / `sleeve` in common/layering.py; these add what only 3D needs.
# Roots keep their model's own hem, except the ones that borrow a longer model.
CUT_ROOTS = {"poncho"}
# models worn without sleeves already: an armhole cut would only eat their straps
SLEEVELESS = {"mindfront_tank_top_01", "punkduck_spaghetti_strap_tank_top", "punkduck_sleeveless_crop_top",
              "elvs_male_tankshirt1", "toigo_turtleneck_halter_top", "punkduck_tube_top", "toigo_bodice-style_top",
              "joepal_plain_bra", "punkduck_sport_bra", "mindfront_tactical_vest_male",
              "mindfront_tactical_vest_female"}
# where the garment starts: level (0 waist .. 4 ankle) of legwear cut out of a whole-body model...
FROM_WAIST = {_SHIFT[0]: 0.4, _SUIT[0]: 0.2}
# ... or metres above the ankle joint (that sandal laces up to the knee). Don't cut the heels'
# bootie into a pump: our foot is flat, its top would show through
SHAFT = {"sport_sandals": 0.03}
# (how much wider at the hem, from which level down)
FLARE = {
    "wide_leg_jeans": (0.45, 1.6),
    **dict.fromkeys(["baggy_jeans", "linen_trousers", "pajama_pants"], (0.32, 1.6)),
    **dict.fromkeys(["flared_jeans", "flared_trousers"], (0.45, 2.8)),
    "flared_leggings": (0.90, 2.8),
    **dict.fromkeys(["shirt_dress", "sweater_dress", "t_shirt_dress", "slip_skirt"], (0.25, 0.8)),
    "poncho": (0.35, -0.5),
    "peplum_top": (0.30, 0.1),
}

RIGID = {"head", "eyes", "neck", "waist", "wrist", "hands", "bag", "feet", "ankle", "hair",
         "face"}  # placed as modelled, not fitted over the layers
COLLIDE = {"neck", "waist"}  # rigid, but tops settle over them (tie, belt)
# rigid slots that can still carry a pattern tile on their native UVs
PATTERN_RIGID = {"head", "neck", "bag"}
# garments that dynamically hide skin underneath (exclude thin/floating accessories)
HIDE_SKIN_SLOTS = {"torso", "legs", "full", "feet", "hands"}

# Subtle form-fit de-bulking parameters per subcategory: (target_gap_m, male_strength, female_strength).
# Counteracts MakeHuman's boxy male garment ease so mannequins keep their true proportions.
TAILOR_FIT = {
    **dict.fromkeys(["leggings", "tights", "tank_top", "undershirt", "bra", "boxers"], (0.0025, 0.70, 0.75)),
    **dict.fromkeys(["muscle_tee", "flared_leggings"], (0.0045, 0.36, 0.48)),
    **dict.fromkeys(["skinny_jeans", "cigarette_trousers"], (0.0030, 0.68, 0.74)),
    **dict.fromkeys(["bodycon_dress", "pencil_skirt"], (0.0035, 0.60, 0.65)),
    **dict.fromkeys(["baggy_jeans", "wide_leg_jeans", "wide_leg_trousers", "culottes", "harem_pants", "ski_pants",
                     "oversized_tee", "oversized_sweater", "oversized_hoodie", "long_blazer"]),
    "waistcoat": (0.0060, 0.40, 0.50),
    **dict.fromkeys(["jeans", "chinos"], (0.0045, 0.42, 0.62)),
    "trousers": (0.006, 0.30, 0.48),
    "sweatpants": (0.007, 0.25, 0.38),
    **dict.fromkeys(["t_shirt", "polo", "blouse", "shirt"], (0.0045, 0.36, 0.48)),
    **dict.fromkeys(["sweater", "sweatshirt", "hoodie"], (0.007, 0.26, 0.34)),
    **dict.fromkeys(["blazer", "jacket", "denim_jacket", "leather_jacket", "bomber", "gilet"], (0.0085, 0.22, 0.30)),
}


def _tailor_params(g: dress.Garment, female: bool):
    """Return (target_gap, strength) for `collision.tailor_fit`, or None."""
    spec = layering.lookup(TAILOR_FIT, g.subcategory)
    if not spec:
        return None
    gap, s_m, s_f = spec
    strength = s_f if female else s_m
    tags_l = {str(t).lower() for t in (g.tags or ())}
    if tags_l & {"slim", "fitted", "skinny", "tight", "bodycon"}:
        strength = min(0.80, strength + 0.15)
    elif tags_l & {"oversized", "baggy", "loose", "relaxed"}:
        strength *= 0.40
    return gap, strength


@lru_cache(maxsize=1)
def _model():
    import anny
    import torch
    torch.set_num_threads(int(os.getenv("RENDER_THREADS", "8")))
    # same shape space as bodies.model(): user bodies carry local modifiers and
    # phenotypes past 0..1 (plan 16)
    return anny.Anny(topology="anny-full", local_changes="default",
                     extrapolate_phenotypes=True).to(dtype=torch.float32)


@lru_cache(maxsize=1)
def _skinning():
    """Anny's vertex skinning weights (indices, weights) on anny-full."""
    m = _model()
    return m.vertex_bone_indices.numpy(), m.vertex_bone_weights.numpy()


@lru_cache(maxsize=8)
def _rest(body: dress.BodySpec):
    """(rest_vertices, rest_bone_poses) for an unposed body shape in the same
    coordinate frame as `bone_poses` (so `bone_poses_posed @ inv(rest_bones)`
    maps rest vertices straight onto posed vertices with zero root offset)."""
    import torch
    m = _model()
    local = set(m.local_change_labels)
    with torch.no_grad():
        out = m(phenotype_kwargs={k: v for k, v in body.pheno.items() if k not in local},
                local_changes_kwargs={k: v for k, v in body.pheno.items() if k in local})
    return out["vertices"][0].numpy(), out["bone_poses"][0].numpy()


@lru_cache(maxsize=16)
def _posed(body: dress.BodySpec, pose_id: str):
    """(vertices, {bone: head position}, bone_poses 4x4) of the posed body."""
    import torch
    m = _model()
    pose = torch.from_numpy(np.asarray(body.params[pose_id], dtype=np.float32))
    local = set(m.local_change_labels)
    with torch.no_grad():
        out = m(pose_parameters=pose[None],
                phenotype_kwargs={k: v for k, v in body.pheno.items() if k not in local},
                local_changes_kwargs={k: v for k, v in body.pheno.items() if k in local})
    bp = out["bone_poses"][0].numpy()
    joints = dict(zip(m.bone_labels, bp[:, :3, 3]))
    return out["vertices"][0].numpy(), joints, bp


def full_body(body: dress.BodySpec, pose_id: str) -> np.ndarray:
    """The body in MakeHuman's hm08 topology (helpers included), posed."""
    return _posed(body, pose_id)[0]


def _joints(bones: np.ndarray) -> dict:
    return dict(zip(_model().bone_labels, bones[:, :3, 3]))


_SLEEVES = {k: v.sleeve for k, v in layering.SUBCATEGORIES.items() if v.sleeve is not None}


def marks(j: dict) -> mhclo.Marks:
    """What mhclo.recut measures from, given the rest pose's joints."""
    pair = lambda name: (j[f"{name}.L"], j[f"{name}.R"])
    z = lambda name: float(np.mean([p[2] for p in pair(name)]))
    return mhclo.Marks(shoulders=pair("upperarm01"), wrists=pair("wrist"), hip=z("upperleg01"),
                       knee=z("lowerleg01"), ankle=z("foot"), legs=tuple(zip(pair("upperleg01"), pair("foot"))))


# pieces grown on the garment's edges (trims.py), for the plain models that have none of their own
_KNIT = trims.Trim("crew", cuffs=0.05, hem=0.05)
TRIMS = {
    **dict.fromkeys(["sweater", "sweatshirt"], _KNIT),
    "turtleneck": trims.Trim("roll", cuffs=0.06, hem=0.05),
    "mock_neck": trims.Trim("mock", cuffs=0.05, hem=0.05),
    **dict.fromkeys(["v_neck_sweater", "sweater_vest"], trims.Trim("crew", cuffs=0.05, hem=0.05)),
    "sweater_dress": trims.Trim("roll", cuffs=0.06, hem=0.04),
    **dict.fromkeys(["t_shirt", "long_sleeve_tee", "raglan_tee", "t_shirt_dress"], trims.Trim("crew")),
    "thermal_top": trims.Trim("crew", cuffs=0.04),
    "henley": trims.Trim("crew", cuffs=0.03, buttons=3),
    "hoodie": trims.Trim("hood", cuffs=0.055, hem=0.055, pocket="kangaroo", cords=True),
    **dict.fromkeys(["half_zip_sweater", "quarter_zip"], trims.Trim("stand", cuffs=0.05, hem=0.05, zip=0.20)),
    **dict.fromkeys(["long_sleeve_polo", "rugby_shirt"], trims.Trim("polo", cuffs=0.04, buttons=3)),
    "pocket_tee": trims.Trim("crew", pocket="chest"),
}
# types that don't say what neck they have: the one seen on the photo wins (Garment.neck)
OPEN_NECK = {"sweater", "sweatshirt", "t_shirt", "long_sleeve_tee"}
SEEN_NECK = {"high": dict(neck="roll"), "collar": dict(neck="polo", buttons=3), "hood": dict(neck="hood", cords=True)}
SEEN_V = 0.10  # metres
TRIMMED = {_LONG_TEE[0], "elvs_crude_t-shirt_male", "joepal_crude_t-shirt_female"}

# families whose photo says nothing about the 3D cut (small, tied or two-in-one pieces)
NOT_MEASURED = {"bra", "swimsuit", "underwear", "corset", "poncho", "jumpsuit", "ballet_dress"}
# how deep a V the neck is cut below the model's own neckline, metres
V_NECK = {"v_neck_tee": 0.10, "v_neck_sweater": 0.12, "sweater_vest": 0.12}


def _seen(sub: str, c: mhclo.Clothes, rest_verts: np.ndarray, m: mhclo.Marks, alpha: np.ndarray) -> dict:
    """What the photo (its cutout's alpha) says about the cut of `c`, the type's
    garment: {"hem", "sleeve"} where they differ from it, {"widths"} its profile
    (shape.Shape.widths), {"heights"} (reference, hem) -> where to apply it."""
    info, fam = layering.SUBCATEGORIES[sub], layering.family(sub)
    line = mhclo.outline(c, rest_verts)
    along, off = m.on_arm(line)
    on_arm = (along > 0) & (off <= mhclo.ARM_R)
    body = line[~on_arm]
    if len(body) < 50:
        return {}
    low, high = float(body[:, 2].min()), float(body[:, 2].max())
    out, wider = {}, 1.0
    if info.slot == layering.Slot.LEGS and fam != "skirt":
        ref = m.level(1.7)
        s = shape.legs(alpha, shape.half_girth(body, ref))
        if s is None:
            return {}
        hip, ankle = m.legs[0]
        slant = abs(hip[2] - ankle[2]) / np.linalg.norm(hip - ankle)
        crotch, own = m.level(2), (m.level(2) - low) / slant
        if own < 0.02:
            return {}
        top, length, start = crotch, shape.settle(
            own, s.length * shape.boxy(own, s.length), 0.12, 0.35) * slant, crotch - 0.02
        own *= slant
    elif info.slot == layering.Slot.LEGS:
        s = shape.skirt(alpha, shape.half_girth(body, high - 0.02))
        if s is None:
            return {}
        top, own, start = high, high - low, high - 0.02
        length = shape.settle(own, s.length, 0.06, 0.35)
    else:
        joint = abs(m.shoulders[0][0])
        near = np.abs(np.abs(line[:, 0]) - shape.SHOULDER * joint) < 0.02
        if not near.any():
            return {}
        top = float(line[near, 2].max())
        arm = m.wrists[0] - m.shoulders[0]
        bare = layering.lookup(_SLEEVES, sub) == 0 or not on_arm.any()
        own_sleeve = 0.0 if bare else float(along[on_arm].max()) / float(np.linalg.norm(arm))
        arm_len = 1.08 * float(np.linalg.norm(arm))  # round the bent elbow
        chest = start = min(m.level(-0.9), high - 0.03)  # strapless ones start lower
        s = None
        for _ in range(2):  # where the sleeves let the torso be seen is only known once measured
            s = shape.top(alpha, shape.half_girth(body, start), joint, None if own_sleeve < 0.1 else own_sleeve > 0.7)
            if s is None:
                return {}
            start = float(np.clip(top - s.ref, min(max(low + 0.05, m.level(1)), chest), chest))
        own = top - low
        wider = 1.0 if s.length is None else shape.boxy(own, s.length)
        length = own if s.length is None else shape.settle(own, s.length * wider, 0.05, 0.35 if info.slot == layering.Slot.FULL else 0.2)
        if s.sleeve is not None and own_sleeve > 0.1:
            sleeve = shape.settle(min(own_sleeve, 1.0), min(s.sleeve * wider / arm_len, 1.0), 0.08, 1.0)
            if abs(sleeve - min(own_sleeve, 1.0)) > 0.01:
                out["sleeve"] = max(sleeve, 0.12)
    if abs(length - own) > 0.005:
        out["hem"] = max(top - length, m.ankle - 0.04)
    out.update(widths=s.widths, start=start, wider=wider)
    return out


def _runs_like(c: mhclo.Clothes, seen: dict, two_legs: bool, rest_verts: np.ndarray, m: mhclo.Marks) -> list:
    """`recut`'s widths that make the garment run like the photo from its reference width down to the hem."""
    line = mhclo.outline(c, rest_verts)
    along, off = m.on_arm(line)
    line = line[(along <= 0) | (off > mhclo.ARM_R)]
    low, start = float(line[:, 2].min()), seen["start"]
    if start - low < 0.08:
        return []
    zs = [start + t * (low - start) for t, _ in seen["widths"]]
    if two_legs:  # each leg as a share of the hips
        leg = line[line[:, 0] > 0]
        model = [shape.half_girth(leg, z) for z in zs]
        hips = shape.half_girth(line, m.level(1.7))
        k = shape.widen(((0.0, 1.0), *seen["widths"]), [hips, *model])[1:]
        zs, k = [start + 0.08, *zs], [1.0, *k]
    else:
        # cloth hangs over the hips: a straight photo doesn't make it much slimmer there
        k = shape.widen(seen["widths"], [shape.half_girth(line, z) for z in zs], 0.92)
        if k and seen["wider"] > 1.01:
            zs, k = [start + 0.12, *zs], [1.0, *(x * seen["wider"] for x in k)]
    if not k or all(abs(x - 1) < 0.01 for x in k):
        return []
    return list(zip(zs, k))


def tailored(sub: str, model: str, c: mhclo.Clothes, rest_verts: np.ndarray, m: mhclo.Marks,
             alpha: Optional[np.ndarray] = None, neck: Optional[str] = None) -> mhclo.Clothes:
    """The type's `model` cut to it and to the item's photo, with its pieces.
    `neck`: the neckline seen on the photo, for types that leave it open."""
    entry = next((t for t in layering.lineage(sub) if t in TRIMS), None)
    if entry is None or model not in TRIMMED:
        return _cut(sub, model, c, rest_verts, m, alpha)
    trim, v_neck = TRIMS[entry], V_NECK.get(sub)
    if entry in OPEN_NECK and v_neck is None:
        trim = replace(trim, **SEEN_NECK.get(neck, {}))
        v_neck = SEEN_V if neck == "v" else None
    return trims.add(_cut(sub, model, c, rest_verts, m, alpha, v_neck), rest_verts, m, trim)


def _cut(sub: str, model: str, c: mhclo.Clothes, rest_verts: np.ndarray, m: mhclo.Marks,
         alpha: Optional[np.ndarray] = None, v_neck: Optional[float] = None) -> mhclo.Clothes:
    """The type's `model` (folder name) cut to its own length, sleeves and
    width, then to what the item's photo shows (`alpha`: its cutout's)."""
    info = layering.SUBCATEGORIES[sub]
    kw = {}
    length = info.length if info.like or sub in CUT_ROOTS else None
    if model in FROM_WAIST and length is None:  # a whole-body model never has the type's own hem
        length = layering.lookup(layering.LENGTHS, sub)
    if length is not None:
        kw["hem"] = m.level(length)
    sleeve = layering.lookup(_SLEEVES, sub)
    if sleeve is not None and model not in SLEEVELESS:
        kw["sleeve"] = sleeve
    if model in FROM_WAIST and info.slot == layering.Slot.LEGS:
        kw["top"] = m.level(FROM_WAIST[model])
    shaft = layering.lookup(SHAFT, sub)
    if shaft is not None:
        kw["top"] = m.ankle + shaft
    if v_neck:
        kw["v_neck"] = v_neck
    if sub in FLARE:
        kw["flare"] = (FLARE[sub][0], m.level(FLARE[sub][1]))
    two_legs = (info.slot == layering.Slot.LEGS and layering.family(sub) != "skirt") or \
        layering.family(sub) == "jumpsuit"
    cut = lambda **extra: mhclo.recut(c, rest_verts, m, lengthen=not two_legs, two_legs=two_legs, **{**kw, **extra})
    out = cut() if kw else c
    if alpha is None or info.slot not in (layering.Slot.TORSO, layering.Slot.LEGS, layering.Slot.FULL) \
            or NOT_MEASURED & {sub, layering.family(sub)}:
        return out
    seen = _seen(sub, out, rest_verts, m, alpha)
    again = {k: seen[k] for k in ("hem", "sleeve") if k in seen}
    if again:  # from the whole model: a sleeve or hem cut too short for this item grows back
        out = cut(squeeze=not two_legs, **again)
    widths = _runs_like(out, seen, two_legs, rest_verts, m) if seen else []
    return mhclo.recut(out, rest_verts, m, two_legs=two_legs, widths=widths) if widths else out


def _fit_garment(c, body_verts, rest_verts, rest_bones, posed_bones, vbi, vbw):
    """Fit a Clothes (LBS skinned from rest pose) or Band on a posed body."""
    if isinstance(c, mhclo.Clothes):
        return c.fit_skinned(rest_verts, rest_bones, posed_bones, vbi, vbw, posed_body=body_verts)
    return c.fit(body_verts)


def _box_mesh(p0, right, fwd, up, x0, x1, y0, y1, z0, z1):
    """One crisp flat-shaded 3D box in a local (right, fwd, up) frame -> (verts, tris, uvs)."""
    corners = [
        p0 + x * right + y * fwd + z * up
        for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)
    ]
    det = float(np.dot(np.cross(right, fwd), up))
    # Outward-facing quads for right-handed (right, fwd, up) (det > 0)
    quads = [
        (0, 2, 3, 1),  # -up (z0)
        (4, 5, 7, 6),  # +up (z1)
        (0, 1, 5, 4),  # -fwd (y0)
        (2, 6, 7, 3),  # +fwd (y1)
        (0, 4, 6, 2),  # -right (x0)
        (1, 3, 7, 5),  # +right (x1)
    ]
    verts, tris, uvs = [], [], []
    q_uv = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for q in quads:
        if det < 0:
            q = (q[0], q[3], q[2], q[1])
        base = len(verts)
        for ci, uv in zip(q, q_uv):
            verts.append(corners[ci])
            uvs.append(uv)
        tris.append((base, base + 1, base + 2))
        tris.append((base, base + 2, base + 3))
    return np.asarray(verts, float), np.asarray(tris, np.int64), np.asarray(uvs, float)


class Band:
    """A solid 3D belt / watch / bracelet: a closed ring with real thickness
    and crisp top/bottom rims round a slice of vertices (of the body, or of
    the trousers/dress for a belt) picked on the neutral pose. Duck-types
    mhclo.Clothes for render_outfit."""

    def __init__(self, name, source, neutral, idx, height, gap, thickness=0.004, n=48):
        self.name, self.source, self.idx = name, source, idx
        self.height, self.gap, self.thickness, self.n = height, gap, thickness, n
        self.delete_verts, self.texture = np.zeros(0, int), None
        p = source(neutral)[idx]
        axis, ref = self._frame(p)
        r = p - p.mean(axis=0)
        ang = np.arctan2(r @ np.cross(axis, ref), r @ ref)
        self.bins = ((ang + np.pi) / (2 * np.pi) * n).astype(int) % n
        strip_uv = np.array([[j / n, v] for v in (0, 1) for j in range(n + 1)], dtype=float)
        self.uvs = np.vstack([strip_uv, strip_uv, strip_uv, strip_uv])
        self._last_outer = None
        self._last_axis = None

    @staticmethod
    def _frame(p):
        """The ring's axis (the slice's thinnest direction) and a direction across it."""
        _, vec = np.linalg.eigh(np.cov((p - p.mean(axis=0)).T))
        return vec[:, 0] * (1 if vec[2, 0] >= 0 else -1), vec[:, 2]

    def _base_ring(self, body):
        p = self.source(body)[self.idx]
        c = p.mean(axis=0)
        axis, _ = self._frame(p)
        ring = np.full((self.n, 3), np.nan)
        for j in range(self.n):
            if (self.bins == j).any():
                ring[j] = p[self.bins == j].mean(axis=0)
        ok = ~np.isnan(ring[:, 0])
        for d in range(3):
            ring[:, d] = np.interp(np.arange(self.n), np.flatnonzero(ok), ring[ok, d], period=self.n)
        return ring, c, axis

    def fit(self, body, target_obj=None):
        ring, c, axis = self._base_ring(body)
        r = ring - c
        r -= np.outer(r @ axis, axis)
        r_dir = r / np.maximum(np.linalg.norm(r, axis=1, keepdims=True), 1e-6)
        inner = c + r + self.gap * r_dir

        if target_obj is not None:
            surf = collision._as_surface(target_obj)
            if len(surf.f) > 0:
                # Snap inner face cleanly onto settled trousers/dress, then smooth
                # around the closed waist loop so the strap sits taut over folds.
                cl, _, nout, _ = surf.closest(c + r)
                nh = nout - np.outer(nout @ axis, axis)
                nh_norm = np.linalg.norm(nh, axis=1, keepdims=True)
                nh_unit = nh / np.maximum(nh_norm, 1e-6)
                use_nh = (nh_norm > 0.25) & ((nh_unit * r_dir).sum(axis=1, keepdims=True) > 0.25)
                r_dir = np.where(use_nh, nh_unit, r_dir)
                inner = cl + self.gap * r_dir
                for _ in range(3):
                    inner = 0.25 * np.roll(inner, 1, axis=0) + 0.5 * inner + 0.25 * np.roll(inner, -1, axis=0)
                    sd, cl2, n2 = surf.signed(inner)
                    lack = np.maximum(self.gap - sd, 0.0)
                    inner = inner + lack[:, None] * n2
                # Re-project slightly onto ring plane so strap height stays level
                inner_c = inner.mean(axis=0)
                inner = inner - np.outer((inner - inner_c) @ axis, axis) * 0.5

        outer = inner + self.thickness * r_dir
        self._last_outer = outer.copy()
        self._last_axis = axis.copy()

        # Close seam (m = n + 1) and emit 4 vertex-split strips for crisp rims
        in_c = np.vstack([inner, inner[:1]])
        out_c = np.vstack([outer, outer[:1]])
        half = axis * (self.height / 2.0)
        ib, it = in_c - half, in_c + half
        ob, ot = out_c - half, out_c + half
        # Strip 0: outer wall (+radial), Strip 1: inner wall (-radial),
        # Strip 2: top rim (+axis), Strip 3: bottom rim (-axis)
        return np.vstack([ob, ot, it, ib, ot, it, ib, ob])

    def triangles(self):
        m = self.n + 1
        tris = []
        for s in range(4):
            o = s * 2 * m
            for j in range(self.n):
                tris.append((o + j, o + j + 1, o + m + j + 1))
                tris.append((o + j, o + m + j + 1, o + m + j))
        tv = np.array(tris, dtype=np.int64)
        return tv, tv

    def buckle_geometry(self):
        """Procedural 3D metallic buckle frame + prong on the front (-Y) of the
        fitted belt. Returns (verts, tris, uvs) or None."""
        if self._last_outer is None or self._last_axis is None:
            return None
        outer = self._last_outer
        axis = self._last_axis / max(float(np.linalg.norm(self._last_axis)), 1e-9)
        cx = float(outer[:, 0].mean())
        front_cands = np.flatnonzero(np.abs(outer[:, 0] - cx) < 0.08)
        if len(front_cands) == 0:
            front_cands = np.arange(len(outer))
        fi = int(front_cands[np.argmin(outer[front_cands, 1])])
        p0 = outer[fi]
        t = outer[(fi + 1) % self.n] - outer[(fi - 1) % self.n]
        t -= np.dot(t, axis) * axis
        t_n = float(np.linalg.norm(t))
        right = t / t_n if t_n > 1e-6 else np.array([1.0, 0.0, 0.0])
        fwd = np.cross(right, axis)
        fwd_n = float(np.linalg.norm(fwd))
        fwd = fwd / fwd_n if fwd_n > 1e-6 else np.array([0.0, -1.0, 0.0])
        if fwd[1] > 0:  # Anny faces -Y
            fwd = -fwd
            right = -right
        W = 0.050
        H = self.height + 0.010
        b = 0.0055
        d_in, d_out = -0.0025, 0.0045
        parts = [
            _box_mesh(p0, right, fwd, axis, -W / 2, W / 2, d_in, d_out, H / 2 - b, H / 2),          # top bar
            _box_mesh(p0, right, fwd, axis, -W / 2, W / 2, d_in, d_out, -H / 2, -H / 2 + b),        # bottom bar
            _box_mesh(p0, right, fwd, axis, -W / 2, -W / 2 + b, d_in, d_out, -H / 2 + b, H / 2 - b),  # left bar
            _box_mesh(p0, right, fwd, axis, W / 2 - b, W / 2, d_in, d_out, -H / 2 + b, H / 2 - b),    # right bar
            _box_mesh(p0, right, fwd, axis, -W / 2 + b, 0.007, d_out - 0.0028, d_out + 0.0014, -0.0022, 0.0022),  # prong
        ]
        vs, ts, us = [], [], []
        off = 0
        for bv, bt, bu in parts:
            vs.append(bv)
            ts.append(bt + off)
            us.append(bu)
            off += len(bv)
        return np.vstack(vs), np.vstack(ts), np.vstack(us)


def kind_of(sub: Optional[str]) -> tuple:
    """(models, band) of a type, one of them None: whichever table lists it,
    or its closest parent, first."""
    near = next((s for s in layering.lineage(sub) if s in MODEL or s in BANDS), None)
    return MODEL.get(near), BANDS.get(near)


def band(sub: str, wearing, body: dress.BodySpec, rest_verts, rest_bones, neutral_bones, vbi, vbw):
    """The Band for a belt (over trousers or dress: None without), a watch or
    bracelet (left wrist), an anklet (left ankle) or a choker."""
    height, gap, thickness = layering.lookup(BANDS, sub)
    neutral, joints, _ = _posed(body, "neutral")
    slot = layering.SUBCATEGORIES[sub].slot
    if slot == layering.Slot.WAIST:
        targets = [(g, c) for g, c in wearing if g.slot in ("legs", "full") and isinstance(c, mhclo.Clothes)]
        if not targets:
            return None
        tg, tc = targets[-1]
        v = tc.fit_skinned(rest_verts, rest_bones, neutral_bones, vbi, vbw, posed_body=neutral)
        act = tc.active_mask()
        if not act.any():
            return None
        if tg.slot == "legs":
            mid = float(v[act, 2].max()) - 0.027  # centered squarely on the waistband
        else:  # dress / jumpsuit: natural waist height above pelvis
            mid = float(joints["pelvis"][2]) + 0.08
        idx = np.flatnonzero(act & (np.abs(v[:, 2] - mid) < 0.015))
        if len(idx) < 4:
            return None
        return Band(sub, lambda b: tc.fit(b, rest_body=rest_verts), neutral, idx, height, gap, thickness)
    # (from, to, metres before `to`, radius that holds the limb)
    start, end, back, reach = {
        layering.Slot.ANKLE: (joints["lowerleg02.L"], joints["foot.L"], 0.04, 0.08),
        layering.Slot.NECK: (joints["neck01"], joints["head"], 0.03, 0.10),
        # round the forehead, above the ears
        layering.Slot.HAIR: (joints["head"], joints["head"] + [0, 0, neutral[:mhclo.BODY_VERTS, 2].max()
                                                               - joints["head"][2]], 0.065, 0.14),
    }.get(slot, (joints["lowerarm02.L"], joints["wrist.L"], 0.03, 0.06))
    axis = (end - start) / np.linalg.norm(end - start)
    d = neutral[:mhclo.BODY_VERTS] - (end - back * axis)  # just above the joint
    idx = np.flatnonzero((np.abs(d @ axis) < 0.006) & (np.linalg.norm(d, axis=1) < reach))
    if len(idx) < 4:
        return None
    return Band(sub, lambda b: b[:mhclo.BODY_VERTS], neutral, idx, height, gap, thickness)


def body_faces() -> np.ndarray:
    faces = _model().faces.numpy()
    if faces.shape[1] == 4:
        faces = np.concatenate([faces[:, [0, 1, 2]], faces[:, [0, 2, 3]]])
    return faces[(faces < mhclo.BODY_VERTS).all(axis=1)]


def _front_mask(vn: np.ndarray, tv: np.ndarray) -> np.ndarray:
    """Per-vertex smooth front-facing weight (1 on front -Y, 0 on back +Y) on
    the neutral pose so decals never show jagged triangle cutoffs or disappear
    when limbs rotate in a pose."""
    vnorm = collision.vertex_normals(vn, tv)
    t = np.clip((-vnorm[:, 1] - 0.05) / 0.35, 0.0, 1.0)
    w = t * t * (3.0 - 2.0 * t)
    # gently fade top-of-shoulder faces facing straight up
    top = np.clip((0.75 - vnorm[:, 2]) / 0.25, 0.0, 1.0)
    return (w * top).astype(np.float32)


def _tile_world_size(fab_tile: np.ndarray, q: Optional[np.ndarray], px: np.ndarray,
                     cam_n) -> tuple:
    """Real-world (width_m, height_m) of one repeat of `fab_tile`."""
    th, tw = fab_tile.shape[:2]
    if q is not None and len(q) >= 4:
        # body px per metre = SIZE[1] / WORLD_H; photo px per body px = median ratio
        _, _, world_w, world_h = cam_n
        px_per_m = dress.SIZE[1] / world_h
        dy_g = np.ptp(px[:, 1])
        dy_p = np.ptp(q[:, 1])
        if dy_g > 10.0 and dy_p > 10.0:
            photo_px_per_m = (dy_p / dy_g) * px_per_m
            if photo_px_per_m > 10.0:
                return float(tw / photo_px_per_m), float(th / photo_px_per_m)
    # fallback for rigid patterned accessories (tie, cap, bag): ~7 cm repeat
    aspect = tw / max(float(th), 1.0)
    return 0.07 * aspect, 0.07


def render_outfit(body: dress.BodySpec, pose_id: str, garments: List[dress.Garment], out_path: str,
                  model_path: Optional[str] = None) -> None:
    """`garments` bottom layer first (plan 11 draw order). `model_path`:
    also export the dressed scene as a GLB (glb.py) for the 3D viewer."""
    # tiles / decals live here until the GLB bake has read them
    with tempfile.TemporaryDirectory(prefix="outfit3d-") as tmp:
        _render_outfit(body, pose_id, garments, out_path, model_path, tmp)


def _render_outfit(body: dress.BodySpec, pose_id: str, garments: List[dress.Garment], out_path: str,
                   model_path: Optional[str], tmp: str) -> None:
    from PIL import Image

    rest_verts, rest_bones = _rest(body)
    neutral, _, neutral_bones = _posed(body, "neutral")
    posed, _, posed_bones = _posed(body, pose_id)
    vbi, vbw = _skinning()
    faces = body_faces()
    k = dress.keypoints_px(body)
    cam_n = dress.camera(neutral[:mhclo.BODY_VERTS])
    female = body.gender == "female"
    import bpy  # after torch (Anny): bpy needs the OpenMP runtime torch loads

    wearing = []
    m = marks(_joints(rest_bones))
    for g in garments:
        name, ring = kind_of(g.subcategory)
        if name:
            model = name[1 if female else 0]
            folder = CLOTHES / model
            c = mhclo.load(str(next(folder.glob("*.mhclo"))))
            wearing.append((g, tailored(
                g.subcategory, model, c, rest_verts, m, None if g.image is None else g.image[..., 3], g.neck)))
        elif ring:
            b = band(g.subcategory, wearing, body, rest_verts, rest_bones, neutral_bones, vbi, vbw)
            if b is not None:
                wearing.append((g, b))

    # Defer bags until after torso garments so the strap projects cleanly onto the outer layer
    non_bags = [(g, c) for g, c in wearing if g.slot != "bag"]
    bags = [(g, c) for g, c in wearing if g.slot == "bag"]
    wearing = non_bags + bags

    # Pre-compute reference waist Z (from legs) and shoe top vertices (from feet)
    # for tucked tops and trousers worn into boots.
    waist_z: Optional[float] = None
    shoe_verts_list = []
    in_shoes = np.zeros(mhclo.BODY_VERTS, dtype=bool)
    for g, c in wearing:
        if g.slot == "legs" and isinstance(c, mhclo.Clothes):
            vl = _fit_garment(c, posed, rest_verts, rest_bones, posed_bones, vbi, vbw)
            act = c.active_mask()
            if act.any():
                z_top = float(vl[act, 2].max())
                waist_z = z_top if waist_z is None else max(waist_z, z_top)
        elif g.slot == "feet" and g.role == "mid" and isinstance(c, mhclo.Clothes):
            vs = _fit_garment(c, posed, rest_verts, rest_bones, posed_bones, vbi, vbw)
            act = c.active_mask()
            if act.any():
                shoe_verts_list.append(vs[act])
                # a high heel stands the foot on its toes, ours is flat: the skin the model
                # hides, up to just under its top (the shaft's edge keeps its leg)
                hidden = c.delete_verts[c.delete_verts < mhclo.BODY_VERTS]
                in_shoes[hidden[posed[hidden, 2] < vs[act, 2].max() - 0.015]] = True
    shoe_verts = np.vstack(shoe_verts_list) if shoe_verts_list else None

    scene, cam, _ = dress._scene()
    cx, cz, _, _ = dress.camera(posed[:mhclo.BODY_VERTS])
    cam.location = (cx, -5, cz)
    # Full body mesh but for the feet in shoes: rely on border-safe dynamic hide_body_under
    # (static MakeHuman delete_verts leave holes at necklines, cuffs, and tucked waists)
    body_obj = dress._mesh(scene, "body", posed, faces[~in_shoes[faces].all(axis=1)])
    body_obj.data.materials.append(dress._material("skin", color=(0.73, 0.73, 0.75)))
    body_surface = collision.Surface(posed[:mhclo.BODY_VERTS], faces)
    collider_surfaces = [body_surface]

    drawn = []         # final Blender objects, bottom layer first
    drawn_slots = []   # matching slot name per object
    drawn_no_occlude = set()  # small hardware (e.g. belt buckle) that shouldn't punch holes behind it

    for i, (g, c) in enumerate(wearing):
        rigid = g.slot in RIGID
        kind = "legs" if g.slot == "legs" else "top"
        vn = _fit_garment(c, neutral, rest_verts, rest_bones, neutral_bones, vbi, vbw)
        if isinstance(c, Band) and g.slot == "waist":
            waist_objs = [o for s, o in zip(drawn_slots, drawn) if s in ("legs", "full")]
            vp = c.fit(posed, target_obj=waist_objs[-1] if waist_objs else None)
        else:
            vp = _fit_garment(c, posed, rest_verts, rest_bones, posed_bones, vbi, vbw)
        tv, tu = c.triangles()
        orig_active = c.active_mask() if isinstance(c, mhclo.Clothes) else np.ones(len(vn), dtype=bool)
        active = orig_active

        # Geometric tucking & boot-cuff tapering BEFORE tailor_fit / push_out
        if g.tucked and g.slot == "torso" and waist_z is not None and len(tv):
            vp, tv, keep_mask = collision.tuck_top(vp, tv, waist_z, posed[:mhclo.BODY_VERTS], faces, return_mask=True)
            tu = tu[keep_mask]
            act_new = np.zeros(len(vn), dtype=bool)
            if len(tv):
                act_new[tv.ravel()] = True
            active = act_new
        if g.into_shoes and g.slot == "legs" and shoe_verts is not None and len(tv):
            vp, tv, keep_mask = collision.taper_into_shoes(
                vp, tv, shoe_verts, posed[:mhclo.BODY_VERTS], faces, return_mask=True,
            )
            tu = tu[keep_mask]
            act_new = np.zeros(len(vn), dtype=bool)
            if len(tv):
                act_new[tv.ravel()] = True
            active = act_new

        # Surface projection for rigid accessories onto settled clothing underneath
        if g.slot == "neck" and isinstance(c, mhclo.Clothes):  # tie, bow tie
            torso_objs = [o for s, o in zip(drawn_slots, drawn) if s in ("torso", "full")]
            if torso_objs:
                vp = collision.project_tie_onto_front(vp, torso_objs[-1], gap=0.003, faces=tv)
        elif g.slot == "bag":
            torso_objs = [o for s, o in zip(drawn_slots, drawn) if s in ("torso", "full")]
            if torso_objs:
                vp = collision.project_onto_surface(vp, torso_objs[-1], gap=0.004, max_dist=0.04, faces=tv)

        # Smooth out LBS skinning sawtooth folds at compressed joints (armpits/elbows/knees)
        # before tailoring / push-out, leaving lapels, collars, pockets and hems untouched
        if not rigid and isinstance(c, mhclo.Clothes) and len(tv):
            vp = collision.smooth_joint_pinches(vp, c.fit(rest_verts), tv, iters=10, threshold=0.95)
            # Subtle silhouette tailoring to counteract MakeHuman's boxy garment ease
            tp = _tailor_params(g, female)
            if tp is not None:
                vp = collision.tailor_fit(vp, tv, body_surface, target_gap=tp[0], strength=tp[1])

        mesh = bpy.data.meshes.new(c.name)
        mesh.from_pydata(vp.tolist(), [], tv.tolist())
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.uv_layers.new(name="uv").data.foreach_set("uv", c.uvs[tu.ravel()].astype(np.float32).ravel())

        detail = c.texture if c.texture and os.path.exists(c.texture) else None
        ao_path, bump_path, norm_path = shading.detail_maps(detail)

        fab = fabric.analyse(g.image, tags=g.tags) if g.image is not None else fabric.Fabric(g.color)
        px = dress.to_px(vn, cam_n)
        lm = mhclo.landmarks(px, kind, k, active=orig_active)
        q = fabric.photo_coords(
            px, lm, g.fit, g.image.shape[:2], kind=kind,
            photo_alpha=g.image[..., 3],
        ) if not rigid and g.image is not None and g.fit else None

        if q is None:  # accessories, shoes, or items without anchors
            keep_tile = fab.tile if g.slot in PATTERN_RIGID else None
            fab = fabric.Fabric(fab.colour, tile=keep_tile)

        def uv_layer(name, uv):
            mesh.uv_layers.new(name=name).data.foreach_set("uv", uv[tv.ravel()].astype(np.float32).ravel())

        tile_path = decals_path = None
        tile_uv_map = "uv"
        tile_uv_scale = (1.0, 1.0)
        if fab.tile is not None:
            px_act = px[orig_active] if orig_active.any() else px
            q_act = q[orig_active] if (q is not None and orig_active.any()) else q
            tile_world_m = _tile_world_size(fab.tile, q_act, px_act, cam_n)
            native_scale = shading.compute_tile_uv_scale(vn, tv, c.uvs, tu, tile_world_m) if len(tv) else None
            if native_scale is not None:
                tile_uv_map = "uv"
                tile_uv_scale = native_scale
            else:
                # fallback to planar tile UV if native UVs are degenerate
                th, tw = fab.tile.shape[:2]
                qq = q if q is not None else px
                uv_layer("tile", np.stack([qq[:, 0] / tw, -qq[:, 1] / th], axis=1))
                tile_uv_map = "tile"
                tile_uv_scale = (1.0, 1.0)
            tile_path = os.path.join(tmp, f"tile{i}.png")
            Image.fromarray(fab.tile).save(tile_path)

        use_front_attr = False
        if fab.decals is not None and q is not None:
            ph, pw = fab.decals.shape[:2]
            uv_layer("decal", np.stack([q[:, 0] / pw, 1.0 - q[:, 1] / ph], axis=1))
            decals_path = os.path.join(tmp, f"decals{i}.png")
            Image.fromarray(fab.decals).save(decals_path)
            # per-vertex smooth front-facing mask (no jagged polygon cutoffs)
            fmask = _front_mask(vn, tv)
            attr = mesh.attributes.new("front_mask", "FLOAT", "POINT")
            attr.data.foreach_set("value", fmask.tolist())
            use_front_attr = True

        mesh.materials.append(shading.build_material(
            f"mat{i}", fab.colour,
            subcategory=g.subcategory, tags=g.tags,
            tile_path=tile_path, tile_uv_map=tile_uv_map, tile_uv_scale=tile_uv_scale,
            decals_path=decals_path,
            detail_ao_path=ao_path, detail_bump_path=bump_path, normal_path=norm_path,
            use_front_mask_attr=use_front_attr,
        ))
        mesh.update()
        obj = bpy.data.objects.new(c.name, mesh)
        scene.collection.objects.link(obj)

        if not rigid and len(tv):
            # Subdivide low-poly garments (e.g. crude tee, wool pants, shorts) first,
            # then run ONE single tight push_out pass so layers never double-inflate.
            # (trimmed models are the low-poly ones: their fine bands don't make the cloth smooth)
            if len(obj.data.polygons) < 4000 or (isinstance(c, mhclo.Clothes) and c.pieces):
                sub = obj.modifiers.new("subsurf", "SUBSURF")
                sub.levels = sub.render_levels = 1
                sub.boundary_smooth = "PRESERVE_CORNERS"
                depsgraph = bpy.context.evaluated_depsgraph_get()
                sub_mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
                obj.modifiers.remove(sub)
                old_data = obj.data
                obj.data = sub_mesh
                bpy.data.meshes.remove(old_data)
            sv, sf = collision.extract_mesh(obj)
            margin = 0.0015 if g.role == "base" else 0.0018
            sv_out = collision.push_out(sv, sf, collider_surfaces, margin=margin, smooth_iters=3)
            obj.data.vertices.foreach_set("co", sv_out.astype(np.float32).ravel())
            obj.data.update()
            collider_surfaces.append(collision.Surface(*collision.extract_mesh(obj)))
        elif g.slot in COLLIDE and len(tv):
            collider_surfaces.append(collision.Surface(*collision.extract_mesh(obj)))
        drawn.append(obj)
        drawn_slots.append(g.slot)

        # Procedural 3D metallic buckle for belts so tucked waists look sharp and unmistakable
        if isinstance(c, Band) and g.subcategory in BUCKLED:
            buckle = c.buckle_geometry()
            if buckle is not None:
                bv, bt, bu = buckle
                bmesh_data = bpy.data.meshes.new(f"{c.name}_buckle")
                bmesh_data.from_pydata(bv.tolist(), [], bt.tolist())
                bmesh_data.polygons.foreach_set("use_smooth", [False] * len(bmesh_data.polygons))
                bmesh_data.uv_layers.new(name="uv").data.foreach_set(
                    "uv", bu[bt.ravel()].astype(np.float32).ravel()
                )
                bmesh_data.materials.append(shading.build_material(
                    f"mat{i}_buckle", (0.76, 0.77, 0.80), subcategory="watch", tags=("metal",),
                ))
                bmesh_data.update()
                bobj = bpy.data.objects.new(f"{c.name}_buckle", bmesh_data)
                scene.collection.objects.link(bobj)
                drawn.append(bobj)
                drawn_slots.append(g.slot)
                drawn_no_occlude.add(bobj.name)

    # 360-degree inner-layer occlusion (skip belt buckle as an occluder so it doesn't
    # punch holes in the belt strap directly behind it, while outer coats still hide both)
    occlude_list = [o for o in drawn if o.name not in drawn_no_occlude]
    collision.hide_covered_360(occlude_list)
    # Also hide belt buckle if completely covered by a later untucked top / closed coat
    for bi, (s, o) in enumerate(zip(drawn_slots, drawn)):
        if o.name in drawn_no_occlude:
            later = [lo for lo in drawn[bi + 1:] if lo.name not in drawn_no_occlude]
            if later:
                collision._hide_under(o, collision._outer_data(later, 0.008), 0.022, 0.030, 0.008, 0.2, is_body=False)
    skin_hiders = [o for s, o in zip(drawn_slots, drawn) if s in HIDE_SKIN_SLOTS]
    collision.hide_body_under(body_obj, skin_hiders)

    scene.render.filepath = os.path.abspath(out_path)
    bpy.ops.render.render(write_still=True)
    if model_path:
        glb.export([body_obj, *drawn], os.path.abspath(model_path))


if __name__ == "__main__":
    # self-check: every type is drawn from a model that exists, drawn as a
    # band, or knowingly not drawn; no table names a type that doesn't exist
    root = Path(__file__).resolve().parents[2] / "infra" / "clothes"
    for table in (MODEL, BANDS, TAILOR_FIT, SHAFT, FLARE, V_NECK, TRIMS, dict.fromkeys(BUCKLED | CUT_ROOTS | NOT_MEASURED | OPEN_NECK)):
        assert not set(table) - set(layering.SUBCATEGORIES), set(table) - set(layering.SUBCATEGORIES)
    drawn = 0
    for key in layering.SUBCATEGORIES:
        listed = [t for t in (MODEL, BANDS) if any(s in t for s in layering.lineage(key))]
        assert listed, f"{key}: no 3D model, band or None"
        assert not (key in MODEL and key in BANDS), key
        models, ring = kind_of(key)
        models = models or ()
        assert all(any((root / m).glob("*.mhclo")) for m in models), (key, models)
        drawn += bool(models or ring)
    used = {m for pair in MODEL.values() for m in pair or ()}
    kept = {f.parent.name for f in root.glob("*/*.mhclo")}
    assert kept == used, (kept - used, used - kept)
    assert SLEEVELESS | set(FROM_WAIST) | TRIMMED <= used
    assert all(MODEL[t][0] in TRIMMED for t in V_NECK if t in MODEL) and OPEN_NECK <= set(TRIMS)
    for t in V_NECK:  # cut only on models that take pieces
        assert set(kind_of(t)[0]) <= TRIMMED, t
    # all of them recut on a stand-in body with the base mesh's proportions
    j = {"upperarm01": (0.17, 0, 1.45), "wrist": (0.48, -0.05, 1.12), "upperleg01": (0.10, 0, 0.93),
         "lowerleg01": (0.12, 0, 0.49), "foot": (0.14, 0, 0.06)}
    j = {f"{k}.{s}": np.array([x * (1 if s == "L" else -1), y, z]) for k, (x, y, z) in j.items() for s in "LR"}
    rest = marks(j)
    assert layering.lookup(_SLEEVES, "corset") == 0 and layering.lookup(_SLEEVES, "thermal_top") == 1
    assert rest.level(0) > rest.level(1) > rest.level(2) > rest.level(3) > rest.level(4) > 0
    print(f"outfit3d ok: {drawn} of {len(layering.SUBCATEGORIES)} types drawn in 3D")
