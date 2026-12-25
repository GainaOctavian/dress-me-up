"""Layering model (plan 11): what each garment type is, where it sits on the
body and in which order layers are drawn. Single source of truth for the API,
the worker (its recognition prompts) and the app (served by GET /meta/layering).

Types come in families: a root type ("sweater") and its variants
("turtleneck", like="sweater"). A variant only states what differs; whatever a
per-type table elsewhere (3D model, material, fit) doesn't list for it comes
from its parent, through `lookup`. So a new type is one line here."""
from enum import Enum
from typing import Dict, List, NamedTuple, Optional

FORMAT = 2  # 2: families (like), length, sleeve, words


class Slot(str, Enum):
    HEAD = "head"
    EYES = "eyes"
    NECK = "neck"
    TORSO = "torso"
    FULL = "full"      # dress / jumpsuit: torso + legs
    WAIST = "waist"
    LEGS = "legs"
    FEET = "feet"
    WRIST = "wrist"
    HANDS = "hands"
    BAG = "bag"
    EARS = "ears"
    FACE = "face"
    HAIR = "hair"
    CHEST = "chest"    # brooch, pocket square
    STRAPS = "straps"  # suspenders: over the shirt, down to the trousers
    FINGERS = "fingers"
    ANKLE = "ankle"
    HELD = "held"      # umbrella


class Role(str, Enum):
    BASE = "base"              # tights, undershirt, socks
    MID = "mid"                # shirt, trousers, shoes
    INSULATION = "insulation"  # sweater, hoodie
    OUTER = "outer"            # blazer, jacket
    OVER = "over"              # coat, parka; scarf over everything
    ACCESSORY = "accessory"


class Sub(NamedTuple):
    category: str      # one of models.ItemCategory values
    slot: Slot
    role: Role
    label: str         # shown in the app
    prompt: str        # what the worker's model is asked ("a product photo of ...")
    tucked: bool = False  # default for tops: drawn under the trousers
    like: Optional[str] = None      # parent type: a variant looks like it unless stated (its length isn't copied
                                    # here, so None = the parent's; read it with `lookup`)
    length: Optional[float] = None  # where the hem lands: 0 waist, 1 hip, 2 crotch, 3 knee, 4 ankle (< 0: crop)
    sleeve: Optional[float] = None  # sleeve end along the arm: 0 none, 0.5 elbow, 1 wrist; None: the parent's / as modelled
    words: str = ""                 # other names, for searching


S, R = Slot, Role
SUBCATEGORIES: Dict[str, Sub] = {
    # tops
    "tank_top": Sub("top", S.TORSO, R.BASE, "Tank top", "a tank top", True, length=1.2, sleeve=0),
    "undershirt": Sub("top", S.TORSO, R.BASE, "Undershirt", "a white undershirt", True, length=1.2, sleeve=0),
    "t_shirt": Sub("top", S.TORSO, R.MID, "T-shirt", "a t-shirt", length=1.5, words="tee"),
    "shirt": Sub("top", S.TORSO, R.MID, "Shirt", "a button-up shirt", True, length=1.8, words="button-down button-up"),
    "polo": Sub("top", S.TORSO, R.MID, "Polo", "a polo shirt", length=1.5),
    "blouse": Sub("top", S.TORSO, R.MID, "Blouse", "a blouse", True, length=1.5),
    "sweater": Sub("top", S.TORSO, R.INSULATION, "Sweater", "a knit sweater", length=1.4, words="jumper pullover knitwear"),
    "hoodie": Sub("top", S.TORSO, R.INSULATION, "Hoodie", "a hoodie", length=1.5),
    "cardigan": Sub("top", S.TORSO, R.INSULATION, "Cardigan", "a cardigan", length=1.5),
    "sweatshirt": Sub("top", S.TORSO, R.INSULATION, "Sweatshirt", "a sweatshirt", length=1.4, words="crewneck"),
    # outerwear
    "blazer": Sub("outerwear", S.TORSO, R.OUTER, "Blazer", "a blazer suit jacket", length=1.8),
    "jacket": Sub("outerwear", S.TORSO, R.OUTER, "Jacket", "a casual jacket", length=1.6),
    "denim_jacket": Sub("outerwear", S.TORSO, R.OUTER, "Denim jacket", "a denim jacket", length=1.4),
    "leather_jacket": Sub("outerwear", S.TORSO, R.OUTER, "Leather jacket", "a leather jacket", length=1.4),
    "bomber": Sub("outerwear", S.TORSO, R.OUTER, "Bomber", "a bomber jacket", length=1.2),
    "gilet": Sub("outerwear", S.TORSO, R.OUTER, "Gilet", "a sleeveless gilet vest", length=1.4, sleeve=0, words="vest bodywarmer sleeveless"),
    "coat": Sub("outerwear", S.TORSO, R.OVER, "Coat", "a long wool coat", length=3.2, words="overcoat"),
    "parka": Sub("outerwear", S.TORSO, R.OVER, "Parka", "a parka with a hood", length=2.6),
    "trench": Sub("outerwear", S.TORSO, R.OVER, "Trench coat", "a trench coat", length=3.3),
    "puffer": Sub("outerwear", S.TORSO, R.OVER, "Puffer", "a puffer jacket", length=1.6, words="down jacket"),
    # bottoms
    "tights": Sub("bottom", S.LEGS, R.BASE, "Tights", "a pair of tights", length=4, words="pantyhose stockings"),
    "leggings": Sub("bottom", S.LEGS, R.BASE, "Leggings", "a pair of leggings", length=4, words="yoga pants"),
    "jeans": Sub("bottom", S.LEGS, R.MID, "Jeans", "a pair of jeans", length=4),
    "trousers": Sub("bottom", S.LEGS, R.MID, "Trousers", "a pair of trousers", length=4, words="pants slacks"),
    "chinos": Sub("bottom", S.LEGS, R.MID, "Chinos", "a pair of chino pants", length=4),
    "sweatpants": Sub("bottom", S.LEGS, R.MID, "Sweatpants", "a pair of sweatpants", length=4, words="joggers"),
    "shorts": Sub("bottom", S.LEGS, R.MID, "Shorts", "a pair of shorts"),
    "skirt": Sub("bottom", S.LEGS, R.MID, "Skirt", "a skirt"),
    # one-pieces
    "dress": Sub("dress", S.FULL, R.MID, "Dress", "a dress", length=2.9),
    "jumpsuit": Sub("dress", S.FULL, R.MID, "Jumpsuit", "a jumpsuit", length=4.0, words="romper one-piece"),
    # footwear
    "socks": Sub("shoes", S.FEET, R.BASE, "Socks", "a pair of socks"),
    "sneakers": Sub("shoes", S.FEET, R.MID, "Sneakers", "a pair of sneakers", words="trainers"),
    "boots": Sub("shoes", S.FEET, R.MID, "Boots", "a pair of boots"),
    "dress_shoes": Sub("shoes", S.FEET, R.MID, "Dress shoes", "formal leather dress shoes"),
    "loafers": Sub("shoes", S.FEET, R.MID, "Loafers", "a pair of loafers"),
    "sandals": Sub("shoes", S.FEET, R.MID, "Sandals", "a pair of sandals"),
    "heels": Sub("shoes", S.FEET, R.MID, "Heels", "a pair of high heels", words="pumps stilettos"),
    # accessories
    "hat": Sub("accessory", S.HEAD, R.ACCESSORY, "Hat", "a hat"),
    "cap": Sub("accessory", S.HEAD, R.ACCESSORY, "Cap", "a baseball cap"),
    "beanie": Sub("accessory", S.HEAD, R.ACCESSORY, "Beanie", "a knit beanie", words="winter hat"),
    "glasses": Sub("accessory", S.EYES, R.ACCESSORY, "Glasses", "a pair of glasses", words="eyeglasses spectacles"),
    "sunglasses": Sub("accessory", S.EYES, R.ACCESSORY, "Sunglasses", "a pair of sunglasses"),
    "tie": Sub("accessory", S.NECK, R.MID, "Tie", "a necktie"),
    "bow_tie": Sub("accessory", S.NECK, R.MID, "Bow tie", "a bow tie"),
    "necklace": Sub("accessory", S.NECK, R.BASE, "Necklace", "a necklace"),
    "scarf": Sub("accessory", S.NECK, R.OVER, "Scarf", "a scarf", words="shawl"),
    "belt": Sub("accessory", S.WAIST, R.ACCESSORY, "Belt", "a leather belt"),
    "watch": Sub("accessory", S.WRIST, R.ACCESSORY, "Watch", "a wristwatch"),
    "bracelet": Sub("accessory", S.WRIST, R.ACCESSORY, "Bracelet", "a bracelet"),
    "gloves": Sub("accessory", S.HANDS, R.ACCESSORY, "Gloves", "a pair of gloves"),
    "bag": Sub("accessory", S.BAG, R.ACCESSORY, "Bag", "a handbag", words="handbag purse"),
    "backpack": Sub("accessory", S.BAG, R.ACCESSORY, "Backpack", "a backpack"),
    # one-offs with no closer relative
    "poncho": Sub("outerwear", S.TORSO, R.OVER, "Poncho", "a poncho", length=1.7, sleeve=0, words="cape cloak"),
    "swimsuit": Sub("dress", S.FULL, R.MID, "Swimsuit", "a one-piece swimsuit", length=2, words="bathing suit swimwear"),
    "bikini": Sub("dress", S.FULL, R.MID, "Bikini", "a two-piece bikini swimsuit", length=2, words="swimwear"),
    "bra": Sub("top", S.TORSO, R.BASE, "Bra", "a plain bra", length=-0.5, sleeve=0, words="underwear bralette"),
    "underwear": Sub("bottom", S.LEGS, R.BASE, "Briefs", "a pair of plain underwear briefs", words="underwear panties"),
    "earrings": Sub("accessory", S.EARS, R.ACCESSORY, "Earrings", "a pair of earrings", words="studs hoops jewelry"),
    "ring": Sub("accessory", S.FINGERS, R.ACCESSORY, "Ring", "a finger ring", words="jewelry"),
    "anklet": Sub("accessory", S.ANKLE, R.ACCESSORY, "Anklet", "an ankle bracelet", words="jewelry"),
    "brooch": Sub("accessory", S.CHEST, R.ACCESSORY, "Brooch", "a brooch pin", words="jewelry badge"),
    "pocket_square": Sub("accessory", S.CHEST, R.ACCESSORY, "Pocket square", "a folded pocket square", words="handkerchief"),
    "suspenders": Sub("accessory", S.STRAPS, R.ACCESSORY, "Suspenders", "a pair of suspenders braces", words="braces"),
    "face_mask": Sub("accessory", S.FACE, R.ACCESSORY, "Face mask", "a cloth face mask", words="surgical"),
    "headband": Sub("accessory", S.HAIR, R.ACCESSORY, "Headband", "a headband", words="hair band sweatband"),
    "hair_clip": Sub("accessory", S.HAIR, R.ACCESSORY, "Hair clip", "a hair clip", words="barrette scrunchie"),
    "umbrella": Sub("accessory", S.HELD, R.ACCESSORY, "Umbrella", "an umbrella", words="parasol"),
}


def _variants(like: str, *rows) -> None:
    """Add the variants of a type: (key, label, prompt, {fields that differ})."""
    parent = SUBCATEGORIES[like]
    for key, label, prompt, *diff in rows:
        assert key not in SUBCATEGORIES, key
        SUBCATEGORIES[key] = parent._replace(**{
            "label": label, "prompt": prompt, "like": like, "length": None, "sleeve": None, "words": "",
            **(diff[0] if diff else {})})


# --- tops
_variants("tank_top",
    ("camisole", "Camisole", "a camisole with thin straps", dict(words="cami spaghetti strap")),
    ("crop_tank", "Crop tank", "a cropped tank top", dict(length=-0.3, tucked=False)),
    ("muscle_tee", "Muscle tee", "a sleeveless muscle t-shirt", dict(role=R.MID, tucked=False, words="sleeveless tee")),
    ("halter_top", "Halter top", "a halter neck top", dict(role=R.MID, tucked=False)),
    ("tube_top", "Tube top", "a strapless tube top", dict(role=R.MID, tucked=False, words="bandeau strapless")),
    ("racerback", "Racerback", "a racerback athletic tank top", dict(words="gym sports tank")),
    ("corset", "Corset top", "a corset top", dict(role=R.MID, tucked=False, length=0.4, words="bustier")),
    ("bodysuit", "Bodysuit", "a bodysuit top", dict(words="leotard")))
_variants("undershirt",
    ("thermal_top", "Thermal top", "a long sleeve thermal base layer top", dict(sleeve=1, words="long johns base layer")),
    ("compression_top", "Compression top", "a tight athletic compression shirt", dict(sleeve=0.3, words="rash guard")))
_variants("t_shirt",
    ("long_sleeve_tee", "Long-sleeve tee", "a long sleeve t-shirt", dict(sleeve=1)),
    ("v_neck_tee", "V-neck tee", "a v-neck t-shirt"),
    ("graphic_tee", "Graphic tee", "a t-shirt with a big graphic print", dict(words="band tee printed")),
    ("oversized_tee", "Oversized tee", "an oversized boxy t-shirt", dict(length=1.8, words="boxy baggy")),
    ("crop_top", "Crop top", "a cropped short top", dict(length=-0.3)),
    ("baby_tee", "Baby tee", "a small fitted cropped baby tee", dict(length=0.2, sleeve=0.2)),
    ("ringer_tee", "Ringer tee", "a ringer t-shirt with contrast collar and cuffs"),
    ("raglan_tee", "Raglan tee", "a raglan baseball t-shirt", dict(sleeve=0.72, words="baseball")),
    ("pocket_tee", "Pocket tee", "a t-shirt with a chest pocket"),
    ("henley", "Henley", "a henley shirt with buttons at the neck", dict(sleeve=1)),
    ("sports_jersey", "Sports jersey", "a sports team jersey", dict(words="football basketball kit")),
    ("pajama_top", "Pajama top", "a pajama top", dict(words="sleepwear pyjama nightwear")))
_variants("shirt",
    ("short_sleeve_shirt", "Short-sleeve shirt", "a short sleeve button-up shirt", dict(sleeve=0.4, tucked=False)),
    ("dress_shirt", "Dress shirt", "a formal dress shirt", dict(words="business formal")),
    ("oxford_shirt", "Oxford shirt", "an oxford cloth button-down shirt"),
    ("flannel_shirt", "Flannel shirt", "a plaid flannel shirt", dict(tucked=False, words="lumberjack checked")),
    ("denim_shirt", "Denim shirt", "a denim button-up shirt", dict(tucked=False, words="chambray")),
    ("linen_shirt", "Linen shirt", "a linen button-up shirt", dict(tucked=False)),
    ("hawaiian_shirt", "Hawaiian shirt", "a hawaiian floral print shirt", dict(sleeve=0.4, tucked=False, words="aloha camp collar")),
    ("bowling_shirt", "Bowling shirt", "a retro bowling shirt", dict(sleeve=0.4, tucked=False, words="cuban collar")),
    ("tuxedo_shirt", "Tuxedo shirt", "a pleated white tuxedo shirt", dict(words="black tie")),
    ("grandad_shirt", "Band-collar shirt", "a collarless band collar shirt", dict(words="grandad mandarin nehru")),
    ("tunic", "Tunic", "a long tunic top", dict(length=2.2, tucked=False, words="kurta")))
_variants("polo",
    ("long_sleeve_polo", "Long-sleeve polo", "a long sleeve polo shirt", dict(sleeve=1)),
    ("knit_polo", "Knit polo", "a fine knit polo shirt"),
    ("rugby_shirt", "Rugby shirt", "a striped long sleeve rugby shirt", dict(sleeve=1)))
_variants("blouse",
    ("peasant_blouse", "Peasant blouse", "a boho peasant blouse", dict(sleeve=0.72, tucked=False, words="boho")),
    ("ruffle_blouse", "Ruffle blouse", "a blouse with ruffles", dict(sleeve=0.4, words="frill")),
    ("pussy_bow_blouse", "Bow blouse", "a blouse with a bow tied at the neck", dict(sleeve=1, words="tie neck")),
    ("silk_blouse", "Satin blouse", "a shiny satin silk blouse", dict(sleeve=1, words="silk")),
    ("off_shoulder_top", "Off-shoulder top", "an off the shoulder top", dict(sleeve=0.3, tucked=False, words="bardot")),
    ("wrap_top", "Wrap top", "a wrap top", dict(sleeve=0.72)),
    ("peplum_top", "Peplum top", "a peplum top", dict(length=1, tucked=False)),
    ("lace_top", "Lace top", "a lace top"))
_variants("sweater",
    ("turtleneck", "Turtleneck", "a turtleneck sweater", dict(words="roll neck polo neck")),
    ("mock_neck", "Mock neck", "a mock neck top"),
    ("v_neck_sweater", "V-neck sweater", "a v-neck sweater"),
    ("cable_knit", "Cable-knit sweater", "a cable knit sweater", dict(words="aran fisherman")),
    ("fair_isle_sweater", "Fair Isle sweater", "a fair isle nordic pattern sweater", dict(words="nordic norwegian")),
    ("christmas_sweater", "Christmas sweater", "an ugly christmas sweater", dict(words="holiday xmas")),
    ("half_zip_sweater", "Half-zip sweater", "a half zip pullover sweater", dict(words="quarter zip")),
    ("cropped_sweater", "Cropped sweater", "a cropped knit sweater", dict(length=0)),
    ("oversized_sweater", "Oversized sweater", "an oversized chunky knit sweater", dict(length=1.8, words="chunky")),
    ("short_sleeve_sweater", "Short-sleeve knit", "a short sleeve knit top", dict(sleeve=0.35)),
    ("sweater_vest", "Sweater vest", "a sleeveless knit sweater vest", dict(sleeve=0, words="knitted vest slipover")))
_variants("hoodie",
    ("zip_hoodie", "Zip hoodie", "a zip-up hoodie", dict(words="full zip")),
    ("cropped_hoodie", "Cropped hoodie", "a cropped hoodie", dict(length=0.1)),
    ("oversized_hoodie", "Oversized hoodie", "an oversized hoodie", dict(length=1.9)),
    ("sleeveless_hoodie", "Sleeveless hoodie", "a sleeveless hoodie", dict(sleeve=0)))
_variants("cardigan",
    ("long_cardigan", "Long cardigan", "a long open front cardigan", dict(length=2.8, words="duster")),
    ("cropped_cardigan", "Cropped cardigan", "a short cropped cardigan", dict(length=0.1, words="bolero")),
    ("shrug", "Shrug", "a bolero shrug", dict(length=-0.6, words="bolero")),
    ("kimono", "Kimono", "an open kimono robe jacket", dict(length=2.4, words="haori")))
_variants("sweatshirt",
    ("quarter_zip", "Quarter-zip", "a quarter zip fleece sweatshirt", dict(words="half zip")),
    ("cropped_sweatshirt", "Cropped sweatshirt", "a cropped sweatshirt", dict(length=0)))

# --- outerwear
_variants("blazer",
    ("double_breasted_blazer", "Double-breasted blazer", "a double breasted blazer"),
    ("tuxedo_jacket", "Tuxedo jacket", "a black tuxedo dinner jacket", dict(words="smoking dinner jacket")),
    ("suit_jacket", "Suit jacket", "a formal suit jacket"),
    ("sport_coat", "Sport coat", "a tweed sport coat", dict(words="tweed houndstooth")),
    ("cropped_blazer", "Cropped blazer", "a cropped blazer", dict(length=0.2)),
    ("long_blazer", "Long blazer", "a long oversized blazer", dict(length=2.2, words="longline boyfriend")))
_variants("jacket",
    ("field_jacket", "Field jacket", "a military field jacket", dict(words="military army m65 utility")),
    ("windbreaker", "Windbreaker", "a lightweight windbreaker jacket", dict(words="anorak cagoule")),
    ("rain_jacket", "Rain jacket", "a waterproof rain jacket", dict(words="raincoat shell waterproof")),
    ("fleece_jacket", "Fleece jacket", "a fleece jacket", dict(words="sherpa teddy polar")),
    ("track_jacket", "Track jacket", "a zip-up track jacket", dict(length=1.2, words="tracksuit")),
    ("varsity_jacket", "Varsity jacket", "a varsity letterman jacket", dict(length=1.2, words="letterman college")),
    ("harrington", "Harrington", "a harrington jacket", dict(length=1.2)),
    ("shacket", "Shacket", "an overshirt shirt jacket", dict(words="overshirt")),
    ("chore_jacket", "Chore jacket", "a workwear chore jacket", dict(words="workwear barn")),
    ("corduroy_jacket", "Corduroy jacket", "a corduroy jacket"),
    ("quilted_jacket", "Quilted jacket", "a thin quilted jacket", dict(words="barbour liner")),
    ("softshell", "Softshell", "a softshell outdoor jacket", dict(words="hiking")),
    ("ski_jacket", "Ski jacket", "a ski snowboard jacket", dict(role=R.OVER, words="snowboard")))
_variants("denim_jacket",
    ("sherpa_denim_jacket", "Sherpa denim jacket", "a denim jacket with sherpa collar", dict(words="trucker")),
    ("cropped_denim_jacket", "Cropped denim jacket", "a cropped denim jacket", dict(length=0.1)),
    ("denim_vest", "Denim vest", "a sleeveless denim vest", dict(sleeve=0)))
_variants("leather_jacket",
    ("biker_jacket", "Biker jacket", "an asymmetric zip leather biker jacket", dict(words="motorcycle moto perfecto")),
    ("suede_jacket", "Suede jacket", "a suede jacket"),
    ("shearling_jacket", "Shearling jacket", "a shearling aviator jacket", dict(words="aviator sheepskin")))
_variants("bomber",
    ("satin_bomber", "Satin bomber", "a shiny satin souvenir bomber jacket", dict(words="souvenir sukajan")))
_variants("gilet",
    ("puffer_vest", "Puffer vest", "a puffer vest", dict(words="down vest")),
    ("fleece_vest", "Fleece vest", "a fleece vest"),
    ("waistcoat", "Waistcoat", "a formal suit waistcoat",
     dict(category="top", role=R.INSULATION, length=0.7, words="suit vest")),
    ("utility_vest", "Utility vest", "a utility vest with pockets", dict(words="fishing safari")))
_variants("coat",
    ("peacoat", "Peacoat", "a navy wool peacoat", dict(length=1.9, words="reefer")),
    ("duffle_coat", "Duffle coat", "a duffle coat with toggles", dict(length=2.5, words="toggle")),
    ("camel_coat", "Camel coat", "a camel color wool coat"),
    ("wrap_coat", "Wrap coat", "a belted wrap coat", dict(words="belted")),
    ("car_coat", "Car coat", "a short straight car coat", dict(length=2.2, words="mac")),
    ("maxi_coat", "Maxi coat", "a very long maxi coat", dict(length=3.8)),
    ("faux_fur_coat", "Faux fur coat", "a faux fur coat", dict(length=2.4, words="fur teddy")),
    ("teddy_coat", "Teddy coat", "a fluffy teddy coat", dict(length=2.6, words="sherpa")),
    ("bathrobe", "Bathrobe", "a terry cloth bathrobe", dict(length=3.3, words="dressing gown loungewear")))
_variants("parka",
    ("winter_parka", "Fur-hood parka", "a winter parka with a fur trimmed hood", dict(words="arctic")),
    ("fishtail_parka", "Fishtail parka", "a fishtail parka", dict(words="mod")))
_variants("trench",
    ("raincoat", "Raincoat", "a long waterproof raincoat", dict(words="mackintosh slicker")),
    ("short_trench", "Short trench", "a short trench coat", dict(length=2.2)))
_variants("puffer",
    ("long_puffer", "Long puffer", "a long puffer coat", dict(length=3, words="down coat")),
    ("cropped_puffer", "Cropped puffer", "a cropped puffer jacket", dict(length=0.2)),
    ("light_down_jacket", "Light down jacket", "a thin light down jacket", dict(role=R.OUTER, words="packable")))

# --- bottoms
_variants("tights",
    ("fishnet_tights", "Fishnet tights", "a pair of fishnet tights"),
    ("thermal_leggings", "Thermal bottoms", "a pair of thermal long johns", dict(words="long johns base layer")))
_variants("leggings",
    ("capri_leggings", "Capri leggings", "a pair of cropped capri leggings", dict(length=3.4)),
    ("biker_shorts", "Biker shorts", "a pair of tight biker cycling shorts", dict(length=2.6, words="cycling")),
    ("flared_leggings", "Flared leggings", "a pair of flared yoga leggings", dict(role=R.MID, words="yoga bootcut")),
    ("leather_leggings", "Leather leggings", "a pair of shiny faux leather leggings"))
_variants("jeans",
    ("skinny_jeans", "Skinny jeans", "a pair of skinny jeans", dict(words="slim")),
    ("straight_jeans", "Straight jeans", "a pair of straight leg jeans", dict(words="regular")),
    ("wide_leg_jeans", "Wide-leg jeans", "a pair of wide leg jeans", dict(words="palazzo")),
    ("baggy_jeans", "Baggy jeans", "a pair of baggy loose jeans", dict(words="loose skater")),
    ("mom_jeans", "Mom jeans", "a pair of high waisted mom jeans", dict(words="high waist")),
    ("bootcut_jeans", "Bootcut jeans", "a pair of bootcut jeans"),
    ("flared_jeans", "Flared jeans", "a pair of flared bell bottom jeans", dict(words="bell bottom")),
    ("ripped_jeans", "Ripped jeans", "a pair of ripped distressed jeans", dict(words="distressed")),
    ("cropped_jeans", "Cropped jeans", "a pair of cropped ankle jeans", dict(length=3.7)))
_variants("trousers",
    ("suit_trousers", "Suit trousers", "a pair of formal suit trousers", dict(words="dress pants")),
    ("pleated_trousers", "Pleated trousers", "a pair of pleated trousers"),
    ("wide_leg_trousers", "Wide-leg trousers", "a pair of wide leg trousers", dict(words="palazzo")),
    ("flared_trousers", "Flared trousers", "a pair of flared trousers", dict(words="bell bottom")),
    ("cigarette_trousers", "Cigarette trousers", "a pair of slim ankle trousers", dict(length=3.8, words="ankle slim")),
    ("linen_trousers", "Linen trousers", "a pair of linen trousers", dict(words="beach")),
    ("corduroys", "Corduroys", "a pair of corduroy pants", dict(words="cords")),
    ("leather_trousers", "Leather trousers", "a pair of leather pants"),
    ("culottes", "Culottes", "a pair of wide cropped culottes", dict(length=3.4, words="gaucho")),
    ("capri_pants", "Capri pants", "a pair of capri pants", dict(length=3.4, words="pedal pushers three quarter")),
    ("harem_pants", "Harem pants", "a pair of loose harem pants", dict(words="hippie aladdin")),
    ("paperbag_trousers", "Paperbag trousers", "a pair of paperbag waist trousers"))
_variants("chinos",
    ("cargo_pants", "Cargo pants", "a pair of cargo pants with side pockets", dict(words="utility combat")),
    ("work_pants", "Work pants", "a pair of carpenter work pants", dict(words="carpenter dungaree workwear")),
    ("hiking_pants", "Hiking pants", "a pair of outdoor hiking pants", dict(words="trekking")))
_variants("sweatpants",
    ("track_pants", "Track pants", "a pair of track pants with side stripes", dict(words="tracksuit")),
    ("pajama_pants", "Pajama pants", "a pair of pajama pants", dict(words="sleepwear pyjama lounge")),
    ("ski_pants", "Ski pants", "a pair of insulated ski pants", dict(words="snowboard salopettes")))
_variants("shorts",
    ("denim_shorts", "Denim shorts", "a pair of denim shorts", dict(words="jorts jean")),
    ("chino_shorts", "Chino shorts", "a pair of chino shorts"),
    ("bermuda_shorts", "Bermuda shorts", "a pair of knee length bermuda shorts", dict(length=2.8, words="knee")),
    ("cargo_shorts", "Cargo shorts", "a pair of cargo shorts", dict(length=2.8)),
    ("sweat_shorts", "Sweat shorts", "a pair of cotton sweat shorts", dict(words="jogger")),
    ("running_shorts", "Running shorts", "a pair of running athletic shorts", dict(words="gym sports")),
    ("basketball_shorts", "Basketball shorts", "a pair of long basketball shorts", dict(length=2.9, words="gym")),
    ("tailored_shorts", "Tailored shorts", "a pair of formal tailored shorts"),
    ("swim_shorts", "Swim shorts", "a pair of swim trunks", dict(words="trunks boardshorts swimwear")),
    ("skort", "Skort", "a skort"))
_variants("underwear",
    ("boxers", "Boxers", "a pair of boxer shorts underwear", dict(words="boxer briefs trunks underwear")))
_variants("skirt",
    ("mini_skirt", "Mini skirt", "a mini skirt", dict(length=2.3)),
    ("midi_skirt", "Midi skirt", "a midi skirt", dict(length=3.4)),
    ("maxi_skirt", "Maxi skirt", "a long maxi skirt", dict(length=3.9)),
    ("pencil_skirt", "Pencil skirt", "a tight pencil skirt", dict(length=2.9)),
    ("pleated_skirt", "Pleated skirt", "a pleated skirt", dict(length=2.6, words="tennis school")),
    ("a_line_skirt", "A-line skirt", "an a-line skirt", dict(length=2.7, words="skater")),
    ("denim_skirt", "Denim skirt", "a denim skirt", dict(length=2.4)),
    ("leather_skirt", "Leather skirt", "a leather skirt", dict(length=2.4)),
    ("wrap_skirt", "Wrap skirt", "a wrap skirt", dict(length=3.2, words="sarong")),
    ("slip_skirt", "Slip skirt", "a satin slip skirt", dict(length=3.5, words="satin silk")),
    ("tulle_skirt", "Tulle skirt", "a tulle tutu skirt", dict(length=3, words="tutu")),
    ("ruffle_skirt", "Ruffle mini skirt", "a short ruffled mini skirt", dict(length=2.4, words="rara frill")),
    ("tiered_skirt", "Tiered skirt", "a tiered ruffle skirt", dict(length=3.5, words="prairie boho")),
    ("kilt", "Kilt", "a tartan kilt", dict(length=2.9, words="tartan scottish")))

# --- one-pieces
_variants("dress",
    ("mini_dress", "Mini dress", "a short mini dress", dict(length=2.4)),
    ("midi_dress", "Midi dress", "a midi dress", dict(length=3.4)),
    ("maxi_dress", "Maxi dress", "a long maxi dress", dict(length=3.9)),
    ("cocktail_dress", "Cocktail dress", "a cocktail party dress", dict(length=2.8, words="party")),
    ("evening_gown", "Evening gown", "a long formal evening gown", dict(length=4, words="ball prom formal")),
    ("wedding_dress", "Wedding dress", "a white wedding dress", dict(length=4, words="bridal")),
    ("little_black_dress", "Little black dress", "a little black dress", dict(length=2.7, words="lbd")),
    ("sundress", "Sundress", "a light summer sundress", dict(words="summer beach")),
    ("shirt_dress", "Shirt dress", "a button-up shirt dress", dict(length=2.7)),
    ("wrap_dress", "Wrap dress", "a wrap dress", dict(length=3.1)),
    ("slip_dress", "Slip dress", "a satin slip dress", dict(length=3.3, words="satin")),
    ("bodycon_dress", "Bodycon dress", "a tight bodycon dress", dict(length=2.5, words="tight fitted")),
    ("sweater_dress", "Sweater dress", "a knit sweater dress", dict(length=2.6, words="knit jumper")),
    ("t_shirt_dress", "T-shirt dress", "a loose t-shirt dress", dict(length=2.5)),
    ("skater_dress", "Skater dress", "a fit and flare skater dress", dict(length=2.6, words="fit and flare a-line")),
    ("flapper_dress", "Flapper dress", "a 1920s flapper dress", dict(length=3.2, words="twenties gatsby")),
    ("halter_dress", "Halter dress", "a halter neck dress", dict(length=3.2)),
    ("strapless_dress", "Strapless dress", "a strapless dress", dict(length=2.6, words="bandeau tube")),
    ("tiered_dress", "Tiered dress", "a tiered ruffle dress", dict(length=3.3, words="ruffle prairie boho")),
    ("tennis_dress", "Tennis dress", "an athletic tennis dress", dict(length=2.3, words="golf sports")),
    ("ballet_dress", "Ballet dress", "a ballet tutu dress", dict(length=2.2, words="tutu ballerina")),
    ("kaftan", "Kaftan", "a long loose kaftan with wide sleeves", dict(length=3.8, words="caftan abaya boho")),
    ("pinafore", "Pinafore", "a pinafore overall dress", dict(length=2.6, words="dungaree")),
    ("qipao", "Qipao", "a chinese qipao cheongsam dress", dict(length=3.2, words="cheongsam")),
    ("nightgown", "Nightgown", "a cotton nightgown", dict(words="sleepwear nightdress")))
_variants("jumpsuit",
    ("ski_suit", "Ski suit", "a one-piece ski suit", dict(words="snowsuit snowboard")),
    ("romper", "Romper", "a short romper playsuit", dict(length=2.4, words="playsuit")),
    ("overalls", "Overalls", "a pair of denim bib overalls", dict(sleeve=0, words="dungarees bib")),
    ("boilersuit", "Boilersuit", "a workwear boilersuit coverall", dict(words="coveralls")),
    ("onesie", "Onesie", "a fleece onesie pajama", dict(words="sleepwear pyjama")),
    ("wetsuit", "Wetsuit", "a neoprene wetsuit", dict(words="surf diving")))
_variants("bra",
    ("sports_bra", "Sports bra", "an athletic sports bra", dict(length=-0.45, words="gym activewear crop")))

# --- footwear
_variants("socks",
    ("ankle_socks", "Ankle socks", "a pair of short ankle socks", dict(words="no show low")),
    ("knee_socks", "Knee socks", "a pair of knee high socks", dict(words="knee high football")),
    ("wool_socks", "Wool socks", "a pair of thick wool socks", dict(words="hiking")),
    ("leg_warmers", "Leg warmers", "a pair of leg warmers", dict(words="dance")))
_variants("sneakers",
    ("running_shoes", "Running shoes", "a pair of running shoes", dict(words="trainers sport jogging")),
    ("tennis_shoes", "Tennis shoes", "a pair of tennis court shoes", dict(words="court")),
    ("cycling_shoes", "Cycling shoes", "a pair of road cycling shoes", dict(words="bike")),
    ("high_tops", "High-tops", "a pair of high top sneakers", dict(words="basketball")),
    ("chunky_sneakers", "Chunky sneakers", "a pair of chunky dad sneakers", dict(words="dad platform")),
    ("canvas_shoes", "Canvas shoes", "a pair of low canvas sneakers", dict(words="plimsolls tennis")),
    ("slip_ons", "Slip-ons", "a pair of slip-on skate shoes", dict(words="skate")),
    ("skate_shoes", "Skate shoes", "a pair of suede skate shoes"),
    ("hiking_shoes", "Hiking shoes", "a pair of low hiking shoes", dict(words="trail trekking")),
    ("football_boots", "Football boots", "a pair of football cleats", dict(words="cleats soccer")))
_variants("boots",
    ("ankle_boots", "Ankle boots", "a pair of ankle boots", dict(words="booties")),
    ("chelsea_boots", "Chelsea boots", "a pair of chelsea boots with elastic sides"),
    ("biker_boots", "Biker boots", "a pair of buckled biker boots", dict(words="motorcycle engineer")),
    ("riding_boots", "Riding boots", "a pair of equestrian riding boots", dict(words="horse equestrian")),
    ("combat_boots", "Combat boots", "a pair of lace-up combat boots", dict(words="military lace-up")),
    ("hiking_boots", "Hiking boots", "a pair of hiking boots", dict(words="trekking mountain")),
    ("work_boots", "Work boots", "a pair of leather work boots"),
    ("chukka_boots", "Chukka boots", "a pair of suede chukka desert boots", dict(words="desert")),
    ("cowboy_boots", "Cowboy boots", "a pair of western cowboy boots", dict(words="western")),
    ("knee_boots", "Knee-high boots", "a pair of knee high boots", dict(words="riding tall")),
    ("over_knee_boots", "Over-the-knee boots", "a pair of over the knee boots", dict(words="thigh high")),
    ("rain_boots", "Rain boots", "a pair of rubber rain boots", dict(words="wellies wellington rubber")),
    ("snow_boots", "Snow boots", "a pair of insulated snow boots", dict(words="winter")),
    ("sheepskin_boots", "Sheepskin boots", "a pair of sheepskin boots", dict(words="shearling")))
_variants("dress_shoes",
    ("oxfords", "Oxfords", "a pair of oxford shoes"),
    ("derbies", "Derbies", "a pair of derby shoes"),
    ("brogues", "Brogues", "a pair of brogue wingtip shoes", dict(words="wingtip")),
    ("monk_straps", "Monk straps", "a pair of monk strap shoes", dict(words="buckle")))
_variants("loafers",
    ("penny_loafers", "Penny loafers", "a pair of penny loafers"),
    ("tassel_loafers", "Tassel loafers", "a pair of tassel loafers"),
    ("boat_shoes", "Boat shoes", "a pair of leather boat shoes", dict(words="deck")),
    ("moccasins", "Moccasins", "a pair of moccasins", dict(words="driving")),
    ("ballet_flats", "Ballet flats", "a pair of ballet flats", dict(words="ballerinas flats")),
    ("mary_janes", "Mary Janes", "a pair of mary jane shoes with a strap"),
    ("mules", "Mules", "a pair of backless mules", dict(words="backless")),
    ("espadrilles", "Espadrilles", "a pair of espadrilles", dict(words="rope")),
    ("slippers", "Slippers", "a pair of house slippers", dict(words="house indoor")))
_variants("sandals",
    ("flip_flops", "Flip-flops", "a pair of flip flops", dict(words="thongs beach")),
    ("slides", "Slides", "a pair of slide sandals", dict(words="pool sliders")),
    ("sport_sandals", "Sport sandals", "a pair of strappy sport sandals", dict(words="hiking")),
    ("gladiator_sandals", "Gladiator sandals", "a pair of tall gladiator sandals", dict(words="roman")),
    ("clogs", "Clogs", "a pair of clogs", dict(words="rubber garden")))
_variants("heels",
    ("pumps", "Pumps", "a pair of closed toe pumps", dict(words="court")),
    ("stilettos", "Stilettos", "a pair of stiletto heels"),
    ("block_heels", "Block heels", "a pair of block heel shoes", dict(words="chunky")),
    ("kitten_heels", "Kitten heels", "a pair of kitten heels", dict(words="low")),
    ("heeled_sandals", "Heeled sandals", "a pair of strappy heeled sandals", dict(words="strappy")),
    ("wedges", "Wedges", "a pair of wedge shoes"),
    ("platforms", "Platforms", "a pair of platform heels"),
    ("heeled_boots", "Heeled boots", "a pair of high heel ankle boots", dict(words="booties")))

# --- accessories
_variants("hat",
    ("fedora", "Fedora", "a fedora hat", dict(words="trilby")),
    ("cloche", "Cloche", "a cloche bell hat", dict(words="twenties bell")),
    ("chef_hat", "Chef hat", "a white chef hat", dict(words="toque cook")),
    ("santa_hat", "Santa hat", "a red santa hat", dict(words="christmas xmas")),
    ("swim_cap", "Swim cap", "a silicone swimming cap", dict(words="pool")),
    ("veil", "Veil", "a bridal veil", dict(words="wedding bridal")),
    ("bike_helmet", "Bike helmet", "a bicycle helmet", dict(words="cycling bicycle")),
    ("riding_helmet", "Riding helmet", "an equestrian riding helmet", dict(words="horse equestrian")),
    ("motorcycle_helmet", "Motorcycle helmet", "a full face motorcycle helmet", dict(words="moto biker")),
    ("panama_hat", "Panama hat", "a straw panama hat", dict(words="straw")),
    ("sun_hat", "Sun hat", "a wide brim sun hat", dict(words="straw floppy beach")),
    ("bucket_hat", "Bucket hat", "a bucket hat", dict(words="fisherman")),
    ("cowboy_hat", "Cowboy hat", "a cowboy hat", dict(words="western")),
    ("bowler_hat", "Bowler hat", "a bowler hat", dict(words="derby")),
    ("top_hat", "Top hat", "a black top hat"))
_variants("cap",
    ("snapback", "Snapback", "a flat brim snapback cap", dict(words="flat brim")),
    ("trucker_cap", "Trucker cap", "a mesh trucker cap", dict(words="mesh")),
    ("field_cap", "Field cap", "a military patrol cap", dict(words="army patrol")),
    ("flat_cap", "Flat cap", "a tweed flat cap", dict(words="newsboy ivy")),
    ("visor", "Visor", "a sun visor", dict(words="tennis golf")))
_variants("beanie",
    ("pom_beanie", "Pom beanie", "a beanie with a pom pom", dict(words="bobble")),
    ("beret", "Beret", "a wool beret", dict(words="french")),
    ("trapper_hat", "Trapper hat", "a fur trapper hat with ear flaps", dict(words="ushanka ear flaps")),
    ("earmuffs", "Earmuffs", "a pair of earmuffs"),
    ("turban", "Turban", "a fabric turban head wrap", dict(words="head wrap")))
_variants("glasses",
    ("swim_goggles", "Swim goggles", "a pair of swimming goggles", dict(words="pool")),
    ("round_glasses", "Round glasses", "a pair of round frame glasses"),
    ("ski_goggles", "Ski goggles", "a pair of ski goggles", dict(words="snowboard")))
_variants("sunglasses",
    ("aviators", "Aviators", "a pair of aviator sunglasses", dict(words="pilot")),
    ("wayfarers", "Wayfarers", "a pair of square wayfarer sunglasses", dict(words="square")),
    ("cat_eye_sunglasses", "Cat-eye sunglasses", "a pair of cat eye sunglasses"),
    ("sport_sunglasses", "Sport sunglasses", "a pair of wraparound sport sunglasses", dict(words="cycling wraparound")))
_variants("tie",
    ("skinny_tie", "Skinny tie", "a skinny necktie", dict(words="slim")),
    ("knit_tie", "Knit tie", "a knitted necktie"))
_variants("necklace",
    ("chain", "Chain", "a metal chain necklace", dict(words="gold silver")),
    ("pendant", "Pendant", "a necklace with a pendant", dict(words="locket")),
    ("pearl_necklace", "Pearl necklace", "a pearl necklace", dict(words="pearls")),
    ("choker", "Choker", "a choker necklace"))
_variants("face_mask",
    ("balaclava", "Balaclava", "a knit balaclava", dict(words="ski mask")),
    ("face_bandana", "Face bandana", "a bandana worn over the face", dict(words="gaiter")))
_variants("headband",
    ("headphones", "Headphones", "a pair of over-ear headphones", dict(slot=S.HEAD, words="headset")))
_variants("scarf",
    ("infinity_scarf", "Infinity scarf", "an infinity loop scarf", dict(words="snood loop")),
    ("blanket_scarf", "Blanket scarf", "a large blanket scarf", dict(words="pashmina wrap")),
    ("silk_scarf", "Silk scarf", "a square silk scarf", dict(words="foulard neckerchief")),
    ("shawl", "Shawl", "a shawl wrap", dict(words="pashmina stole")),
    ("bandana", "Bandana", "a paisley bandana", dict(words="neckerchief")),
    ("neck_warmer", "Neck warmer", "a fleece neck warmer gaiter", dict(words="snood buff gaiter")))
_variants("belt",
    ("wide_belt", "Wide belt", "a wide waist belt", dict(words="corset obi")),
    ("chain_belt", "Chain belt", "a metal chain belt"),
    ("fabric_belt", "Fabric belt", "a woven canvas belt", dict(words="canvas webbing woven")),
    ("cummerbund", "Cummerbund", "a black satin cummerbund", dict(words="sash black tie")))
_variants("watch",
    ("smartwatch", "Smartwatch", "a smartwatch", dict(words="fitness")),
    ("fitness_band", "Fitness band", "a fitness tracker band", dict(words="tracker")))
_variants("bracelet",
    ("bangle", "Bangle", "a metal bangle"),
    ("cuff_bracelet", "Cuff bracelet", "a wide cuff bracelet"),
    ("beaded_bracelet", "Beaded bracelet", "a beaded bracelet", dict(words="beads friendship")),
    ("wristband", "Wristband", "a sports sweat wristband", dict(words="sweatband")))
_variants("gloves",
    ("opera_gloves", "Opera gloves", "a pair of long evening gloves", dict(words="long evening elbow")),
    ("leather_gloves", "Leather gloves", "a pair of leather gloves"),
    ("knit_gloves", "Knit gloves", "a pair of knit gloves", dict(words="wool")),
    ("mittens", "Mittens", "a pair of mittens"),
    ("fingerless_gloves", "Fingerless gloves", "a pair of fingerless gloves"),
    ("ski_gloves", "Ski gloves", "a pair of padded ski gloves", dict(words="snowboard winter")))
_variants("bag",
    ("shopping_bag", "Shopping bag", "a paper shopping bag", dict(words="paper")),
    ("suitcase", "Suitcase", "a travel suitcase", dict(words="luggage trolley")),
    ("tote_bag", "Tote bag", "a tote bag", dict(words="shopper canvas")),
    ("crossbody_bag", "Crossbody bag", "a small crossbody bag", dict(words="camera bag")),
    ("shoulder_bag", "Shoulder bag", "a shoulder bag", dict(words="hobo")),
    ("clutch", "Clutch", "an evening clutch bag", dict(words="evening pouch")),
    ("satchel", "Satchel", "a leather satchel bag"),
    ("messenger_bag", "Messenger bag", "a canvas messenger bag", dict(words="laptop")),
    ("briefcase", "Briefcase", "a leather briefcase", dict(words="laptop business")),
    ("belt_bag", "Belt bag", "a fanny pack belt bag", dict(words="fanny pack bum bag waist")),
    ("duffel_bag", "Duffel bag", "a duffel gym bag", dict(words="gym weekender travel")),
    ("bucket_bag", "Bucket bag", "a drawstring bucket bag"),
    ("wallet", "Wallet", "a leather wallet", dict(words="purse card holder")))
_variants("backpack",
    ("mini_backpack", "Mini backpack", "a small mini backpack"),
    ("laptop_backpack", "Laptop backpack", "a laptop backpack", dict(words="work school")),
    ("drawstring_bag", "Drawstring bag", "a drawstring gym sack", dict(words="gym sack")))


def lineage(subcategory: Optional[str]) -> List[str]:
    """[type, its parent, ..., the root of the family]; [] for an unknown type."""
    out = []
    while subcategory in SUBCATEGORIES:
        out.append(subcategory)
        subcategory = SUBCATEGORIES[subcategory].like
    return out


def family(subcategory: Optional[str]) -> Optional[str]:
    """The root type of a variant ("turtleneck" -> "sweater"); a root is its own."""
    return (lineage(subcategory) or [None])[-1]


def lookup(table: dict, subcategory: Optional[str], default=None):
    """The entry of a per-type table for a type, or for its closest parent."""
    return next((table[s] for s in lineage(subcategory) if s in table), default)


Subcategory = Enum("Subcategory", {k.upper(): k for k in SUBCATEGORIES}, type=str)

# Draw order, bottom to top. A (slot, role) band; gaps leave room for
# special cases (tucked tops, trousers tucked into boots).
BANDS: Dict[str, int] = {
    "bag.accessory": 0,
    "legs.base": 10,     # tights under everything on the legs
    "feet.base": 15,     # socks
    "torso.base": 20,    # undershirt
    # 25: tucked tops (under the trousers)
    # 27: trousers tucked into boots (under the shoes)
    "feet.mid": 28,      # shoes; trousers cover their tops by default
    "legs.mid": 30,      # trousers, shorts, skirt
    "full.mid": 32,      # dress
    "waist.accessory": 35,  # belt: over trousers, tucked tops and dresses;
                            # under an untucked top, which hides it
    "torso.mid": 40,     # t-shirt, shirt (untucked)
    "neck.base": 42,     # necklace
    "straps.accessory": 44,  # suspenders: over the shirt, under knitwear and jackets
    "neck.mid": 45,      # tie: over the shirt, under knitwear and jackets
    "torso.insulation": 50,
    "torso.outer": 60,
    "chest.accessory": 65,  # brooch, pocket square: on the jacket
    "torso.over": 70,
    "neck.over": 75,     # scarf over the coat
    "ankle.accessory": 29,  # anklet: over socks and shoes, under trousers
    "wrist.accessory": 80,
    "fingers.accessory": 79,  # rings: under gloves
    "hands.accessory": 80,
    "face.accessory": 83,
    "ears.accessory": 84,
    "eyes.accessory": 85,
    "hair.accessory": 88,
    "head.accessory": 90,
    "held.accessory": 95,
}
TUCKED_BAND = 25
INTO_SHOES_BAND = 27


def band(subcategory: Optional[str]) -> Optional[int]:
    sub = SUBCATEGORIES.get(subcategory or "")
    return BANDS.get(f"{sub.slot.value}.{sub.role.value}") if sub else None


class Placed(NamedTuple):
    """What the sort needs about one outfit item."""
    subcategory: Optional[str]
    tucked: Optional[bool] = None       # tops; None = subcategory default
    into_shoes: bool = False            # trousers tucked into boots/shoes
    layer_offset: int = 0               # manual reorder within the band


def z_of(p: Placed) -> int:
    sub = SUBCATEGORIES.get(p.subcategory or "")
    b = band(p.subcategory)
    if sub is None or b is None:
        return 50  # unknown type: middle of the stack
    if sub.slot == Slot.TORSO and sub.role in (Role.BASE, Role.MID, Role.INSULATION):
        tucked = sub.tucked if p.tucked is None else p.tucked
        if tucked and sub.role != Role.BASE:
            return TUCKED_BAND
    if sub.slot == Slot.LEGS and sub.role == Role.MID and p.into_shoes:
        return INTO_SHOES_BAND
    return b


def draw_order(items: List[Placed]) -> List[int]:
    """Indices of `items` bottom to top. Stable: ties keep list order."""
    return sorted(range(len(items)), key=lambda i: (z_of(items[i]), items[i].layer_offset, i))


def warnings(subcategories: List[Optional[str]]) -> List[str]:
    """Soft checks shown in the editor; never blocking."""
    subs = [SUBCATEGORIES[s] for s in subcategories if s in SUBCATEGORIES]
    out = []
    count = lambda pred: sum(1 for s in subs if pred(s))
    if count(lambda s: s.slot == Slot.FULL) and count(lambda s: s.slot == Slot.LEGS and s.role == Role.MID):
        out.append("A dress with trousers or a skirt")
    if count(lambda s: s.slot == Slot.TORSO and s.role == Role.OVER) > 1:
        out.append("More than one coat")
    if count(lambda s: s.slot == Slot.FEET and s.role == Role.MID) > 1:
        out.append("More than one pair of shoes")
    if count(lambda s: s.slot == Slot.LEGS and s.role == Role.MID) > 1:
        out.append("More than one pair of trousers/shorts/skirt")
    if count(lambda s: s.slot == Slot.HEAD) > 1:
        out.append("More than one hat")
    return out


LENGTHS = {k: v.length for k, v in SUBCATEGORIES.items() if v.length is not None}


def as_json() -> dict:
    """Served to the app (GET /meta/layering)."""
    return {
        "format": FORMAT,
        "subcategories": {
            k: {"category": v.category, "slot": v.slot.value, "role": v.role.value,
                "label": v.label, "tucked_default": v.tucked, "band": band(k), "family": family(k),
                "length": lookup(LENGTHS, k), "words": v.words}
            for k, v in SUBCATEGORIES.items()
        },
        "bands": BANDS,
        "tucked_band": TUCKED_BAND,
        "into_shoes_band": INTO_SHOES_BAND,
    }


if __name__ == "__main__":
    # self-check: the classic stacks from plan 11
    def order(*specs):
        items = [Placed(*s) if isinstance(s, tuple) else Placed(s) for s in specs]
        return [items[i].subcategory for i in draw_order(items)]

    assert order("shorts", "tights") == ["tights", "shorts"]
    assert order("belt", "trousers", "shirt") == ["shirt", "trousers", "belt"]          # tucked shirt
    assert order("belt", "trousers", ("shirt", False)) == ["trousers", "belt", "shirt"]  # untucked hides belt
    assert order("scarf", "coat", "blazer", "sweater", "tie", "shirt") == \
        ["shirt", "tie", "sweater", "blazer", "coat", "scarf"]
    assert order("sneakers", "socks") == ["socks", "sneakers"]
    assert order("boots", "jeans") == ["boots", "jeans"]                                  # jeans over boots
    assert order(("jeans", None, True), "boots") == ["jeans", "boots"]                    # tucked into boots
    assert order("t_shirt", "jeans") == ["jeans", "t_shirt"]                              # tee untucked by default
    assert order("dress", "tights", "coat") == ["tights", "dress", "coat"]
    assert order("belt", "dress") == ["dress", "belt"]
    assert order("cap", "sunglasses", "watch", "hoodie") == ["hoodie", "watch", "sunglasses", "cap"]
    assert order(("coat", None, False, 1), ("parka", None, False, 0)) == ["parka", "coat"]  # manual order
    assert warnings(["dress", "jeans"]) == ["A dress with trousers or a skirt"]
    assert warnings(["shirt", "jeans", "sneakers"]) == []
    # families: tables written for the root types serve their variants
    assert lineage("turtleneck") == ["turtleneck", "sweater"] and family("t_shirt") == "t_shirt"
    assert lookup({"sweater": 1, "cable_knit": 2}, "turtleneck") == 1 and lookup({"sweater": 1, "cable_knit": 2}, "cable_knit") == 2
    assert lookup({}, "turtleneck") is None and lineage("nope") == [] and family(None) is None
    assert order("coat", "waistcoat", "tie", "dress_shirt", "suit_jacket") == \
        ["dress_shirt", "tie", "waistcoat", "suit_jacket", "coat"]
    assert order("suspenders", ("shirt", False), "cardigan") == ["shirt", "suspenders", "cardigan"]
    assert order("jeans", "anklet", "knee_socks") == ["knee_socks", "anklet", "jeans"]
    assert as_json()["subcategories"]["turtleneck"]["length"] == SUBCATEGORIES["sweater"].length
    assert all(band(k) is not None for k in SUBCATEGORIES)
    labels = [v.label.lower() for v in SUBCATEGORIES.values()]
    assert len(set(labels)) == len(labels), "two types share a label"
    assert len({v.prompt for v in SUBCATEGORIES.values()}) == len(SUBCATEGORIES)
    assert all(v.category in {"top", "bottom", "dress", "outerwear", "shoes", "accessory"}
               for v in SUBCATEGORIES.values())
    roots = sum(v.like is None for v in SUBCATEGORIES.values())
    print(f"layering ok: {len(SUBCATEGORIES)} types in {roots} families")
