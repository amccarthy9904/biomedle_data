#!/usr/bin/env python3
"""Regenerate Biomedle country data and map images straight from Earth Engine.

Two steps, run separately:

  generate  Earth Engine only. For each target country, renders the ecoregion map as a
            transparent WebP and computes the biome shares and area. Writes everything to a local
            folder (default regen_out/) and never touches AWS.

  upload    Reads that folder and writes images to s3://biomedle-images/<key>.webp. Prints
            what it would do unless you pass --confirm. Will not replace an existing image
            unless you also pass --overwrite. The biome shares reach the game through
            export-json (countryData.json), not through AWS.

Keys are the front end's country keys (biomedle/src/game/countries.js), so the game finds
what we write. By default the targets are the countries not in answerPool.js.

Examples
  .venv/bin/python regen_countries.py generate --project my-ee-project
  .venv/bin/python regen_countries.py generate --project my-ee-project --only "russia,canada"
  .venv/bin/python regen_countries.py upload --profile biomedle-rw            # dry run
  .venv/bin/python regen_countries.py upload --profile biomedle-rw --confirm  # real
"""

import argparse
import difflib
import json
import math
import os
import re
import sys
import time
import unicodedata
from urllib.parse import quote
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FRONTEND_GAME = HERE.parent / 'biomedle' / 'src' / 'game'
DEFAULT_OUT = HERE / 'regen_out'

S3_BUCKET = 'biomedle-images'
CF_DISTRIBUTION = 'E2VB70ZKVNR9QS'   # d1ff8d0pbal9ws.cloudfront.net serves S3_BUCKET to the game
IMAGE_CACHE_CONTROL = 'public, max-age=86400'
DEFAULT_JSON_DEST = HERE.parent / 'biomedle' / 'src' / 'game' / 'countryData.json'
AWS_REGION = 'us-west-2'

IMAGE_WEBP_QUALITY = 85     # lossy; lossless came out bigger than the JPEG (it keeps the JPEG noise)
IMAGE_LONG_SIDE = 2048      # existing images are ~1800-2200 px wide
STATS_TARGET_PIXELS = 4e6   # reduceRegion scale is picked so a country is ~this many pixels
MAX_PARTS_PER_POLYGON_STATS = 1000   # antimeridian countries with more polygons use the 3832 mask
PARTS_PER_BATCH = 8        # polygons per request in the per-polygon stats
THUMB_CRS = {'antarctica': 'EPSG:3031'}   # map projection overrides (default for antimeridian: EPSG:3832)
SPARSE_BBOX_RATIO = 50     # bounding box > this x country area: per-polygon stats (scattered islands)
MIN_COVERAGE = 0.80         # warn if ecoregion polygons cover less of the country than this

# Front-end key -> FAO GAUL 2015 ADM0_NAME(s). Several names are merged into one country.
# Keys not listed here are matched against GAUL by name (case and accents ignored).
# generate reports anything it cannot resolve, with suggestions, so fix this table then.
GAUL_ALIASES = {
    'bolivia, plurinational state of': ['Bolivia'],
    'congo, democratic republic of the': ['Democratic Republic of the Congo'],
    'cabo verde': ['Cape Verde'],
    'czechia': ['Czech Republic'],
    'micronesia, federated states of': ['Micronesia (Federated States of)'],
    'united kingdom of great britain and northern ireland': ['U.K. of Great Britain and Northern Ireland'],
    'iran, islamic republic of': ['Iran  (Islamic Republic of)', 'Iran (Islamic Republic of)'],
    "korea, democratic people's republic of": ["Dem People's Rep of Korea"],
    'korea, republic of': ['Republic of Korea'],
    'saint martin, (french part)': ['Saint Martin'],
    'north macedonia': ['The former Yugoslav Republic of Macedonia'],
    'macao': ['Macau', 'Macao'],
    'saint pierre and miquelon': ['Saint Pierre et Miquelon', 'Saint Pierre and Miquelon'],
    'pitcairn': ['Pitcairn Island', 'Pitcairn'],
    'palestine, state of': ['West Bank', 'Gaza Strip'],
    'russia': ['Russian Federation'],
    'saint helena, ascension and tristan da cunha': ['Saint Helena'],
    'svalbard and jan mayen': ['Svalbard and Jan Mayen Islands', 'Svalbard and Jan Mayen'],
    'sint maarten, (dutch part)': ['Sint Maarten'],
    'eswatini': ['Swaziland'],
    'french southern territories': ['French Southern and Antarctic Territories', 'French Southern Territories'],
    'türkiye': ['Turkey'],
    'taiwan, province of china': ['Taiwan'],
    'tanzania, united republic of': ['United Republic of Tanzania'],
    'united states minor outlying islands': [
        'Wake Island', 'Jarvis Island', 'Johnston Atoll', 'Midway Islands', 'Howland Island',
        'Baker Island', 'Palmyra Atoll', 'Kingman Reef', 'Navassa Island'],
    'venezuela, bolivarian republic of': ['Venezuela'],
    'virgin islands, british': ['British Virgin Islands'],
    'virgin islands, u.s.': ['United States Virgin Islands'],
    'bonaire, sint eustatius and saba': ['Bonaire, Sint Eustatius and Saba', 'Netherlands Antilles'],
}

# Published land areas in km2, used with --borders lsib: LSIB misses or misdraws many small islands here.
# World Bank, Land area (AG.LND.TOTL.K2), 2024 values, read 2027-01-01. CC BY 4.0, source data from FAO.
PUBLISHED_LAND_KM2 = {
    'kiribati': 811, 'maldives': 298, 'marshall islands': 181, 'mauritius': 2000, 'palau': 460,
    'micronesia, federated states of': 701, 'seychelles': 457, 'tonga': 720, 'tuvalu': 26,
}

# Front-end key -> USDOS LSIB 2017 COUNTRY_NA(s), used by --borders lsib (US public domain).
# The disputed areas LSIB lists on their own are in no country here. Kosovo is its own country
# in the game (2027-01-01) and is not in GAUL, so it needs --borders lsib.
LSIB_NAMES = {
    'afghanistan': ['Afghanistan'],
    'albania': ['Albania'],
    'algeria': ['Algeria'],
    'andorra': ['Andorra'],
    'angola': ['Angola'],
    'antigua and barbuda': ['Antigua & Barbuda'],
    'argentina': ['Argentina'],
    'armenia': ['Armenia'],
    'australia': ['Australia'],
    'austria': ['Austria'],
    'azerbaijan': ['Azerbaijan'],
    'bahamas': ['Bahamas, The'],
    'bahrain': ['Bahrain'],
    'bangladesh': ['Bangladesh'],
    'barbados': ['Barbados'],
    'belarus': ['Belarus'],
    'belgium': ['Belgium'],
    'belize': ['Belize'],
    'benin': ['Benin'],
    'bhutan': ['Bhutan'],
    'bolivia, plurinational state of': ['Bolivia'],
    'bosnia and herzegovina': ['Bosnia & Herzegovina'],
    'botswana': ['Botswana'],
    'brazil': ['Brazil'],
    'brunei darussalam': ['Brunei'],
    'bulgaria': ['Bulgaria'],
    'burkina faso': ['Burkina Faso'],
    'burundi': ['Burundi'],
    'cabo verde': ['Cabo Verde'],
    'cambodia': ['Cambodia'],
    'cameroon': ['Cameroon'],
    'canada': ['Canada'],
    'central african republic': ['Central African Rep'],
    'chad': ['Chad'],
    'chile': ['Chile'],
    'china': ['China'],
    'colombia': ['Colombia'],
    'comoros': ['Comoros'],
    'congo': ['Congo, Rep of the'],
    'congo, democratic republic of the': ['Congo, Dem Rep of the'],
    'costa rica': ['Costa Rica'],
    'croatia': ['Croatia'],
    'cuba': ['Cuba'],
    'cyprus': ['Cyprus'],
    'czechia': ['Czechia'],
    "côte d'ivoire": ["Cote d'Ivoire"],
    'denmark': ['Denmark'],
    'djibouti': ['Djibouti'],
    'dominica': ['Dominica'],
    'dominican republic': ['Dominican Republic'],
    'ecuador': ['Ecuador'],
    'egypt': ['Egypt'],
    'el salvador': ['El Salvador'],
    'equatorial guinea': ['Equatorial Guinea'],
    'eritrea': ['Eritrea'],
    'estonia': ['Estonia'],
    'eswatini': ['Swaziland'],
    'ethiopia': ['Ethiopia'],
    'fiji': ['Fiji'],
    'finland': ['Finland'],
    'france': ['France'],
    'gabon': ['Gabon'],
    'gambia': ['Gambia, The'],
    'georgia': ['Georgia'],
    'germany': ['Germany'],
    'ghana': ['Ghana'],
    'greece': ['Greece'],
    'grenada': ['Grenada'],
    'guatemala': ['Guatemala'],
    'guinea': ['Guinea'],
    'guinea-bissau': ['Guinea-Bissau'],
    'guyana': ['Guyana'],
    'haiti': ['Haiti'],
    'holy see': ['Vatican City'],
    'honduras': ['Honduras'],
    'hungary': ['Hungary'],
    'iceland': ['Iceland'],
    'india': ['India'],
    'indonesia': ['Indonesia'],
    'iran, islamic republic of': ['Iran'],
    'iraq': ['Iraq'],
    'ireland': ['Ireland'],
    'israel': ['Israel'],
    'italy': ['Italy'],
    'jamaica': ['Jamaica'],
    'japan': ['Japan'],
    'jordan': ['Jordan'],
    'kazakhstan': ['Kazakhstan'],
    'kenya': ['Kenya'],
    'kiribati': ['Kiribati'],
    "korea, democratic people's republic of": ['Korea, North'],
    'korea, republic of': ['Korea, South'],
    'kosovo': ['Kosovo'],
    'kuwait': ['Kuwait'],
    'kyrgyzstan': ['Kyrgyzstan'],
    "lao people's democratic republic": ['Laos'],
    'latvia': ['Latvia'],
    'lebanon': ['Lebanon'],
    'lesotho': ['Lesotho'],
    'liberia': ['Liberia'],
    'libya': ['Libya'],
    'liechtenstein': ['Liechtenstein'],
    'lithuania': ['Lithuania'],
    'luxembourg': ['Luxembourg'],
    'madagascar': ['Madagascar'],
    'malawi': ['Malawi'],
    'malaysia': ['Malaysia'],
    'maldives': ['Maldives'],
    'mali': ['Mali'],
    'malta': ['Malta'],
    'marshall islands': ['Marshall Is'],
    'mauritania': ['Mauritania'],
    'mauritius': ['Mauritius'],
    'mexico': ['Mexico'],
    'micronesia, federated states of': ['Micronesia, Fed States of'],
    'moldova, republic of': ['Moldova'],
    'monaco': ['Monaco'],
    'mongolia': ['Mongolia'],
    'montenegro': ['Montenegro'],
    'morocco': ['Morocco'],
    'mozambique': ['Mozambique'],
    'myanmar': ['Burma'],
    'namibia': ['Namibia'],
    'nauru': ['Nauru'],
    'nepal': ['Nepal'],
    'netherlands': ['Netherlands'],
    'new zealand': ['New Zealand'],
    'nicaragua': ['Nicaragua'],
    'niger': ['Niger'],
    'nigeria': ['Nigeria'],
    'north macedonia': ['Macedonia'],
    'norway': ['Norway'],
    'oman': ['Oman'],
    'pakistan': ['Pakistan'],
    'palau': ['Palau'],
    'palestine, state of': ['West Bank (disp)', 'Gaza Strip (disp)'],
    'panama': ['Panama'],
    'papua new guinea': ['Papua New Guinea'],
    'paraguay': ['Paraguay'],
    'peru': ['Peru'],
    'philippines': ['Philippines'],
    'poland': ['Poland'],
    'portugal': ['Portugal', 'Portugal [Azores]', 'Portugal [Madeira Is]'],
    'qatar': ['Qatar'],
    'romania': ['Romania'],
    'russia': ['Russia'],
    'rwanda': ['Rwanda'],
    'saint kitts and nevis': ['St Kitts & Nevis'],
    'saint lucia': ['St Lucia'],
    'saint vincent and the grenadines': ['St Vincent & the Grenadines'],
    'samoa': ['Samoa'],
    'san marino': ['San Marino'],
    'sao tome and principe': ['Sao Tome & Principe'],
    'saudi arabia': ['Saudi Arabia'],
    'senegal': ['Senegal'],
    'serbia': ['Serbia'],
    'seychelles': ['Seychelles'],
    'sierra leone': ['Sierra Leone'],
    'singapore': ['Singapore'],
    'slovakia': ['Slovakia'],
    'slovenia': ['Slovenia'],
    'solomon islands': ['Solomon Is'],
    'somalia': ['Somalia'],
    'south africa': ['South Africa'],
    'south sudan': ['South Sudan'],
    'spain': ['Spain', 'Spain [Canary Is]', 'Spain [Plazas de Soberania]'],
    'sri lanka': ['Sri Lanka'],
    'sudan': ['Sudan'],
    'suriname': ['Suriname'],
    'sweden': ['Sweden'],
    'switzerland': ['Switzerland'],
    'syrian arab republic': ['Syria'],
    'taiwan, province of china': ['Taiwan'],
    'tajikistan': ['Tajikistan'],
    'tanzania, united republic of': ['Tanzania'],
    'thailand': ['Thailand'],
    'timor-leste': ['Timor-Leste'],
    'togo': ['Togo'],
    'tonga': ['Tonga'],
    'trinidad and tobago': ['Trinidad & Tobago'],
    'tunisia': ['Tunisia'],
    'turkmenistan': ['Turkmenistan'],
    'tuvalu': ['Tuvalu'],
    'türkiye': ['Turkey'],
    'uganda': ['Uganda'],
    'ukraine': ['Ukraine'],
    'united arab emirates': ['United Arab Emirates'],
    'united kingdom of great britain and northern ireland': ['United Kingdom'],
    'united states of america': ['United States'],
    'uruguay': ['Uruguay'],
    'uzbekistan': ['Uzbekistan'],
    'vanuatu': ['Vanuatu'],
    'venezuela, bolivarian republic of': ['Venezuela'],
    'viet nam': ['Vietnam'],
    'yemen': ['Yemen'],
    'zambia': ['Zambia'],
    'zimbabwe': ['Zimbabwe'],
}

# Countries no RESOLVE ecoregion polygon touches (small islands outside its coastline).
# Each is painted entirely as the nearest ecoregion (RESOLVE ECO_ID), checked by hand on 2026-12-28.
# Kept explicit rather than automatic, so a far-away polygon is never picked silently.
FALLBACK_ECO = {
    'nauru': 621,     # Eastern Micronesia tropical moist forests, 594 km away
    'tokelau': 634,   # Western Polynesian tropical moist forests, 178 km away
}
# Paint the whole country in its top biome's colour (shares still come from the ecoregions).
# Kiribati: atolls over ~4000 km, 17% ecoregion coverage, so the normal map is almost all black.
FILL_TOP_BIOME = {'kiribati', 'french polynesia'}   # french polynesia: 100% one biome, 70% coverage
# Scattered islands that are specks on the map (under 2% of the image coloured on 2026-12-28):
# every island gets a halo this many output pixels wide in its own biome's colour (the most common
# biome inside it; the country's top biome if it has none), and the country's pixels with no
# ecoregion are painted in the top biome instead of black.
ISLAND_HALO_PX = 12
ISLAND_HALO = {
    'kiribati', 'french polynesia', 'maldives', 'united states minor outlying islands',
    'marshall islands', 'tuvalu', 'cook islands', 'micronesia, federated states of',
    'saint helena, ascension and tristan da cunha', 'seychelles', 'pitcairn',
    'british indian ocean territory', 'tokelau', 'palau', 'bonaire, sint eustatius and saba',
    'mauritius', 'wallis and futuna', 'american samoa', 'tonga', 'french southern territories',
    'south georgia and the south sandwich islands', 'northern mariana islands',
    'cocos (keeling) islands',
}
# RESOLVE paints most of these islands as mangrove, but satellite land cover (ESA WorldCover 2021)
# finds almost none (checked 2026-12-29: St Kitts and Nevis 71% vs ~0%, St Vincent 33% vs ~0%).
# Every pixel of the named biome takes the nearest other biome, in both the shares and the map.
REPLACE_WITH_NEAREST = {
    'saint kitts and nevis': 'Mangroves',
    'saint vincent and the grenadines': 'Mangroves',
    'bahamas': 'Mangroves',
    'grenada': 'Mangroves',   # Carriacou, with LSIB borders: 14.5 km2, WorldCover 0.12 (checked 2027-01-01)
}
NEAREST_SEARCH_M = 50_000
# ...except where satellite land cover (ESA WorldCover v200, 2021, 10 m) shows these classes there:
# those pixels keep the named biome. Bahamas: RESOLVE 47% mangrove, WorldCover ~9% mangrove (class 95).
KEEP_WHERE_WORLDCOVER = {
    'bahamas': [95],
}
# The whole country is set to one biome, in the shares and the map (gaps included).
# Barbados: RESOLVE says 100% "Caribbean shrublands" (desert), but rain is 1,140-2,160 mm a year
# (FAO), rain/evaporation 0.98 (TerraClimate) and the island was once forested (checked 2026-12-29).
WHOLE_COUNTRY_BIOME = {
    'barbados': 'Tropical & Subtropical Dry Broadleaf Forests',
}
# Map frame (west, south, east, north) with --borders lsib, where far islands or stray points of no size would shrink
# the country on its own map (checked 2027-01-01). Only the picture: area and shares still count everything.
MAP_FRAME = {
    'portugal': (-9.52, 36.94, -6.17, 42.17),                      # not the Azores and Madeira
    'australia': (112.89, -43.68, 153.66, -10.04),                 # not Macquarie and Lord Howe islands
    'taiwan, province of china': (119.28, 21.88, 122.03, 25.32),   # not Kinmen, Matsu and Pratas
    'united kingdom of great britain and northern ireland': (-8.66, 49.84, 1.79, 60.88),   # not Rockall
    'georgia': (39.99, 41.03, 46.76, 43.61), 'kyrgyzstan': (69.23, 39.16, 80.25, 43.29),   # stray points
    'azerbaijan': (44.74, 38.37, 50.64, 41.93), 'tajikistan': (67.32, 36.65, 75.17, 41.06),
}
# Countries painted in the top biome where no ecoregion covers them, without a halo.
FILL_GAPS = {'macao'}
# Small countries whose GAUL outline is coarse (14-340 vertices): use the detailed USDOS LSIB 2017
# boundary instead (61-3670 vertices). Checked 2026-12-28 against GAUL for every country under
# 1000 km2; for the island countries GAUL is the more detailed one, so they stay on GAUL.
# Monaco 8.4 -> 2.1 km2, Macao 16.9 -> 27.8, Singapore 597 -> 689, Bahrain 675 -> 780.
LSIB_DETAIL = {
    'holy see': ['Vatican City'], 'gibraltar': ['Gibraltar (UK)'], 'monaco': ['Monaco'],
    'macao': ['Macau (Ch)'], 'bouvet island': ['Bouvet Island (Nor)'], 'san marino': ['San Marino'],
    'bermuda': ['Bermuda (UK)'], 'liechtenstein': ['Liechtenstein'], 'andorra': ['Andorra'],
    'singapore': ['Singapore'], 'bahrain': ['Bahrain'],
}
# GAUL polygons that include a Caspian Sea sector: intersect with the USDOS LSIB land boundary
# (front-end key -> LSIB country_na). Azerbaijan 164,585 -> 85,441 km2, Kazakhstan 2,832,998 ->
# 2,711,666, Turkmenistan 554,569 -> 487,855, Iran 1,678,264 -> 1,621,174.
CLIP_TO_LSIB = {
    'azerbaijan': 'Azerbaijan',
    'kazakhstan': 'Kazakhstan',
    'turkmenistan': 'Turkmenistan',
    'iran, islamic republic of': 'Iran',
}

# Maps are coloured by biome with the front end's own palette (biomes.js), so the map and the
# biome list always match. Bump this when the rendering changes: generate redoes any country
# whose report entry has another value, so an interrupted run can resume without --force.
STYLE_VERSION = 'biome-colors-1'
NA_BIOME = 'N/A'      # RESOLVE's "Rock and Ice" (ECO_ID 0); its BIOME_NUM is 11, the same as Tundra
NA_CODE = 98          # our own biome code for it, so it is not counted as Tundra
DEFAULT_COLOR = '#9AA39C'


# ---------------------------------------------------------------- helpers

def norm(s):
    """Lowercase, strip accents and punctuation, collapse spaces."""
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    s = re.sub(r'[^a-z0-9]+', ' ', s.lower())
    return ' '.join(s.split())


def jpeg_on_black_to_webp(jpeg_bytes):
    """Earth Engine JPEG (country on black) -> transparent WebP bytes.

    Alpha ramps from 0 at max channel 12 to 1 at 48 (darkest biome colour #304A00 has max 74),
    and edge pixels are divided by alpha so they don't keep a dark fringe from the black.
    """
    import io
    import numpy as np
    from PIL import Image
    im = np.asarray(Image.open(io.BytesIO(jpeg_bytes)).convert('RGB')).astype(float)
    a = np.clip((im.max(axis=2) - 12) / 36, 0, 1)
    rgb = np.clip(im / np.maximum(a[..., None], 1e-3), 0, 255) * (a[..., None] > 0)
    buf = io.BytesIO()
    Image.fromarray(np.dstack([rgb, a * 255]).astype('uint8'), 'RGBA').save(
        buf, format='WEBP', quality=IMAGE_WEBP_QUALITY, method=6)
    return buf.getvalue()


def load_frontend_targets():
    countries_js = (FRONTEND_GAME / 'countries.js').read_text(encoding='utf-8')
    pool_js = (FRONTEND_GAME / 'answerPool.js').read_text(encoding='utf-8')
    keys = re.findall(r'"key":"((?:[^"\\]|\\.)*)"', countries_js)
    pool = set()
    for line in pool_js.splitlines():
        m = re.match(r"""^\s*(['"])(.*)\1\s*,?\s*$""", line)
        if m:
            pool.add(m.group(2).replace("\\'", "'"))
    if len(keys) < 190 or len(pool) < 100:
        sys.exit(f'Could not parse the front-end lists ({len(keys)} keys, {len(pool)} pool) in {FRONTEND_GAME}')
    return keys, pool


def load_biome_colors():
    """BIOME_COLORS from biomes.js: {biome name: '#RRGGBB'}."""
    js = (FRONTEND_GAME / 'biomes.js').read_text(encoding='utf-8')
    body = js[js.index('BIOME_COLORS'):].split('};', 1)[0]
    colors = {}
    for m in re.finditer(r"""^\s*(?:'([^']+)'|"([^"]+)"|([A-Za-z_$][\w$]*))\s*:\s*'(#[0-9A-Fa-f]{6})'""", body, re.M):
        colors[m.group(1) or m.group(2) or m.group(3)] = m.group(4)
    if len(colors) < 15 or NA_BIOME not in colors:
        sys.exit(f'Could not parse BIOME_COLORS in {FRONTEND_GAME / "biomes.js"} (got {len(colors)})')
    return colors


def write_atomic(path, data):
    tmp = path.with_name(path.name + '.tmp')
    if isinstance(data, (bytes, bytearray)):
        tmp.write_bytes(data)
    else:
        tmp.write_text(data, encoding='utf-8')
    os.replace(tmp, path)


def retry(fn, what, tries=3):
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as e:  # Earth Engine raises plain EEException for timeouts too
            if attempt == tries:
                raise
            print(f'    {what} failed ({e}); retry {attempt}/{tries - 1}')
            time.sleep(5 * attempt)


# ---------------------------------------------------------------- generate

def cmd_generate(args):
    import ee
    import requests

    out = Path(args.out)
    (out / 'images').mkdir(parents=True, exist_ok=True)
    (out / 'items').mkdir(parents=True, exist_ok=True)

    keys, pool = load_frontend_targets()
    if args.only:
        sep = ';' if ';' in args.only else ','   # ';' for keys with commas, e.g. 'iran, islamic republic of'
        targets = [k.strip() for k in args.only.split(sep) if k.strip()]
        unknown = [k for k in targets if k not in keys]
        if unknown:
            sys.exit(f'Not front-end keys: {unknown}')
    elif args.all:
        targets = list(keys)
    else:
        targets = [k for k in keys if k not in pool]
    print(f'{len(targets)} target countries')
    biome_colors = load_biome_colors()

    ee.Initialize(project=args.project)
    ee.data.setDeadline(300_000)

    gaul = ee.FeatureCollection('FAO/GAUL/2015/level0')
    eco = ee.FeatureCollection('RESOLVE/ECOREGIONS/2017')

    # GAUL names, cached
    gaul_cache = out / 'gaul_names.json'
    if gaul_cache.exists():
        gaul_names = json.loads(gaul_cache.read_text())
    else:
        print('Fetching GAUL country names...')
        gaul_names = sorted(set(gaul.aggregate_array('ADM0_NAME').getInfo()))
        write_atomic(gaul_cache, json.dumps(gaul_names, indent=1, ensure_ascii=False))
    by_norm = {}
    for n in gaul_names:
        by_norm.setdefault(norm(n), n)

    # Our biome code: BIOME_NUM, except Rock and Ice (ECO_ID 0) -> NA_CODE / 'N/A'
    is_na = lambda f: ee.Number(f.get('ECO_ID')).eq(0)
    eco = eco.map(lambda f: f.set({
        'BCODE': ee.Algorithms.If(is_na(f), NA_CODE, f.get('BIOME_NUM')),
        'BNAME': ee.Algorithms.If(is_na(f), NA_BIOME, f.get('BIOME_NAME')),
    }))

    # Biome code -> name, cached (v2: the old cache keyed by BIOME_NUM merged Rock and Ice into Tundra)
    biome_cache = out / 'biome_names_v2.json'
    if biome_cache.exists():
        biome_names = {int(k): v for k, v in json.loads(biome_cache.read_text()).items()}
    else:
        pairs = eco.distinct(['BCODE', 'BNAME']) \
            .reduceColumns(ee.Reducer.toList(2), ['BCODE', 'BNAME']).get('list').getInfo()
        biome_names = {int(round(n)): name for n, name in pairs}
        write_atomic(biome_cache, json.dumps(biome_names, indent=1))
    missing = sorted(set(biome_names.values()) - set(biome_colors))
    if missing:
        sys.exit(f'biomes.js has no colour for {missing}')

    # Ecoregion polygons painted with their biome's colour
    color_dict = ee.Dictionary(biome_colors)
    eco_rgb = eco.map(lambda f: f.set({'style': {
        'color': color_dict.get(f.get('BNAME'), DEFAULT_COLOR), 'width': 0}})).style(styleProperty='style')
    biome_img = eco.reduceToImage(['BCODE'], ee.Reducer.first()).unmask(0).rename('biome')

    report_path = out / 'report.json'
    report = json.loads(report_path.read_text()) if report_path.exists() else {}

    use_lsib = args.borders == 'lsib'
    lsib_all = ee.FeatureCollection('USDOS/LSIB/2017')
    if use_lsib:
        unmapped = [k for k in targets if k not in LSIB_NAMES]
        if unmapped:
            sys.exit(f'No LSIB name for {unmapped}')

    for i, key in enumerate(targets, 1):
        img_path = out / 'images' / f'{key}.webp'
        item_path = out / 'items' / f'{key}.json'
        prev = report.get(key, {})
        if not args.force and img_path.exists() and item_path.exists() \
                and prev.get('status') in ('ok', 'warn') and prev.get('style') == STYLE_VERSION:
            print(f'[{i}/{len(targets)}] {key}: already generated, skipping (--force to redo)')
            continue
        print(f'[{i}/{len(targets)}] {key}')
        entry = {'key': key, 'warnings': [], 'style': STYLE_VERSION}
        report[key] = entry
        try:
            # Resolve boundary names
            if use_lsib:
                names = LSIB_NAMES[key]
                entry['boundary'] = 'USDOS/LSIB/2017: ' + ', '.join(names)
            else:
                wanted = GAUL_ALIASES.get(key, [key])
                names = sorted({by_norm[norm(n)] for n in wanted if norm(n) in by_norm})
                entry['gaul_names'] = names
            if not names:
                entry['status'] = 'unresolved'
                entry['suggestions'] = difflib.get_close_matches(norm(key), list(by_norm), n=3, cutoff=0.5)
                entry['suggestions'] = [by_norm[s] for s in entry['suggestions']]
                print(f'    no GAUL match; suggestions: {entry["suggestions"]}')
                continue

            fc = lsib_all.filter(ee.Filter.inList('COUNTRY_NA', names)) if use_lsib \
                else gaul.filter(ee.Filter.inList('ADM0_NAME', names))
            geom = fc.geometry()   # union of every matching feature (the old script kept only one)
            if key in LSIB_DETAIL and not use_lsib:
                geom = ee.FeatureCollection('USDOS/LSIB/2017') \
                    .filter(ee.Filter.inList('COUNTRY_NA', LSIB_DETAIL[key])).geometry()
                fc = ee.FeatureCollection([ee.Feature(geom)])
                entry['boundary'] = 'USDOS/LSIB/2017: ' + ', '.join(LSIB_DETAIL[key])
            if key in CLIP_TO_LSIB and not use_lsib:
                # GAUL includes the country's Caspian Sea sector; keep only the land inside LSIB.
                lsib = ee.FeatureCollection('USDOS/LSIB_SIMPLE/2017') \
                    .filter(ee.Filter.eq('country_na', CLIP_TO_LSIB[key])).geometry()
                geom = geom.intersection(lsib, maxError=100)
                fc = ee.FeatureCollection([ee.Feature(geom)])
                entry['clipped_to_lsib'] = CLIP_TO_LSIB[key]

            info = retry(lambda: ee.Dictionary({
                'area': geom.area(maxError=10),
                'bounds': geom.bounds(maxError=1000).coordinates(),
                'features': fc.size(),
                'parts': geom.geometries().size(),
            }).getInfo(), 'area/bounds')
            area_m2 = info['area']
            ring = info['bounds'][0]
            lons = [p[0] for p in ring]
            lats = [p[1] for p in ring]
            crosses_180 = (max(lons) - min(lons)) > 180
            entry.update(area_km2=round(area_m2 / 1e6, 1), gaul_features=info['features'],
                         crosses_antimeridian=crosses_180)

            # Biome shares: pixel areas grouped by biome number (0 = no ecoregion polygon)
            scale = max(30.0, math.sqrt(area_m2 / STATS_TARGET_PIXELS))
            # Across 180 deg the EPSG:4326 bounds span the globe and reduceRegion never finishes
            # (Fiji hung >20 min); Pacific-centred Mercator keeps the region compact (~40 s).
            # Elsewhere, clipping to the full-resolution coastline is what is slow (Canada ran
            # >24 min); a rasterised country mask over the bounding box takes ~65 s.
            # Across 180 deg, clipping to the geometry in EPSG:3832 also hangs on many-island
            # countries (Kiribati >90 min). Few polygons: each one painted as its own mask over its
            # own 4326 bounds (no polygon crosses 180; Kiribati 1 s). Many polygons (USA 35k,
            # Russia 1.4k): the country mask over its 3832 bounds (USA 37 s, Russia 12 s).
            mask = ee.Image(0).byte().paint(fc, 1)
            c_biome, c_rgb = biome_img, eco_rgb
            if key in REPLACE_WITH_NEAREST:
                wrong = REPLACE_WITH_NEAREST[key]
                wrong_code = next(c for c, n in biome_names.items() if n == wrong)
                near = eco.filterBounds(geom)
                codes = [int(c) for c in near.aggregate_array('BCODE').distinct().sort().getInfo() if c != wrong_code]
                # One band per remaining biome: minus the distance to it, plus its code. The largest
                # first band wins, so each wrong pixel gets the code of the nearest biome.
                nearest = ee.ImageCollection([
                    near.filter(ee.Filter.eq('BCODE', c)).distance(NEAREST_SEARCH_M, 10).multiply(-1).rename('d')
                    .addBands(ee.Image(c).toInt().rename('code')) for c in codes]).qualityMosaic('d').select('code')
                replace = biome_img.eq(wrong_code)
                map_codes = codes
                if key in KEEP_WHERE_WORLDCOVER:
                    keep = KEEP_WHERE_WORLDCOVER[key]
                    wc = ee.ImageCollection('ESA/WorldCover/v200').first().select('Map')
                    replace = replace.And(wc.remap(keep, [1] * len(keep), 0).Not())
                    map_codes = sorted(codes + [wrong_code])
                    entry['kept_where_worldcover'] = keep
                c_biome = biome_img.where(replace, nearest).rename('biome')
                palette = [biome_colors.get(biome_names[c], DEFAULT_COLOR).lstrip('#') for c in map_codes]
                c_rgb = c_biome.remap(map_codes, list(range(len(map_codes)))) \
                    .visualize(min=0, max=max(len(map_codes) - 1, 1), palette=palette)
                entry['replaced_with_nearest'] = wrong
            if key in WHOLE_COUNTRY_BIOME:
                whole = WHOLE_COUNTRY_BIOME[key]
                whole_code = next(c for c, n in biome_names.items() if n == whole)
                c_biome = ee.Image(whole_code).toInt().rename('biome')
                c_rgb = ee.Image(0).visualize(palette=[biome_colors.get(whole, DEFAULT_COLOR).lstrip('#')])
                entry['whole_country_biome'] = whole
            grouped = ee.Reducer.sum().group(groupField=1, groupName='biome')
            base = ee.Image.pixelArea().addBands(c_biome)
            entry['parts'] = info['parts']
            # Scattered islands (French Polynesia timed out): the bounding box is mostly ocean,
            # all scanned at 30 m. Per-polygon stats there too.
            mid_lat = math.radians((min(lats) + max(lats)) / 2)
            bbox_m2 = (max(lons) - min(lons)) * 111e3 * max(math.cos(mid_lat), 0.05) * (max(lats) - min(lats)) * 111e3
            sparse = not crosses_180 and bbox_m2 > SPARSE_BBOX_RATIO * area_m2
            if sparse:
                # 1-degree grid cells that touch the country, each with the country mask. Cells do
                # not overlap, so nothing is counted twice; per-polygon hit "Too many concurrent
                # aggregations" on French Polynesia (3,452 polygons).
                entry['stats_method'] = 'grid'
                cells = [ee.Feature(ee.Geometry.Rectangle([x, y, x + 1, y + 1], None, False))
                         for x in range(math.floor(min(lons)), math.ceil(max(lons)))
                         for y in range(math.floor(min(lats)), math.ceil(max(lats)))]
                masked = base.updateMask(mask)
                def per_cell(f):
                    return f.set('groups', masked.reduceRegion(
                        reducer=grouped, geometry=f.geometry(), scale=scale,
                        maxPixels=1e12, tileScale=4).get('groups'))
                touched = ee.FeatureCollection(cells).filterBounds(geom)
                group_list = retry(lambda: touched.map(per_cell).aggregate_array('groups').flatten().getInfo(), 'biome shares')
            elif crosses_180 and info['parts'] <= MAX_PARTS_PER_POLYGON_STATS:
                entry['stats_method'] = 'per-polygon'
                def per_part(g):
                    f = ee.Feature(ee.Geometry(g))
                    m = ee.Image(0).byte().paint(ee.FeatureCollection([f]), 1)
                    return base.updateMask(m).reduceRegion(
                        reducer=grouped, geometry=f.geometry().bounds(maxError=1000), scale=scale,
                        maxPixels=1e12, tileScale=4).get('groups')
                # In batches: all 38 LSIB polygons of Kiribati at once hit "Too many concurrent aggregations"
                part_list, group_list = geom.geometries(), []
                for start in range(0, info['parts'], PARTS_PER_BATCH):
                    batch = part_list.slice(start, start + PARTS_PER_BATCH)
                    group_list += retry(lambda: batch.map(per_part).flatten().getInfo(), 'biome shares')
            else:
                if crosses_180:
                    entry['stats_method'] = 'mask-3832'
                    stats_region = geom.bounds(maxError=1000, proj=ee.Projection('EPSG:3832'))
                    stats_crs = {'crs': 'EPSG:3832'}
                else:
                    stats_region, stats_crs = geom.bounds(maxError=1000), {}
                stats = retry(lambda: base.updateMask(mask).reduceRegion(
                    reducer=grouped, geometry=stats_region, scale=scale, maxPixels=1e12, tileScale=4,
                    **stats_crs).getInfo(), 'biome shares')
                group_list = stats.get('groups', [])
            groups = {}
            for g in group_list:
                b = int(round(g['biome']))
                groups[b] = groups.get(b, 0) + g['sum']
            total = sum(groups.values())
            covered = total - groups.get(0, 0)
            entry['stats_scale_m'] = round(scale)
            entry['coverage'] = round(covered / total, 4) if total else 0
            fill_color = None   # set when the whole country is painted one fallback ecoregion
            if not covered:
                if key not in FALLBACK_ECO:
                    entry['status'] = 'no_biome_data'
                    print('    no ecoregion polygons inside this country; skipped')
                    continue
                eco_id = FALLBACK_ECO[key]
                feat = eco.filter(ee.Filter.eq('ECO_ID', eco_id)).first()
                fb = retry(lambda: ee.Dictionary({
                    'biome': feat.get('BNAME'), 'name': feat.get('ECO_NAME'),
                }).getInfo(), 'fallback ecoregion')
                fill_color = biome_colors.get(fb['biome'], DEFAULT_COLOR)
                eco_data = {fb['biome']: 1.0}
                entry['fallback_ecoregion'] = {'eco_id': eco_id, 'name': fb['name'], 'color': fill_color}
                entry['warnings'].append(f'no ecoregion polygon here: whole country set to the nearest one, {fb["name"]}')
            else:
                eco_data = {}
                for num, a in groups.items():
                    if num == 0:
                        continue
                    name = biome_names.get(num, 'N/A')
                    eco_data[name] = eco_data.get(name, 0) + a / covered
                eco_data = dict(sorted(eco_data.items(), key=lambda kv: -kv[1]))
            if key in FILL_TOP_BIOME and not fill_color:
                top_biome = next(iter(eco_data))
                fill_color = biome_colors.get(top_biome, DEFAULT_COLOR)
                entry['filled_with'] = {'biome': top_biome, 'color': fill_color}
                entry['warnings'].append(f'whole country painted {top_biome} (FILL_TOP_BIOME)')
            entry['biomes'] = {k: round(v, 4) for k, v in eco_data.items()}

            # Map image: styled ecoregions masked to the country, black outside, then made
            # transparent locally (jpeg_on_black_to_webp)
            thumb = {'dimensions': IMAGE_LONG_SIDE, 'format': 'jpg'}
            halo = ISLAND_HALO_PX if key in ISLAND_HALO else 0
            mid_cos = max(math.cos(mid_lat), 0.05)
            if crosses_180 or key in THUMB_CRS:
                # Plate carree would span the whole globe; use a Pacific-centred Mercator instead
                # (Antarctica: polar stereographic, Mercator cannot reach the pole). The region is a
                # plain rectangle in that projection: passing the geometry itself made the USA
                # request too long ("Description length exceeds maximum", 35k polygons).
                crs = THUMB_CRS.get(key, 'EPSG:3832')
                b = retry(lambda: geom.bounds(maxError=1000, proj=ee.Projection(crs)).coordinates().getInfo(), 'map bounds')[0]
                bx, by = [p[0] for p in b], [p[1] for p in b]
                px = max(max(bx) - min(bx), max(by) - min(by)) / IMAGE_LONG_SIDE   # map units per pixel
                halo_m = halo * px * (mid_cos if crs == 'EPSG:3832' else 1)        # Mercator m -> ground m
                pad = halo * px
                thumb.update(crs=crs, region=ee.Geometry.Rectangle(
                    [min(bx) - pad, min(by) - pad, max(bx) + pad, max(by) + pad], crs, False))
                entry['warnings'].append(f'rendered in {crs}, check the image')
            else:
                if use_lsib and key in MAP_FRAME:
                    w, s_, e_, n_ = MAP_FRAME[key]
                    lons, lats = [w, e_], [s_, n_]
                    entry['map_frame'] = MAP_FRAME[key]
                px = max(max(lons) - min(lons), max(lats) - min(lats)) / IMAGE_LONG_SIDE   # degrees per pixel
                halo_m = halo * px * 111e3 * mid_cos   # w pixels east-west (a little less north-south)
                pad = halo * px
                thumb.update(crs='EPSG:4326', region=ee.Geometry.Rectangle(
                    [min(lons) - pad, min(lats) - pad, max(lons) + pad, max(lats) + pad], None, False))
            src = fc.style(color=fill_color, fillColor=fill_color, width=0) if fill_color else c_rgb
            if key in ISLAND_HALO or key in FILL_GAPS:
                # Atolls are a pixel or two wide over thousands of km, and many have no ecoregion
                # polygon. Under layer: each island grown by `halo` map pixels (a ground buffer sized
                # from the map scale; a style() stroke drew tiny islands as thin crosses and spikes)
                # and filled with its own biome's colour. Over it: the ecoregion colours where there
                # are any (or the fill colour), so bigger islands keep their detail.
                top_color = fill_color or biome_colors.get(next(iter(eco_data)), DEFAULT_COLOR)
                parts = ee.FeatureCollection(geom.geometries().map(lambda g: ee.Feature(ee.Geometry(g))))
                if halo:
                    parts = parts.map(lambda f: f.buffer(halo_m, maxError=halo_m / 10))
                # Painted as a raster (style() left faint edge lines where grown islands overlap)
                if fill_color or len(eco_data) == 1:
                    under = ee.Image(0).visualize(palette=[top_color.lstrip('#')])
                else:
                    codes = sorted(biome_names)
                    palette = [biome_colors.get(biome_names[c], DEFAULT_COLOR).lstrip('#') for c in codes]
                    top_idx = palette.index(top_color.lstrip('#'))
                    code_idx = ee.Dictionary({str(c): i for i, c in enumerate(codes)})
                    # Each island's colour: its most common biome (sampled inside the grown shape)
                    parts = biome_img.updateMask(biome_img.neq(0)).reduceRegions(
                        collection=parts, reducer=ee.Reducer.mode(), scale=100, tileScale=4)
                    parts = parts.map(lambda f: f.set('ci', ee.Algorithms.If(
                        f.get('mode'), code_idx.get(ee.Number(f.get('mode')).int().format(), top_idx), top_idx)))
                    under = ee.Image(top_idx).byte().paint(parts, 'ci') \
                        .visualize(min=0, max=len(palette) - 1, palette=palette)
                    entry['halo_colours'] = 'per island'
                under = under.updateMask(ee.Image(0).byte().paint(parts, 1).Or(mask))
                src = under.blend(src.updateMask(mask))
                if halo:
                    mask = mask.max(ee.Image(0).byte().paint(parts, 1))
                    entry['halo_px'] = halo
                    entry['halo_m'] = round(halo_m)
                entry['gaps_filled_with'] = top_color
            # JPEG has no alpha, so Earth Engine drops the mask and shows the neighbours; blend
            # onto opaque black so everything outside the country really is black.
            black = ee.Image(0).visualize(palette=['000000'])
            url = retry(lambda: black.blend(src.updateMask(mask)).getThumbURL(thumb), 'thumbnail URL')
            resp = retry(lambda: requests.get(url, timeout=600), 'thumbnail download')
            if resp.status_code != 200 or not resp.content.startswith(b'\xff\xd8'):
                raise RuntimeError(f'thumbnail HTTP {resp.status_code}: {resp.text[:300]}')
            webp = jpeg_on_black_to_webp(resp.content)
            entry['image_bytes'] = len(webp)

            if entry['coverage'] < MIN_COVERAGE and not fill_color:
                entry['warnings'].append(f'ecoregions cover only {entry["coverage"]:.0%} of the country')

            if use_lsib and key in PUBLISHED_LAND_KM2:
                entry['measured_km2'], entry['area_km2'] = entry['area_km2'], PUBLISHED_LAND_KM2[key]
                entry['area_source'] = 'World Bank AG.LND.TOTL.K2'
                area_m2 = PUBLISHED_LAND_KM2[key] * 1e6
            item = {'country': key, 'eco_data': eco_data, 'total_area': area_m2}
            write_atomic(img_path, webp)
            write_atomic(item_path, json.dumps(item, indent=2, ensure_ascii=False))
            entry['status'] = 'warn' if entry['warnings'] else 'ok'
            top = ', '.join(f'{k} {v:.0%}' for k, v in list(eco_data.items())[:3])
            print(f'    {entry["area_km2"]:,.0f} km2, coverage {entry["coverage"]:.0%}, {top}')
            for w in entry['warnings']:
                print(f'    WARNING: {w}')
        except Exception as e:
            entry['status'] = 'error'
            entry['error'] = str(e)[:500]
            print(f'    ERROR: {e}')
        finally:
            entry['generated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
            write_atomic(report_path, json.dumps(report, indent=2, ensure_ascii=False))

    summary = {}
    for k in targets:
        summary.setdefault(report.get(k, {}).get('status', 'missing'), []).append(k)
    print('\nSummary')
    for status, ks in sorted(summary.items()):
        print(f'  {status:14} {len(ks):3}  {", ".join(ks) if status != "ok" else ""}')
    print(f'\nImages: {out / "images"}\nItems:  {out / "items"}\nReport: {report_path}')
    print('Nothing was written to AWS. Review, then run: upload (dry run) and upload --confirm.')


# ---------------------------------------------------------------- upload

def cmd_upload(args):
    out = Path(args.out)
    report = json.loads((out / 'report.json').read_text())
    allowed = {'ok', 'warn'} if args.include_warnings else {'ok'}
    if args.only:
        sep = ';' if ';' in args.only else ','
        keys = [k.strip() for k in args.only.split(sep) if k.strip()]
    else:
        keys = [k for k, e in report.items() if e.get('status') in allowed]
    game = set(load_frontend_targets()[0])
    dropped = [k for k in keys if k not in game]
    if dropped:
        sys.exit(f'Not in the game (countries.js), refusing to upload: {", ".join(dropped)}')
    if not args.include_warnings:
        held = [k for k, e in report.items() if e.get('status') == 'warn' and k not in keys]
        if held:
            print(f'Held back (warnings; pass --include-warnings or --only): {", ".join(held)}')

    plan = []
    for k in keys:
        img = out / 'images' / f'{k}.webp'
        item = out / 'items' / f'{k}.json'
        if not (img.exists() and item.exists()):
            print(f'  {k}: missing files, skipped')
            continue
        plan.append((k, img, item))

    mode = 'WRITE' if args.confirm else 'DRY RUN'
    print(f'{mode}: {len(plan)} countries -> s3://{S3_BUCKET}/<key>.webp ({AWS_REGION})'
          f'{", overwriting existing" if args.overwrite else ", never overwriting"}')
    for k, img, _ in plan:
        print(f'  {k}  ({img.stat().st_size:,} bytes)')
    if not args.confirm:
        print('\nDry run only. Add --confirm to write.')
        return

    import boto3
    from botocore.exceptions import ClientError
    session = boto3.Session(profile_name=args.profile, region_name=AWS_REGION)
    s3 = session.client('s3')

    done, failed = [], []
    for k, img, _ in plan:
        try:
            put = dict(Bucket=S3_BUCKET, Key=f'{k}.webp', Body=img.read_bytes(), ContentType='image/webp',
                       CacheControl=IMAGE_CACHE_CONTROL)
            if not args.overwrite:
                put['IfNoneMatch'] = '*'
            s3.put_object(**put)
            done.append(k)
            print(f'  wrote {k}')
        except ClientError as e:
            code = e.response.get('Error', {}).get('Code')
            hint = ' (already exists; use --overwrite)' if code == 'PreconditionFailed' else ''
            failed.append(k)
            print(f'  FAILED {k}: {code}{hint}')
    print(f'\n{len(done)} written, {len(failed)} failed')
    if done and args.invalidate:
        paths = ['/' + quote(f'{k}.webp') for k in done]
        if len(paths) > 100:
            paths = ['/*']
        cf = session.client('cloudfront')
        r = cf.create_invalidation(DistributionId=args.invalidate, InvalidationBatch={
            'Paths': {'Quantity': len(paths), 'Items': paths}, 'CallerReference': f'regen-{time.time()}'})
        print(f'CloudFront invalidation {r["Invalidation"]["Id"]} for {len(paths)} path(s)')
    elif done:
        print(f'Images are cached by CloudFront for up to a day; pass --invalidate {CF_DISTRIBUTION} to refresh now.')
    if done:
        print('Next: export-json, then commit the JSON in the biomedle front end (the game reads data from it).')


# ---------------------------------------------------------------- export-json

def cmd_export_json(args):
    """All items -> one compact JSON that the front end bundles: {key: {total_area, eco_data}}."""
    out = Path(args.out)
    report = json.loads((out / 'report.json').read_text())
    game = set(load_frontend_targets()[0])  # only the game's countries; never territories or leftovers
    keys = sorted(k for k, e in report.items() if e.get('status') in ('ok', 'warn') and k in game)
    data = {}
    for k in keys:
        item = json.loads((out / 'items' / f'{k}.json').read_text())
        eco = {b: round(v, 6) for b, v in item['eco_data'].items() if round(v, 6) > 0}
        data[k] = {'total_area': round(item['total_area']), 'eco_data': eco}
    dest = Path(args.dest)
    dest.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'), sort_keys=True) + '\n')
    print(f'{len(data)} countries -> {dest} ({dest.stat().st_size:,} bytes)')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)

    g = sub.add_parser('generate', help='Earth Engine -> local files (no AWS)')
    g.add_argument('--project', default=os.environ.get('EE_PROJECT'),
                   help='Google Cloud project registered for Earth Engine (or env EE_PROJECT)')
    g.add_argument('--only', help='Comma-separated front-end keys instead of all missing ones')
    g.add_argument('--all', action='store_true', help='Every front-end country, not only the missing ones')
    g.add_argument('--force', action='store_true', help='Redo countries already generated')
    g.add_argument('--borders', choices=['gaul', 'lsib'], default='gaul',
                   help='Country boundaries: FAO GAUL 2015 (non-commercial only) or USDOS LSIB 2017 (public domain)')
    g.add_argument('--out', default=str(DEFAULT_OUT))

    u = sub.add_parser('upload', help='local map images -> S3 (dry run unless --confirm)')
    u.add_argument('--profile', help='AWS CLI profile with write access')
    u.add_argument('--only', help='Comma-separated keys to upload')
    u.add_argument('--include-warnings', action='store_true', help='Also upload countries with warnings')
    u.add_argument('--overwrite', action='store_true', help='Replace existing S3 objects')
    u.add_argument('--confirm', action='store_true', help='Actually write to AWS')
    u.add_argument('--invalidate', metavar='DISTRIBUTION_ID',
                   help=f'Invalidate the written images in this CloudFront distribution (images: {CF_DISTRIBUTION})')
    u.add_argument('--out', default=str(DEFAULT_OUT))

    e = sub.add_parser('export-json', help='local items -> one JSON for the front end bundle')
    e.add_argument('--out', default=str(DEFAULT_OUT))
    e.add_argument('--dest', default=str(DEFAULT_JSON_DEST))

    args = p.parse_args()
    if args.cmd == 'export-json':
        cmd_export_json(args)
    elif args.cmd == 'generate':
        if not args.project:
            sys.exit('generate needs --project (or env EE_PROJECT): a Cloud project registered for Earth Engine')
        cmd_generate(args)
    else:
        if args.confirm and not args.profile:
            sys.exit('upload --confirm needs --profile (an AWS profile with write access)')
        cmd_upload(args)


if __name__ == '__main__':
    main()
