"""日本の全市区町村について、三大都市圏の中心（東京駅・大阪駅・名古屋駅）からの直線距離を計算する。

入力: data/raw/localgovjp-utf8.csv（役所所在地の緯度経度, code4fukui/localgovjp, CC0）
出力: data/japan_municipal_distance.csv
市区町村別TFR（厚労省 人口動態保健所・市区町村別統計）と結合してトカイナカ仮説を検証するための前処理。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, RAW

CORES = {"東京": (35.681236, 139.767125), "大阪": (34.702485, 135.495951), "名古屋": (35.170915, 136.881537)}
BANDS = [0, 10, 20, 30, 50, 100, 150, 200, 300, 5000]
BAND_LABELS = ["0–10km", "10–20km", "20–30km", "30–50km", "50–100km", "100–150km", "150–200km", "200–300km", "300km以上"]


def haversine(lat1, lon1, lat2, lon2):
    r = 6371.0088
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi = p2 - p1
    dl = np.radians(lon2 - lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


g = pd.read_csv(RAW / "localgovjp-utf8.csv", dtype={"lgcode": str, "cid": str})
g["code5"] = g["lgcode"].str[:5]
for name, (lat, lon) in CORES.items():
    g[f"dist_{name}"] = haversine(g.lat, g.lng, lat, lon)
dist_cols = [f"dist_{n}" for n in CORES]
g["nearest_core"] = g[dist_cols].idxmin(axis=1).str.replace("dist_", "")
g["dist_nearest_km"] = g[dist_cols].min(axis=1)
g["band"] = pd.cut(g.dist_nearest_km, BANDS, labels=BAND_LABELS, right=False)
out = g[["code5", "pref", "city", "lat", "lng", "nearest_core", "dist_nearest_km", "band"] + dist_cols].round(3)
out.to_csv(DATA / "japan_municipal_distance.csv", index=False)
print(len(out), "municipalities")
print(out.band.value_counts().sort_index().to_string())
print(out[out.city.isin(["つくば市", "小田原市", "熊谷市", "成田市", "宇都宮市", "前橋市", "甲府市", "大津市", "津市", "岐阜市", "姫路市", "和歌山市", "福井市", "那覇市"])][["pref", "city", "nearest_core", "dist_nearest_km", "band"]].to_string(index=False))
