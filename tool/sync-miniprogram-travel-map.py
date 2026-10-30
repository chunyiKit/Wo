"""从 App 地图数据生成小程序模块与底图：backend/.venv/bin/python tool/sync-miniprogram-travel-map.py。"""
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[1]
target = root / "miniprogram/package-travel/data"
target.mkdir(parents=True, exist_ok=True)
for name in ("china_cities", "china_districts"):
    source = f"assets/maps/{name}.json"
    data = json.loads((root / source).read_text())
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    (target / f"{name}.js").write_text(
        f"// 与 App 共用 {source}；由 tool/sync-miniprogram-travel-map.py 生成。\nmodule.exports = {body};\n"
    )

# 与 App 相同的投影及两倍纹理，平移缩放时直接贴底图，不让原生 Canvas 遮挡控件。
sx = 1000 / 62.5
sy = sx / math.cos(math.radians(35.65))
image = Image.new("RGBA", (2000, math.ceil(36.3 * sy * 2)), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
data = json.loads((root / "assets/maps/china_provinces.json").read_text())
for province in data["provinces"]:
    if "南海" in province["name"]:
        continue
    for ring in province["rings"]:
        points = [((lng - 73) * sx * 2, (53.8 - lat) * sy * 2) for lng, lat in ring]
        draw.polygon(points, fill="#e7d8c4", outline="#bea98f", width=2)
image.save(target / "china-land.png", optimize=True)
