#!/usr/bin/env python3
"""从 App 已有地图数据生成植物天气的地区参考坐标，不使用设备定位。"""

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets/maps"
OUT = ROOT / "miniprogram/package-plant/data/weather-regions.js"


def inside(x, y, ring):
    hit = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (
            b[1] - a[1]
        ) + a[0]:
            hit = not hit
    return hit


def city_key(name):
    return name.removesuffix("市")


def main():
    provinces = json.loads((ASSETS / "china_provinces.json").read_text())["provinces"]
    cities = json.loads((ASSETS / "china_cities.json").read_text())
    districts = json.loads((ASSETS / "china_districts.json").read_text())
    aliases = {p["name"]: p["name"] for p in provinces}
    aliases.update({n.removesuffix("市"): n for n in aliases if n.endswith("市")})
    centers = {
        aliases[r["name"]]: [r["lat"], r["lng"]] for r in cities if r["name"] in aliases
    }
    boxes = []
    for p in provinces:
        for ring in p["rings"]:
            boxes.append(
                (
                    p["name"],
                    min(v[0] for v in ring),
                    min(v[1] for v in ring),
                    max(v[0] for v in ring),
                    max(v[1] for v in ring),
                    ring,
                )
            )

    def province_for(r):
        x, y = r["lng"], r["lat"]
        found = {
            n
            for n, left, bottom, right, top, ring in boxes
            if left <= x <= right and bottom <= y <= top and inside(x, y, ring)
        }
        return next(iter(found)) if len(found) == 1 else None

    city_provinces = defaultdict(set)
    city_rows = []
    for r in cities:
        p = aliases.get(r["name"]) or province_for(r)
        if p:
            city_provinces[city_key(r["name"])].add(p)
            city_rows.append([p, city_key(r["name"]), r["name"], r["lat"], r["lng"]])
    rows = []
    skipped = 0
    for r in districts:
        parents = city_provinces[city_key(r["region"])]
        p = next(iter(parents)) if len(parents) == 1 else province_for(r)
        if p:
            rows.append([p, city_key(r["region"]), r["name"], r["lat"], r["lng"]])
        else:
            skipped += 1
    data = {"provinces": centers, "cities": city_rows, "districts": rows}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "// 地区参考坐标，来源 assets/maps；由 tool/sync-miniprogram-plant-regions.py 生成。\nmodule.exports = "
        + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )
    print(
        f"已生成 {len(centers)} 个省级参考点、{len(city_rows)} 个城市参考点、{len(rows)} 个区县参考点；{skipped} 个区县待补充时按城市查询。"
    )


if __name__ == "__main__":
    main()
