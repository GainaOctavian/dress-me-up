"""Add garment models from the MakeHuman asset packs to this folder.

Usage: python app/infra/clothes/add_models.py <packs>
  <packs>/<pack>/<model>/ = the `clothes/<model>` folders of the packs listed at
  https://static.makehumancommunity.org/assets/assetpacks.html

Copies the models of MODELS that aren't here yet and writes their README rows
(attribution). The licence is read from the file itself, not only from the
catalog, which calls some AGPL and non-commercial models free: those stop the
import. Kept: binding, mesh, material and its diffuse texture at 1024 px.
"""
import re
import shutil
import sys
import urllib.request
from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
CATALOG = "https://static.makehumancommunity.org/assets/assetpacks/{}.html"
FREE = re.compile(r"cc[ _-]*0|creative commons zero|cc[ _-]*by(?![ _-]*(nc|nd|sa))", re.I)
NOT_FREE = re.compile(r"gpl|\bnc\b|\bnd\b|\bsa\b|-(nc|nd|sa)\b", re.I)

# pack -> models. "!" = without its texture: the print on it (slogans, logos,
# dots, tartan) would show through the photo's colour, as shading
MODELS = {
    "shirts01": "toigo_bodice-style_top toigo_fisherman_sweater toigo_turtleneck_halter_top!",
    "shirts02": "elvs_male_boho_top1! mindfront_lusekofta! punkduck_off-shoulder_long-sleeve_top",
    "shirts03": "elvs_male_tankshirt1 elvs_ruffle_sleeve_peasant_blouse_1! mindfront_tank_top_01 punkduck_retro_top "
                "punkduck_sleeveless_crop_top punkduck_spaghetti_strap_tank_top punkduck_tube_top",
    "pants01": "toigo_harem_pants!",
    "pants02": "elvs_gored_elephant_pants! elvs_jeans_bootcut elvs_jeans_straight_leg mindfront_female_trousers_1 "
               "mindfront_male_trousers_1 mindfront_male_trousers_2 punkduck_female_tight_jeans punkduck_male_classic_jeans",
    "pants03": "elvs_male_swim_shorts1! elvs_male_trouser_short_1 elvs_male_trouser_short_2 elvs_retro_girly_shorts1! "
               "mindfront_male_swimming_trunks_01 mindfront_male_swimming_trunks_02! mindfront_male_swimming_trunks_03 "
               "punkduck_female_short_jeans",
    "skirts01": "toigo_long_full_skirt! toigo_tiered_skirt!",
    "skirts02": "elvs_asymmetrical_skirt elvs_pencil_skirt elvs_pleated_plaid_mini_skirt! punkduck_black_mini_skirt "
                "punkduck_jeans_skirt punkduck_retro_polka_dot_skirt! punkduck_skirt_native_american_fashion!",
    "dress01": "aethelraed_flapper_dress! mindfront_kimono! toigo_camisole_dress_with_full_skirt! "
               "toigo_dress_with_tiered_skirt! toigo_halter_dress_midi! toigo_keyhole_neck_dress!",
    "dress03": "mindfront_ballet_dress_the_swan mindfront_f_dress_01 mindfront_f_dress_02 mindfront_f_dress_07! "
               "mindfront_f_dress_09 mindfront_f_dress_11! punkduck_black_cocktail_dress punkduck_evening_gown "
               "punkduck_medieval_dress! punkduck_middle_length_qipao! punkduck_tube_dress punkduck_winter_coat",
    "shoes01": "culturalibre_hero_boots_2 culturalibre_hero_boots_3 culturalibre_heroine_boots_1 toigo_ballet_flats "
               "toigo_mj_cloth_shoes",
    "shoes02": "culturalibre_sneakers! elvs_flatshoe_plain1! elvs_male_flip_flop_sandals1! punkduck_comfortable_sneakers "
               "punkduck_cycling_shoes! punkduck_tennis_shoes!",
    "shoes03": "mindfront_shoes_biker_boots_female mindfront_shoes_biker_boots_male punkduck_female_half-boots "
               "punkduck_female_knee_boots punkduck_riding_boots punkduck_winter_boots",
    "suits02": "culturalibre_hero_suit_1!",
    "suits03": "elvs_emt_uniform_jacket_female! elvs_emt_uniform_jacket_male! elvs_emt_uniform_pants_female "
               "elvs_emt_uniform_pants_male elvs_halter_style_pantsuit1 elvs_male_coveralls_1! punkduck_tennis_dress!",
    "hats01": "aethelraed_unraed_cloche_hat! toigo_maga_hat!",
    "hats02": "culturalibre_motorcycle_helmet!",
    "hats03": "culturalibre_cl_bowler_hat culturalibre_cl_don_quixote_hat elvs_charity_veil1 elvs_male_flat_cap1 "
              "elvs_santa_hat! elvs_slouchy_beanie1 elvs_tophat1 elvs_unisex_chef_hat_1 mindfront_fishing_hat_01 "
              "mindfront_sherpa_hat! punkduck_sun_visor_sports_visor! punkduck_swim_cap!",
    "hats04": "punkduck_bicycle_helmet_time_trial_aero_helmet! punkduck_riding_helmet",
    "glasses01": "spamrakuen_sagerfrogs_glasses_01! toigo_round_glasses_leopard!",
    "glasses02": "elvs_covid_goggles1! punkduck_goggles! punkduck_sport-sunglasses!",
    "gloves01": "toigo_gloves_long",
    "masks01": "culturalibre_hero-heroine_hood_1! joepal_medical_mouth_protection",
    "masks02": "culturalibre_bandana_mask!",
    "equipment03": "culturalibre_suitcase elvs_sling_purse1 mindfront_tactical_vest_female! mindfront_tactical_vest_male! "
                   "punkduck_shopping_bag01! punkduck_wireless_headset!",
    "underwear02": "mindfront_bikini_01 punkduck_sport_bra! punkduck_sport_briefs!",
    "underwear03": "joepal_plain_bra mindfront_f_one-piece_swimsuit_01 punkduck_halterneck_romper",
    "underwear04": "joepal_crude_high_socks toigo_leg_warmer_socks",
    "makehuman_system_assets": "fedora01",
}


def licence(mhclo: Path) -> str:
    """The licence named in the file's header ("" if none)."""
    head = mhclo.read_text("utf-8", "replace")[:4000]
    if "explicitly released as CC0" in head:
        return "CC0"
    return " ".join(re.findall(r"(?im)^#\s*licen[sc]e[d:]*\s*(.+?)\s*$", head))


def catalog(pack: str) -> dict:
    """model -> (author, source url, licence) from the pack's page."""
    req = urllib.request.Request(CATALOG.format(pack), headers={"User-Agent": "makehuman-assets-fetch/1.0"})
    html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    rows = re.findall(r"<td>([\w.\-]+)</td>\s*<td>([^<]*)</td>\s*<td>(?:<a href=\"([^\"]*)\"[^>]*>)?[^<]*(?:</a>)?</td>\s*"
                      r"<td>([^<]*)</td>", html)
    return {name: (author.strip(), url, lic.strip()) for name, author, url, lic in rows}


def add(src: Path, plain: bool) -> None:
    out = HERE / src.name
    out.mkdir()
    clo = next(src.glob("*.mhclo"))
    text = clo.read_text("utf-8", "replace")
    names = dict(l.split(maxsplit=1) for l in text.splitlines() if l.startswith(("obj_file ", "material ")))
    shutil.copy(clo, out)
    shutil.copy(src / names["obj_file"].strip(), out)
    mat = src / names["material"].strip() if "material" in names else None
    if not mat or not mat.is_file():
        return
    lines = mat.read_text("utf-8", "replace").splitlines()
    for line in list(lines):
        if line.startswith("diffuseTexture"):
            tex = src / Path(line.split(maxsplit=1)[1].strip()).name
            if plain or not tex.is_file():
                lines.remove(line)
                continue
            im = Image.open(tex)
            im.thumbnail((1024, 1024))
            im.save(out / tex.name)
    (out / mat.name).write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    packs = Path(sys.argv[1])
    rows = []
    for pack, names in MODELS.items():
        info = None
        for name in names.split():
            plain, name = name.endswith("!"), name.rstrip("!")
            if (HERE / name).exists():
                continue
            info = info or catalog(pack)
            author, url, listed = info[name]
            own = licence(next((packs / pack / name).glob("*.mhclo")))
            for lic in filter(None, (own, listed)):
                if NOT_FREE.search(lic) or not FREE.search(lic):
                    sys.exit(f"{name}: licence '{lic}' is not CC0 / CC-BY")
            add(packs / pack / name, plain)
            lic = re.sub(r"\s*\(.*", "", own) or listed
            rows.append(f"| `{name}` | {'Texture dropped. ' if plain else ''}From {pack}. | {author} | {lic} | {url} |")
            print("added", name, "-", lic)
    if rows:
        readme = HERE / "README.md"
        raw = readme.read_bytes()
        nl = b"\r\n" if b"\r\n" in raw else b"\n"
        readme.write_bytes(raw.rstrip() + nl + nl.join(r.encode() for r in rows) + nl)
    print(len(rows), "models added")
