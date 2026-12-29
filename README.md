# Biomedle data

Data pipeline for **[Biomedle](https://www.9904.io/biomedle)**, a daily geography puzzle: guess the mystery country from a pie chart of its biomes.

This repo builds the country data the game uses: each country's biome shares and area, and a map image of its biomes. The game itself is in [amccarthy9904/biomedle](https://github.com/amccarthy9904/biomedle).

**Play it at https://www.9904.io/biomedle**

## How it works

`regen_countries.py` reads country boundaries and [RESOLVE Ecoregions 2017](https://ecoregions.appspot.com/) from Google Earth Engine, then:

- `generate` renders each country's biome map as a transparent WebP (Earth Engine JPEG on black, with the black made transparent) and computes its biome shares and area into a local folder (`regen_out/` by default). It never touches AWS.
- `upload` copies the map images to the S3 bucket the game serves through CloudFront. It only prints what it would do unless you pass `--confirm`. It also still writes to the DynamoDB table of the old API, which has been retired.
- `export-json` writes one JSON file with every country's biome shares and area, which the game bundles as `src/game/countryData.json`.

Run `python regen_countries.py <command> --help` for options. Earth Engine needs an authenticated Google account (`earthengine authenticate`).

`get_data.py`, `tiff_to_png.py` and `montenegro.py` are from the first version of the pipeline. Its `img_tif/` and `img_png/` image folders were deleted on 2026-12-29.
