# Flock cameras and the 2026 vote

An interactive U.S. map with four layers you can switch on and off:

| Layer | What it shows | Source |
|---|---|---|
| Flock cameras | 129,772 locations, plus 38,392 optional ones reported only by volunteers | [Washington Post](https://github.com/washingtonpost/data-flock-cameras), including OpenStreetMap data |
| Voting results | Winner and margin in each U.S. House district, November 2026, on the 2026 lines | Wikipedia results as of December 13, 2026, via [this archive](https://github.com/JeffAirData/usa-congress-elections-2024-2026); boundaries from [PolicyEngine](https://github.com/PolicyEngine/policyengine-ui-kit) and the Census Bureau |
| Population density | People per square mile, by county, then by census tract as you zoom in | 2020 Census |
| Agricultural land | Farmland or cropland as a share of county land | USDA 2022 Census of Agriculture |

Click anywhere on the map for the numbers behind the layers that are on.

## Put it online with GitHub Pages

1. Create a public repository on GitHub and upload everything in this folder.
2. Open **Settings > Pages**. Under **Build and deployment**, choose **Deploy from a branch**.
3. Pick the `main` branch and the `/docs` folder, then **Save**.

The site appears at `https://YOUR-USERNAME.github.io/YOUR-REPO/` after a minute or two.

## Rebuild or change it

```
pip install -r requirements.txt
python build_map.py --serve
```

This downloads the inputs into `cache/`, rebuilds `docs/`, and previews it at http://localhost:8000.
Opening `docs/index.html` by double-clicking will not work, because browsers block local data files.

- Change colors, wording or layout in `template.html`, then run the script again.
- Election results are in `data/house_results_2026.csv`. Edit that file to correct or replace them.
- `python build_map.py --usda qs.census2022.txt.gz` rebuilds the farmland table from the raw USDA file.
- `docs/data/district_summary.csv` has one row per district: result, cameras, population, and cameras per 100,000 people. It is ready for Stata or R.

## Read this before drawing conclusions

- **Locations are a snapshot.** They cover roughly 2024 to 2026, and some cameras have since been removed. The list is not complete.
- **Location is not ownership.** Businesses, homeowners' associations and neighboring agencies run many of these cameras.
- **The results are not a certified file.** They were cross-checked against state election office counts from November 6, but use certified returns for published work.
- **District lines are simplified.** About 5% of cameras sit within roughly 300 meters of a line between districts, so a few may be counted in the neighboring one.
- **Some races lacked a two-party contest.** Unopposed and same-party races get the darkest shade of the winner's party.
- **Louisiana 5 and 6** show the December 12 runoff. **Alaska** shows the final ranked-choice round.
- **Farmland belongs to the farm's home county** in USDA data, so shares are approximate and capped at 100%. The table has no usable farmland figure for 89 areas, mostly cities and Alaska.
- **These are district patterns.** They do not show how individual voters feel about cameras, or that politics explains where cameras go.

## Licenses

Camera data: Open Database License 1.0, © OpenStreetMap contributors. Keep that credit if you reuse it.
Census and USDA data are public domain. Wikipedia-derived results: CC BY-SA 4.0. MapLibre GL JS: BSD 3-Clause.
