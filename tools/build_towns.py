"""Build the offline populated-place lookup from the GeoNames cities500 extract."""
from __future__ import annotations

import argparse
import gzip
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


SOURCE = "https://download.geonames.org/export/dump/"
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "meteorrx" / "data" / "towns.tsv.gz"
AU_STATES = {
    "Australian Capital Territory": "ACT", "New South Wales": "NSW",
    "Northern Territory": "NT", "Queensland": "QLD",
    "South Australia": "SA", "Tasmania": "TAS", "Victoria": "VIC",
    "Western Australia": "WA",
}


def source_file(name: str) -> Path:
    path = ROOT / "build" / name
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(SOURCE + name, timeout=60) as response, path.open("wb") as target:
            while block := response.read(1024 * 1024):
                target.write(block)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use an already downloaded cities500.zip")
    args = parser.parse_args()
    archive = args.archive or source_file("cities500.zip")
    regions = {}
    with source_file("admin1CodesASCII.txt").open(encoding="utf-8") as source:
        for line in source:
            fields = line.rstrip("\n").split("\t")
            if len(fields) >= 2:
                regions[fields[0]] = fields[1]
    countries = {}
    with source_file("countryInfo.txt").open(encoding="utf-8") as source:
        for line in source:
            if line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) >= 5:
                countries[fields[0]] = fields[4]
    count = 0
    with ZipFile(archive) as source, OUTPUT.open("wb") as target:
        with source.open("cities500.txt") as rows, gzip.GzipFile(
                filename="", mode="wb", fileobj=target, compresslevel=9, mtime=0) as compressed:
            for row in rows:
                fields = row.decode("utf-8").rstrip("\n").split("\t")
                if len(fields) < 11 or fields[6] != "P":
                    continue
                name, latitude, longitude = fields[1], fields[4], fields[5]
                country_code, region_code = fields[8], fields[10]
                region = regions.get(f"{country_code}.{region_code}", "")
                if country_code == "AU":
                    region = AU_STATES.get(region, region)
                country = countries.get(country_code, country_code)
                compressed.write(f"{name}\t{latitude}\t{longitude}\t{region}\t{country}\n".encode("utf-8"))
                count += 1
    print(f"Wrote {count} populated places to {OUTPUT}")


if __name__ == "__main__":
    main()
