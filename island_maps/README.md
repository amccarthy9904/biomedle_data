# Enlarged-island maps

Scripts behind the maps of Tuvalu, Maldives, Marshall Islands, Kiribati, Mauritius, Palau, Micronesia, Seychelles and Tonga.
They are copies of `regen_out/island_mockups/src/` and run from `regen_out/island_mockups` (paths are relative to it):
`dl10.py` + `smooth.py` draw Tuvalu (`dl10.py` needs the first outlines in `src/isl/`), `dl_all.py` downloads the other outlines,
`draw.py` draws eight countries and the review page, and `maldives_options.py` then `maldives.py` replace the Maldives map.

`regen_countries.py generate` writes ordinary maps for these nine: put these over them before `upload`.
