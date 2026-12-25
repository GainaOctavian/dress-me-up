# Garment models (plan 19)

3D clothes from the MakeHuman Community asset packs (https://static.makehumancommunity.org/assets/assetpacks.html;
which model comes from which pack: `MODELS` in `add_models.py`, which adds new ones and checks their licence). CC0 and CC-BY (3.0/4.0)
(attribution required: keep the table below; checked against each pack's catalog; files whose own header says AGPL
were left out, even when the catalog says otherwise). Jackets, blazers, the tie and the bow tie are cut out of the
Suits 01 suits by `split_parts.py` (run it again after changing `PARTS`). A texture PIL can't read is skipped (the
garment then has no shading detail). Kept: the `.mhclo` binding, the `.obj` mesh, the `.mhmat`
material and its diffuse texture shrunk to 1024 px (the renderer only uses it for shading detail; the
colour comes from the user's photo). Normal/spec/height maps were dropped, and so were diffuse textures with a print or
logo on them (it would show through the user's photo).

Licence note: in 12 models (`culturalibre_*` hats, hood, bandana, boots, suit, helmet, sneakers, suitcase, and
`punkduck_female_tight_jeans`) the `.obj` header reads "author Unknown, license AGPL3", while the `.mhclo` names the
author and a CC0 / CC-BY licence, as the catalog does. We go by the author's `.mhclo`; the `.obj` line looks like the
exporter's default. Confirm with the authors before a commercial launch.

| Folder | Description | Author | License | Source |
|---|---|---|---|---|
| `elvs_crude_t-shirt_male` | A version of the Crude T-shirt for female models by Joel Palmius for Male Makehuman models. Basic Template included. Do as you wish with it. | Elvaerwyn | CC0 | http://www.makehumancommunity.org/node/1416 |
| `joepal_crude_t-shirt_female` | Seems I forgot to upload this one when I made the crude series. The crude series of clothes are intended as starting points for further development. They are mostly low-poly and intended for subdivision and may therefore look a bit clunky inside MakeHuman . Each piece comes with a plain diffuse texture where the faces have been painted plain white. If you modify or texture paint one of the pieces in this series and want to share just upload it again here as if you were the original author of it. | Joel Palmius | CC0 | http://www.makehumancommunity.org/node/894 |
| `namuhekam_male_polo_shirt` | Basic polo shirt for men. Use a subdivision modifier to improve the appearance of the geometry. Also fits females with additional tweaking to the mesh. Greater deformations in extremes on muscle slider. It has not been tested in older versions of MakeHuman. | namuhekam | CC0 | http://www.makehumancommunity.org/node/2909 |
| `toigo_wool_pants` | This is a pair of wool pants designed for male humans but will fit other average humans too. Several other colors are in Materials. Illustration also pictures Shoes Monk Strap male by Mindfront. http://www.makehumancommunity.org/clothes/shoes_monk_strap_male.html | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1194 |
| `toigo_tiered_mini_skirt` | This is a mini tiered skirt that will fit most female humans and some males. Some slight adjustments may be needed for toddler senior and plus-size humans. I have included diffuse specular and normal maps and the .mhmat file should get them all imported into Blender where their properties can be adjusted according to preference and render engine. Kendra is also wearing my Bodice-style Top http://www.makehumancommunity.org/clothes/bodicestyle_top.html  | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1668 |
| `toigo_shift_dress` | This is a simple shift dress. It was made with the Blender cloth simulator. Illustration shows dress with subsurf of two. A diffuse texture is included. Jacklyn is also wearing my Heels with Lace Frill Socks http://www.makehumancommunity.org/clothes/heels_with_lace_frill_socks.html in Black and White http://www.makehumancommunity.org/content/heels_with_lace_frill_socks_black_and_white.html . | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1724 |
| `toigo_ankle_boots_male` | This is a pair of ankle boots that will fit most male humans. I have included diffuse specular and normal maps and the .mhmat file should get them all imported into Blender where their properties can be adjusted according to preference and render engine. These boots have the same UV mapping as my Ankle Boots http://www.makehumancommunity.org/clothes/ankle_boots.html . Illustration shows boots with subsurf of two and a mean crease of one around the heel and sole edge loops. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1743 |
| `toigo_flats` | Classic flat shoes for women. Five more colors are available in Materials. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1117 |
| `elvs_male_shirt_untucked_bd1` | A shirt for makehuman male models consisting of a buttoned untucked shirt. Quad based model and one simple texture included. | Elvaerwyn | CC-BY 4.0 | http://www.makehumancommunity.org/node/1800 |
| `elvs_hooded_sweat_jacket1` | A hooded sweat jacket with zip front for female makehuman models. Hood is in the down position zip is up. Fits with a tight fitting shirt underneath it. Basic texture included. | Elvaerwyn | CC-BY 4.0 | http://www.makehumancommunity.org/node/1450 |
| `mindfront_knitted_sweater_02` | Tags: Sweater. Unisex hand knitted sweater. In Blender use the 'solidify' modifier with 'Thickness' about 4mm and 'Fill Rim' and 'Only Rim' to give it some thickness. Preview image rendered in Blender Cycles. | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/661 |
| `mindfront_cardigan_long_open_front` | Tags: Female Sweater Cardigan. Long open-front cardigan. Loose knitted net fabric uses the alpha channel for transparency. Looks best with at least one level of subsurf. In Blender use the Solidify modifier with thickness about 3mm fill rim and only rim to give the fabric some thickness. The preview image is rendered in Blender Cycles and I used proportional edit and sculpt to adjust the cardigan to fit the character and pose. | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/1528 |
| `mindfront_patrol_cap` | Tags: Hats Cap. A simple patrol cap hat with four materials and slightly different diffuse textures and normal maps if you want to use more than one and dont want them to look all the same. The other three materials and textures are in http://www.makehumancommunity.org/materials.html | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/841 |
| `elvs_male_trilby_hat` | A Trilby hat for Makehuman models. Made to fit over most system makehuman male hair. One texture included more to follow soon hopefully. | Elvaerwyn | CC-BY 4.0 | http://www.makehumancommunity.org/node/1413 |
| `mindfront_knitted_hat_01` | Tags: Hats. Hand knitted hat. In Blender use the 'solidify' modifier with 'Thickness' about 6mm and 'Fill Rim' and 'Only Rim' to give it some thickness. Preview image rendered in Blender Cycles. | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/745 |
| `spamrakuen_tbm_glasses_frames_01` | Simple glasses model 'Glasses Frames 01' taken from 'The Base Mesh' website CC0 . | spamrakuen | CC0 | http://www.makehumancommunity.org/node/3330 |
| `elvs_ladies_sunglass1` | A sunglasses accessory for Makehuman female models. | Elvaerwyn | CC-BY 4.0 | http://www.makehumancommunity.org/node/1414 |
| `punkduck_running_shoes_01` | Typical light-weight running shoes used for long-distance running and triathlon. Delete groups are used. | punkduck | CC-BY 3.0 | http://www.makehumancommunity.org/node/570 |
| `mindfront_shoes_oxford_male` | Tags: Shoes Male Elegant. Cheap shoes model Oxford or circus clown . Something of a rush job I did a while ago when I needed shoes for my scene 'It Begins' thereof are neither mesh and the texturing especially carefully made. The UV mapping could have been better. It was impossible to get them to work as unisex exported with the 'Base mesh with the Helpers' so I made two versions. This version is exported with 'Average Male With Helpers'. The specular map texture is in this case adapted to Blender Internal. The preview is rendered in Blender Cycles. | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/620 |
| `mindfront_shoes_oxford_female` | Tags: Shoes Female Elegant. Cheap shoes model Oxford or circus clown . Something of a rush job I did a while ago when I needed shoes for my scene 'It Begins' thereof are neither mesh and the texturing especially carefully made. The UV mapping could have been better. It was impossible to get them to work as unisex exported with the 'Base mesh with the Helpers' so I made two versions. This version is exported with 'Average Female With Helpers'. The specular map texture is in this case adapted to Blender Internal. The preview is rendered in Blender Cycles. | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/619 |
| `mindfront_shoes_monk_strap_male` | Tags: Shoes Male Elegant. I tried to make the shoes unisex with 'Base Mesh With Helpers' but it was impossible to get them to work in both directions so I made two versions this is done with 'Average Male With Helpers'. The preview image is rendered in Blender Cycles. | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/622 |
| `mindfront_shoes_monk_strap_female` | Tags: Shoes Female Elegant. I tried to make the shoes unisex with 'Base Mesh With Helpers' but it was impossible to get them to work in both directions so I made two versions this is done with 'Average Female With Helpers'. The preview image is rendered in Blender Cycles. | Mindfront | CC-BY 4.0 | http://www.makehumancommunity.org/node/621 |
| `elvs_caesar_sandals1` | A pair of sandals for makehuman female models in dramatic fashion knee height with flat foot. Tri mesh but loads in mh the same. One texture included. | Elvaerwyn | CC-BY 4.0 | http://www.makehumancommunity.org/node/1915 |
| `toigo_stiletto_booties` | This is a pair of booties with stiletto heels. They will fit average female -- age weight muscle height and proportions -- humans. I have included diffuse specular and normal maps and the .mhmat file should get them all imported into Blender where their properties can be adjusted according to preference and render engine. Four additional colors are available in Materials. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1694 |
| `toigo_ankle_boots_female` | This is a pair of ankle boots that will fit most female humans. I have included diffuse specular and normal maps and the .mhmat file should get them all imported into Blender where their properties can be adjusted according to preference and render engine. Illustration shows shoes with subsurf of two and a mean crease of one around the heel and sole edge loops. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1738 |
| `joepal_crude_low_socks` | The crude series of clothes are intended as starting points for further development. They are mostly low-poly and intended for subdivision and may therefore look a bit clunky inside MakeHuman . Each piece comes with a plain diffuse texture where the faces have been painted plain white. If you modify or texture paint one of the pieces in this series and want to share just upload it again here as if you were the original author of it. | Joel Palmius | CC0 | http://www.makehumancommunity.org/node/32 |
| `toigo_gloves_short` | This is a pair of gloves that will fit most humans. One diffuse texture is included. Illustration shows gloves with subsurf of two. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1852 |
| `punkduck_handbag01` | This handbag is created to be suitable for female characters. The size is big enough for a small laptop ... I used the denim jacket as a base for the clothes below the strap. So typically you have to change geometry a bit when you use other clothes. The bag itself is created with a rigid group based on a triangle one vertex near armpit and two near wasteline . For poses you also have to change geometry if the right arm will be near the body. In Blender best reduce the input of the glossy shader from white to grey also change buttons and buckles to a metal-like material. | punkduck | CC-BY 4.0 | http://www.makehumancommunity.org/node/959 |
| `toigo_male_blazer` | Cut from `toigo_male_suit_tie_and_jacket` by `split_parts.py`. This is a men's suit with a close to universal fit for most male humans. I have included bump and specular maps. Illustration models are also wearing Shoes Oxford male by Mindfront. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1265 |
| `toigo_female_blazer` | Cut from `toigo_female_suit` by `split_parts.py`. This is a suit for female humans of almost every body type. Diffuse bump and specular maps are included. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1324 |
| `toigo_male_jacket` | Cut from `toigo_male_suit_3` by `split_parts.py`. This is a men's suit with more details than my previous suits. It will fit male and mostly male humans but some adjustments may be needed for child senior and big and tall humans. I have included diffuse specular and normal maps and the .mhmat file should get them all imported into Blender where their properties can be adjusted according to preference and render engine. Illustration shows suit with subsurf of two and some slight adjustments were made to the shirt collar around the neck. Chance is also wearing my Men's Loafers http://www.makehumancommunity.org/clothes/mens_loafers.html . | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1733 |
| `toigo_female_jacket` | Cut from `toigo_female_suit_2` by `split_parts.py`. This is a suit for female humans. It will fit most ages and body types but adjustments will been needed for child senior and plus-size humans. This suit uses the same UV mapping as my Men's Suit 3 http://www.makehumancommunity.org/clothes/mens_suit_3.html . I have included diffuse specular and normal maps and the .mhmat file should get them all imported into Blender where their properties can be adjusted according to preference and render engine. Illustration shows suit with subsurf of two and some slight adjustments were made to the jacket around the crotch area. Nicole is also wearing my Ankle Boots http://www.makehumancommunity.org/clothes/ankle_boots.html . | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1739 |
| `toigo_tie` | Cut from `toigo_male_suit_tie_and_jacket` by `split_parts.py`. This is a men's suit with a close to universal fit for most male humans. I have included bump and specular maps. Illustration models are also wearing Shoes Oxford male by Mindfront. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1265 |
| `toigo_bow_tie` | Cut from `toigo_suit_with_jacket_and_bowtie` by `split_parts.py`. This is a suit with a jacket and bowtie. Bump and spec maps are included. Three alternate colors are available in Materials. Illustration models are also wearing Shoes Oxford Male by Mindfront. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1317 |
| `toigo_bodice-style_top` | From shirts01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1667 |
| `toigo_fisherman_sweater` | From shirts01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1187 |
| `toigo_turtleneck_halter_top` | Texture dropped. From shirts01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1642 |
| `elvs_male_boho_top1` | Texture dropped. From shirts02. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1808 |
| `mindfront_lusekofta` | Texture dropped. From shirts02. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/1527 |
| `punkduck_off-shoulder_long-sleeve_top` | From shirts02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/791 |
| `elvs_male_tankshirt1` | From shirts03. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1804 |
| `elvs_ruffle_sleeve_peasant_blouse_1` | Texture dropped. From shirts03. | Elvaerwyn | CC-by | http://www.makehumancommunity.org/node/1256 |
| `mindfront_tank_top_01` | From shirts03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/341 |
| `punkduck_retro_top` | From shirts03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/781 |
| `punkduck_sleeveless_crop_top` | From shirts03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/925 |
| `punkduck_spaghetti_strap_tank_top` | From shirts03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/459 |
| `punkduck_tube_top` | From shirts03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/420 |
| `toigo_harem_pants` | Texture dropped. From pants01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1728 |
| `elvs_gored_elephant_pants` | Texture dropped. From pants02. | Elvaerwyn | CC-BY | http://www.makehumancommunity.org/node/2577 |
| `elvs_jeans_bootcut` | From pants02. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1798 |
| `elvs_jeans_straight_leg` | From pants02. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1802 |
| `mindfront_female_trousers_1` | From pants02. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/790 |
| `mindfront_male_trousers_1` | From pants02. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/746 |
| `mindfront_male_trousers_2` | From pants02. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/1497 |
| `punkduck_female_tight_jeans` | From pants02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/391 |
| `punkduck_male_classic_jeans` | From pants02. | punkduck | CC-BY 4.0 | http://www.makehumancommunity.org/node/1655 |
| `elvs_male_swim_shorts1` | Texture dropped. From pants03. | Elvaerwyn | CC-by | http://www.makehumancommunity.org/node/1321 |
| `elvs_male_trouser_short_1` | From pants03. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1801 |
| `elvs_male_trouser_short_2` | From pants03. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1806 |
| `elvs_retro_girly_shorts1` | Texture dropped. From pants03. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1693 |
| `mindfront_male_swimming_trunks_01` | From pants03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/329 |
| `mindfront_male_swimming_trunks_02` | Texture dropped. From pants03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/340 |
| `mindfront_male_swimming_trunks_03` | From pants03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/851 |
| `punkduck_female_short_jeans` | From pants03. | punkduck | CC-BY 4.0 | http://www.makehumancommunity.org/node/392 |
| `toigo_long_full_skirt` | Texture dropped. From skirts01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1727 |
| `toigo_tiered_skirt` | Texture dropped. From skirts01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1641 |
| `elvs_asymmetrical_skirt` | From skirts02. | Elvaerwyn | CC-by | http://www.makehumancommunity.org/node/1252 |
| `elvs_pencil_skirt` | From skirts02. | Elvaerwyn | CC-BY | http://www.makehumancommunity.org/node/2581 |
| `elvs_pleated_plaid_mini_skirt` | Texture dropped. From skirts02. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1925 |
| `punkduck_black_mini_skirt` | From skirts02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/421 |
| `punkduck_jeans_skirt` | From skirts02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/445 |
| `punkduck_retro_polka_dot_skirt` | Texture dropped. From skirts02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/780 |
| `punkduck_skirt_native_american_fashion` | Texture dropped. From skirts02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/923 |
| `aethelraed_flapper_dress` | Texture dropped. From dress01. | Aethelraed_Unraed | CC0 | http://www.makehumancommunity.org/node/581 |
| `mindfront_kimono` | Texture dropped. From dress01. | Mindfront | CC0 | http://www.makehumancommunity.org/node/3171 |
| `toigo_camisole_dress_with_full_skirt` | Texture dropped. From dress01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1730 |
| `toigo_dress_with_tiered_skirt` | Texture dropped. From dress01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1640 |
| `toigo_halter_dress_midi` | Texture dropped. From dress01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1854 |
| `toigo_keyhole_neck_dress` | Texture dropped. From dress01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1613 |
| `mindfront_ballet_dress_the_swan` | From dress03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/565 |
| `mindfront_f_dress_01` | From dress03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/343 |
| `mindfront_f_dress_02` | From dress03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/346 |
| `mindfront_f_dress_07` | Texture dropped. From dress03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/1277 |
| `mindfront_f_dress_09` | From dress03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/1424 |
| `mindfront_f_dress_11` | Texture dropped. From dress03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/1703 |
| `punkduck_black_cocktail_dress` | From dress03. | punkduck | CC-BY 3.0 | http://www.makehumancommunity.org/node/379 |
| `punkduck_evening_gown` | From dress03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/806 |
| `punkduck_medieval_dress` | Texture dropped. From dress03. | punkduck | CC BY 4.0 | http://www.makehumancommunity.org/node/1379 |
| `punkduck_middle_length_qipao` | Texture dropped. From dress03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/857 |
| `punkduck_tube_dress` | From dress03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/411 |
| `punkduck_winter_coat` | From dress03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/443 |
| `culturalibre_hero_boots_2` | From shoes01. | culturalibre | CC-0 | http://www.makehumancommunity.org/node/2132 |
| `culturalibre_hero_boots_3` | From shoes01. | culturalibre | CC-0 | http://www.makehumancommunity.org/node/2138 |
| `culturalibre_heroine_boots_1` | From shoes01. | culturalibre | CC-0 | http://www.makehumancommunity.org/node/2155 |
| `toigo_ballet_flats` | From shoes01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1734 |
| `toigo_mj_cloth_shoes` | From shoes01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1700 |
| `culturalibre_sneakers` | Texture dropped. From shoes02. | culturalibre | CC-BY | http://www.makehumancommunity.org/node/2555 |
| `elvs_flatshoe_plain1` | Texture dropped. From shoes02. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1713 |
| `elvs_male_flip_flop_sandals1` | Texture dropped. From shoes02. | Elvaerwyn | CC-by | http://www.makehumancommunity.org/node/1453 |
| `punkduck_comfortable_sneakers` | From shoes02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/438 |
| `punkduck_cycling_shoes` | Texture dropped. From shoes02. | punkduck | CC  BY 3.0 | http://www.makehumancommunity.org/node/669 |
| `punkduck_tennis_shoes` | Texture dropped. From shoes02. | punkduck | CC  BY 3.0 | http://www.makehumancommunity.org/node/748 |
| `mindfront_shoes_biker_boots_female` | From shoes03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/623 |
| `mindfront_shoes_biker_boots_male` | From shoes03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/624 |
| `punkduck_female_half-boots` | From shoes03. | punkduck | CC BY 4.0 | http://www.makehumancommunity.org/node/958 |
| `punkduck_female_knee_boots` | From shoes03. | punkduck | CC BY 4.0 | http://www.makehumancommunity.org/node/817 |
| `punkduck_riding_boots` | From shoes03. | punkduck | CC BY 4.0 | http://www.makehumancommunity.org/node/1566 |
| `punkduck_winter_boots` | From shoes03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/444 |
| `culturalibre_hero_suit_1` | Texture dropped. From suits02. | culturalibre | CC-0 | http://www.makehumancommunity.org/node/2061 |
| `elvs_emt_uniform_jacket_female` | Texture dropped. From suits03. | Elvaerwyn | CC BY 4.0 | http://www.makehumancommunity.org/node/1960 |
| `elvs_emt_uniform_jacket_male` | Texture dropped. From suits03. | Elvaerwyn | CC BY 4.0 | http://www.makehumancommunity.org/node/1953 |
| `elvs_emt_uniform_pants_female` | From suits03. | Elvaerwyn | CC BY 4.0 | http://www.makehumancommunity.org/node/1959 |
| `elvs_emt_uniform_pants_male` | From suits03. | Elvaerwyn | CC BY 4.0 | http://www.makehumancommunity.org/node/1954 |
| `elvs_halter_style_pantsuit1` | From suits03. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1924 |
| `elvs_male_coveralls_1` | Texture dropped. From suits03. | Elvaerwyn | CC-BY | http://www.makehumancommunity.org/node/2698 |
| `punkduck_tennis_dress` | Texture dropped. From suits03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/747 |
| `aethelraed_unraed_cloche_hat` | Texture dropped. From hats01. | Aethelraed_Unraed | CC0 | http://www.makehumancommunity.org/node/582 |
| `toigo_maga_hat` | Texture dropped. From hats01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/652 |
| `culturalibre_motorcycle_helmet` | Texture dropped. From hats02. | culturalibre | creative commons zero | http://www.makehumancommunity.org/node/2025 |
| `culturalibre_cl_bowler_hat` | From hats03. | culturalibre | CC-BY | http://www.makehumancommunity.org/node/3089 |
| `culturalibre_cl_don_quixote_hat` | From hats03. | culturalibre | CC-BY | http://www.makehumancommunity.org/node/3037 |
| `elvs_charity_veil1` | From hats03. | Elvaerwyn | CC-BY | http://www.makehumancommunity.org/node/2610 |
| `elvs_male_flat_cap1` | From hats03. | Elvaerwyn | CC BY 4.0 | http://www.makehumancommunity.org/node/1814 |
| `elvs_santa_hat` | Texture dropped. From hats03. | Elvaerwyn | CC-by | http://www.makehumancommunity.org/node/1273 |
| `elvs_slouchy_beanie1` | From hats03. | Elvaerwyn | CC-BY | http://www.makehumancommunity.org/node/2088 |
| `elvs_tophat1` | From hats03. | Elvaerwyn | CC-by | http://www.makehumancommunity.org/node/1360 |
| `elvs_unisex_chef_hat_1` | From hats03. | Elvaerwyn | CC-BY | http://www.makehumancommunity.org/node/2967 |
| `mindfront_fishing_hat_01` | From hats03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/337 |
| `mindfront_sherpa_hat` | Texture dropped. From hats03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/3172 |
| `punkduck_sun_visor_sports_visor` | Texture dropped. From hats03. | punkduck | CC  BY 3.0 | http://www.makehumancommunity.org/node/694 |
| `punkduck_swim_cap` | Texture dropped. From hats03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/663 |
| `punkduck_bicycle_helmet_time_trial_aero_helmet` | Texture dropped. From hats04. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/670 |
| `punkduck_riding_helmet` | From hats04. | punkduck | CC BY 4.0 | http://www.makehumancommunity.org/node/1567 |
| `spamrakuen_sagerfrogs_glasses_01` | Texture dropped. From glasses01. | spamrakuen | CC0 | http://www.makehumancommunity.org/node/3331 |
| `toigo_round_glasses_leopard` | Texture dropped. From glasses01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1070 |
| `elvs_covid_goggles1` | Texture dropped. From glasses02. | Elvaerwyn | CC-BY | http://www.makehumancommunity.org/node/2533 |
| `punkduck_goggles` | Texture dropped. From glasses02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/664 |
| `punkduck_sport-sunglasses` | Texture dropped. From glasses02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/695 |
| `toigo_gloves_long` | From gloves01. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1850 |
| `culturalibre_hero-heroine_hood_1` | Texture dropped. From masks01. | culturalibre | CC-0 | http://www.makehumancommunity.org/node/2100 |
| `joepal_medical_mouth_protection` | From masks01. | Joel Palmius | CC0 | http://www.makehumancommunity.org/node/2369 |
| `culturalibre_bandana_mask` | Texture dropped. From masks02. | culturalibre | CC-BY | http://www.makehumancommunity.org/node/2483 |
| `culturalibre_suitcase` | From equipment03. | culturalibre | CC-BY | http://www.makehumancommunity.org/node/2550 |
| `elvs_sling_purse1` | From equipment03. | Elvaerwyn | CC_by | http://www.makehumancommunity.org/node/1459 |
| `mindfront_tactical_vest_female` | Texture dropped. From equipment03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/847 |
| `mindfront_tactical_vest_male` | Texture dropped. From equipment03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/848 |
| `punkduck_shopping_bag01` | Texture dropped. From equipment03. | punkduck | CC BY 4.0 | http://www.makehumancommunity.org/node/967 |
| `punkduck_wireless_headset` | Texture dropped. From equipment03. | punkduck | CC BY 4.0 | http://www.makehumancommunity.org/node/1428 |
| `mindfront_bikini_01` | From underwear02. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/336 |
| `punkduck_sport_bra` | Texture dropped. From underwear02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/1225 |
| `punkduck_sport_briefs` | Texture dropped. From underwear02. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/749 |
| `joepal_plain_bra` | From underwear03. | Joel Palmius | CC0 | http://www.makehumancommunity.org/node/3384 |
| `mindfront_f_one-piece_swimsuit_01` | From underwear03. | Mindfront | CC BY 4.0 | http://www.makehumancommunity.org/node/331 |
| `punkduck_halterneck_romper` | From underwear03. | punkduck | CC BY 3.0 | http://www.makehumancommunity.org/node/803 |
| `joepal_crude_high_socks` | From underwear04. | Joel Palmius | CC0 | http://www.makehumancommunity.org/node/25 |
| `toigo_leg_warmer_socks` | From underwear04. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1092 |
| `fedora01` | From makehuman_system_assets. | makehuman_system | CC0 | http://www.makehumancommunity.org |
| `toigo_male_blazer_double` | Cut from `toigo_male_double-breasted_suit` by `split_parts.py`. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1740 |
| `toigo_female_blazer_double` | Cut from `toigo_female_double-breasted_suit` by `split_parts.py`. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1742 |
| `toigo_dinner_jacket` | Cut from `toigo_suit_with_dinner_jacket` by `split_parts.py`. | MargaretToigo | CC0 | http://www.makehumancommunity.org/node/1746 |
