#!/usr/bin/env python3
"""Build the Flock camera map as a static website in docs/ (ready for GitHub Pages).

    pip install -r requirements.txt
    python build_map.py            # download inputs, build docs/
    python build_map.py --serve    # build, then open http://localhost:8000

The finished page has four on/off layers:
    1. Flock cameras             Washington Post / OpenStreetMap
    2. 2026 U.S. House results   district winner and margin, blue vs. red
    3. Population density        2020 Census, by county, then by tract as you zoom in
    4. Agricultural land         2022 USDA Census of Agriculture, by county

Farmland comes from data/farmland_2022.csv. To rebuild that table from the raw
USDA file, run:  python build_map.py --usda path/to/qs.census2022.txt.gz
"""
import argparse
import csv
import functools
import gzip
import http.server
import json
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import mapping, shape

ROOT = Path(__file__).resolve().parent
DATA, CACHE, DOCS = ROOT / "data", ROOT / "cache", ROOT / "docs"
OUT = DOCS / "data"

RAW = "https://raw.githubusercontent.com"
CENSUS = f"{RAW}/uscensusbureau/citysdk/master/v2/GeoJSON/500k/2020"
POLICYENGINE = f"{RAW}/PolicyEngine/policyengine-ui-kit/main"
SOURCES = {
    "cameras.csv": f"{RAW}/washingtonpost/data-flock-cameras/main/data/cameras/flock_cameras.csv",
    "districts.json": f"{POLICYENGINE}/src/visualization/data/congressionalDistrictsGeo120.json",
    "district_pop.csv": f"{POLICYENGINE}/data-sources/congressional-districts/cd120/district_population_cd120.csv",
    "tract_pop.csv.gz": f"{POLICYENGINE}/data-sources/congressional-districts/cd120/tract_cd120.csv.gz",
    "counties.json": f"{CENSUS}/county.json",
    "places.json": f"{RAW}/nvkelso/natural-earth-vector/master/geojson/ne_10m_populated_places_simple.geojson",
}
# 50 states + DC
STATES = [f"{i:02d}" for i in range(1, 57) if i not in (3, 7, 14, 43, 52)]
SQM_PER_SQMI = 2_589_988.11


# ---------------------------------------------------------------- helpers
def fetch(name, url):
    """Download once into cache/ and return the local path."""
    path = CACHE / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print("  downloading", name)
        tmp = path.with_suffix(path.suffix + ".part")
        with urllib.request.urlopen(url, timeout=180) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        tmp.rename(path)
    return path


def read_features(path):
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def round_coords(obj, digits):
    if isinstance(obj, (list, tuple)):
        return [round_coords(o, digits) for o in obj]
    return round(obj, digits)


def write_geojson(name, geoms, props, digits=4):
    feats = []
    for g, p in zip(geoms, props):
        if g is None or g.is_empty:
            continue
        m = mapping(g)
        feats.append({"type": "Feature", "properties": p,
                      "geometry": {"type": m["type"],
                                   "coordinates": round_coords(m["coordinates"], digits)}})
    # one feature per line keeps the file readable and easy to diff
    body = ",\n".join(json.dumps(f, separators=(",", ":")) for f in feats)
    (OUT / name).write_text('{"type":"FeatureCollection","features":[\n' + body + "\n]}")
    print(f"  {name}: {len(feats):,} features, {(OUT / name).stat().st_size / 1e6:.1f} MB")


def view_box(state, geom):
    """Bounding box for the page's "Go to" menu."""
    if state == "AK":  # the Aleutians cross the date line
        return [-170, 54, -130, 71.4]
    if state == "HI":  # leave out the uninhabited northwestern islands
        return [-160.3, 18.9, -154.8, 22.3]
    return [round(v, 2) for v in geom.bounds]


# ---------------------------------------------------------------- layers
def build_cameras_and_districts():
    print("Cameras and election results")
    cams = pd.read_csv(fetch("cameras.csv", SOURCES["cameras.csv"]), dtype={"ori": str})
    # 0 = seen in street imagery, 1 = in Flock's own or leaked data, 2 = OpenStreetMap only
    cams["tier"] = cams.source_tier.str[0].map({"a": 0, "b": 1, "c": 2})

    feats = [f for f in read_features(fetch("districts.json", SOURCES["districts.json"]))
             if f["properties"]["STUSPS"] != "PR"]
    ids = np.array([f["properties"]["DISTRICT_ID"] for f in feats])
    states = np.array([f["properties"]["STUSPS"] for f in feats])
    geoms = np.array([shapely.make_valid(shape(f["geometry"])) for f in feats])

    # Put each camera in the nearest district of its own state (distance 0 = inside).
    # "Nearest" catches cameras that fall just outside the simplified shoreline.
    cams["district"] = ""
    for st, idx in cams.groupby("state").indices.items():
        here = np.flatnonzero(states == st)
        pts = shapely.points(cams.longitude.values[idx], cams.latitude.values[idx])
        nearest = shapely.STRtree(geoms[here]).query_nearest(pts, all_matches=False)[1]
        cams.iloc[idx, cams.columns.get_loc("district")] = ids[here][nearest]
    vetted = cams[cams.tier < 2].district.value_counts()
    osm_only = cams[cams.tier == 2].district.value_counts()

    pop = pd.read_csv(fetch("district_pop.csv", SOURCES["district_pop.csv"]),
                      index_col="district_id").population
    results = {r["district_id"]: r
               for r in csv.DictReader(open(DATA / "house_results_2026.csv", encoding="utf-8"))}

    props, table = [], []
    for f, d in zip(feats, ids):
        r, n = results[d], int(vetted.get(d, 0))
        win, second = float(r["winner_pct"] or 100), float(r["runner_up_pct"] or 0)
        sign = {"D": 1, "R": -1}[r["winner_party"]]
        if not r["runner_up"]:
            kind = "unopposed"
        elif r["runner_up_party"] == r["winner_party"]:
            kind = "same party"
        else:
            kind = "contested"
        # Signed margin drives the colour. Races without an opposing party get the full shade.
        lead = win - second if kind == "contested" else 100
        at_large = "at Large" in f["properties"]["NAMELSAD"] or d == "DC-01"
        name = f["properties"]["STATE_NAME"] + (" at large" if at_large else f" {int(d[3:])}")
        p = {"id": d, "name": name, "party": r["winner_party"], "m": round(sign * lead, 1),
             "kind": kind, "win": r["winner"], "wp": r["winner_pct"], "opp": r["runner_up"],
             "op": r["runner_up_party"], "opct": r["runner_up_pct"], "cams": n,
             "osm": int(osm_only.get(d, 0)), "rate": round(n / pop[d] * 1e5, 1)}
        props.append(p)
        table.append({"district_id": d, "winner": r["winner"], "winner_party": r["winner_party"],
                      "winner_pct": r["winner_pct"], "runner_up": r["runner_up"],
                      "runner_up_party": r["runner_up_party"], "runner_up_pct": r["runner_up_pct"],
                      "cameras": n, "cameras_osm_only": p["osm"], "population_2020": int(pop[d]),
                      "cameras_per_100k": p["rate"]})
    write_geojson("districts.json", geoms, props)
    names = {f["properties"]["STUSPS"]: (f["properties"]["STATE_NAME"], f["properties"]["STATEFP"]) for f in feats}
    outlines = [shapely.union_all(geoms[states == st], grid_size=0.0001) for st in names]
    write_geojson("states.json", outlines,
                  [{"n": n, "f": fips, "b": view_box(st, g)} for (st, (n, fips)), g in zip(names.items(), outlines)])
    pd.DataFrame(table).to_csv(OUT / "district_summary.csv", index=False)

    out = cams[["longitude", "latitude", "tier"]].round(5)
    out.to_csv(OUT / "cameras.csv", index=False, header=["lon", "lat", "tier"])
    print(f"  cameras.csv: {len(out):,} cameras")


def tract_population():
    df = pd.read_csv(fetch("tract_pop.csv.gz", SOURCES["tract_pop.csv.gz"]), dtype={"tract_geoid": str})
    return df.groupby("tract_geoid").population.sum()  # tracts can be split across districts


def per_sq_mile(people, land_sqm):
    d = people / (land_sqm / SQM_PER_SQMI) if land_sqm else 0
    return round(d, 1) if d < 10 else round(d)


def build_tract_density(pop):
    """One file per state, so the page only downloads the states in view."""
    print("Population density by census tract")
    with ThreadPoolExecutor(4) as pool:
        paths = list(pool.map(
            lambda s: fetch(f"tracts/{s}.json", f"{CENSUS}/{s}/tract.json"), STATES))
    (OUT / "tracts").mkdir(exist_ok=True)
    for state, path in zip(STATES, paths):
        feats = read_features(path)
        # coverage_simplify thins shared borders identically, so no gaps open between tracts
        geoms = shapely.coverage_simplify(np.array([shape(f["geometry"]) for f in feats]), 0.007)
        write_geojson(f"tracts/{state}.json", geoms, [
            {"d": per_sq_mile(int(pop.get(f["properties"]["GEOID"], 0)), f["properties"]["ALAND"])}
            for f in feats])


def farmland_from_usda(path):
    """Boil the 2.3 GB USDA Quick Stats file down to one row per county."""
    print("Reading", path)
    items = {"FARM OPERATIONS - ACRES OPERATED": "farm_acres",
             "AG LAND, CROPLAND - ACRES": "cropland_acres",
             "LAND AREA, INCL NON-AG - ACRES": "land_acres"}
    rows = {}
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            col = items.get(r["SHORT_DESC"])
            # rows without a county code are Alaska's multi-county reporting areas
            if col and r["COUNTY_ANSI"].strip() and r["AGG_LEVEL_DESC"] == "COUNTY" and r["DOMAIN_DESC"] == "TOTAL":
                fips = r["STATE_ANSI"].zfill(2) + r["COUNTY_ANSI"].zfill(3)
                v = r["VALUE"].strip().replace(",", "")
                row = rows.setdefault(fips, {"fips": fips, "county": r["COUNTY_NAME"].title(),
                                             "state": r["STATE_ALPHA"]})
                row[col] = int(v) if v.isdigit() else ""  # (D) = withheld by USDA
    df = pd.DataFrame(rows.values()).sort_values("fips")
    df = df[["fips", "county", "state", *items.values()]]
    for c in items.values():
        df[c] = pd.to_numeric(df[c]).astype("Int64")
    df.to_csv(DATA / "farmland_2022.csv", index=False)
    print(f"  data/farmland_2022.csv: {len(df):,} counties")


def build_counties(tract_pop):
    print("Agricultural land and population density by county")
    pop = tract_pop.groupby(tract_pop.index.str[:5]).sum()
    ag = pd.read_csv(DATA / "farmland_2022.csv", dtype={"fips": str}).set_index("fips")
    feats = [f for f in read_features(fetch("counties.json", SOURCES["counties.json"]))
             if f["properties"]["STATEFP"] in STATES]
    geoms = shapely.coverage_simplify(np.array([shape(f["geometry"]) for f in feats]), 0.02)
    props, missing = [], []
    for f in feats:
        q = f["properties"]
        p = {"n": f'{q["NAME"]}, {q.get("STUSPS") or q.get("STATE_NAME", "")}', 
             "d": per_sq_mile(int(pop.get(q["GEOID"], 0)), q["ALAND"]), "farm": None, "crop": None}
        if q["GEOID"] in ag.index:
            a = ag.loc[q["GEOID"]]
            for key, col in (("farm", "farm_acres"), ("crop", "cropland_acres")):
                if pd.notna(a[col]) and pd.notna(a.land_acres):
                    # Acres are credited to the farm's home county, so a few pass 100%
                    p[key] = min(100, round(100 * a[col] / a.land_acres, 1))
        else:
            missing.append(p["n"])
        props.append(p)
    write_geojson("counties.json", geoms, props)
    print(f"  {len(missing)} counties not in the USDA table; unmatched USDA rows:",
          len(set(ag.index) - {f["properties"]["GEOID"] for f in feats}))


def build_labels():
    cities = [f for f in read_features(fetch("places.json", SOURCES["places.json"]))
              if f["properties"]["adm0_a3"] == "USA"]
    rows = sorted(([f["properties"]["name"], *round_coords(f["geometry"]["coordinates"], 3),
                    int(f["properties"]["pop_max"])] for f in cities), key=lambda r: -r[3])
    (OUT / "cities.json").write_text(
        "[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--usda", metavar="FILE", help="rebuild farmland table from qs.census2022.txt.gz")
    ap.add_argument("--serve", action="store_true", help="preview at http://localhost:8000 when done")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    if args.usda:
        farmland_from_usda(args.usda)
    build_cameras_and_districts()
    pop = tract_population()
    build_tract_density(pop)
    build_counties(pop)
    build_labels()
    shutil.copy(ROOT / "template.html", DOCS / "index.html")
    (DOCS / ".nojekyll").touch()  # tell GitHub Pages to serve files as they are
    print("Done. The site is in docs/")

    if args.serve:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DOCS))
        print("Preview: http://localhost:8000  (Ctrl+C to stop)")
        http.server.ThreadingHTTPServer(("127.0.0.1", 8000), handler).serve_forever()


if __name__ == "__main__":
    main()
