"""図8: 三大都市中心からの距離帯別TFR, 図9: 都道府県別TFRと可住地人口密度"""
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, FIG, RES
import style as S

S.setup()
res = json.loads((RES / "japan_results.json").read_text())
NATIONAL = res["national_tfr_2018_2022"]
BANDS = ["0–10km", "10–20km", "20–30km", "30–50km", "50–100km", "100–150km", "150–200km", "200–300km", "300km以上"]

# ------------------------------------------------------------------ 図8
fig, ax = plt.subplots(figsize=(9.6, 5.4))
x = np.arange(len(BANDS))
i5 = BANDS.index("50–100km")
ax.axvspan(i5 - 0.5, i5 + 0.5, color="#f3f3f3", zorder=0)
ax.text(i5, 1.635, "トカイナカ\n（50–100km圏）", ha="center", va="top", fontsize=9.5, color=S.INK2)
ax.axhline(NATIONAL, color=S.AXIS, linewidth=1.0, zorder=1)
ax.text(-0.45, NATIONAL - 0.008, f"全国 {NATIONAL:.2f}", fontsize=9, color=S.INK2, va="top")
series = [("東京", S.BLUE, "東京駅から"), ("大阪", S.ORANGE, "大阪駅から"), ("名古屋", S.AQUA, "名古屋駅から")]
ends = {}
for core, col, lab in series:
    t = res["bands_by_core"][core]
    xs = [i for i, b in enumerate(BANDS) if b in t]
    ys = [t[b]["tfr_人口加重"] for b in BANDS if b in t]
    ax.plot(xs, ys, color=col, linewidth=2, marker="o", markersize=7, markeredgecolor="white", markeredgewidth=1.5, label=lab, zorder=3)
    ends[core] = (xs[-1], ys[-1])
ax.annotate("東京から（東北・北海道で低下）", ends["東京"], xytext=(-8, -16), textcoords="offset points", ha="right", fontsize=9.5, color=S.INK)
ax.annotate("大阪から（九州・沖縄で最高）", ends["大阪"], xytext=(-8, 9), textcoords="offset points", ha="right", fontsize=9.5, color=S.INK)
ax.annotate("名古屋から", ends["名古屋"], xytext=(8, -15), textcoords="offset points", ha="left", fontsize=9.5, color=S.INK)
ax.set_xticks(x)
ax.set_xticklabels(BANDS, fontsize=9)
ax.set_xlim(-0.5, len(BANDS) - 0.5)
ax.set_ylim(1.05, 1.65)
ax.set_xlabel("最寄りの三大都市中心からの直線距離")
ax.set_ylabel("合計特殊出生率（人口加重平均）")
ax.grid(axis="x", visible=False)
ax.legend(loc="lower right", fontsize=9.5)
fig.suptitle("図8　トカイナカ（50–100km圏）は都心より高いが、最も高いのはさらに遠い地域", x=0.02, y=1.0, ha="left", fontsize=12.5)
fig.text(0.02, -0.04, "出所: 厚生労働省「平成30年～令和4年 人口動態保健所・市区町村別統計」（ベイズ推定値, 1,880市区町村）, 総務省「統計でみる市区町村のすがた2026」。\n"
         "各市区町村を役所所在地から最も近い中心（東京駅・大阪駅・名古屋駅）に割り当て、2020年国勢調査人口で加重平均した。", fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig8_japan_distance_bands.png")
plt.close(fig)

# ------------------------------------------------------------------ 図9
p = pd.read_csv(DATA / "japan_prefecture_panel.csv")
fig, ax = plt.subplots(figsize=(8.8, 5.6))
ax.scatter(p.density_habitable, p.tfr, s=34, color=S.BLUE, edgecolor="white", linewidth=0.7, zorder=3)
ax.set_xscale("log")
lx = np.log(p.density_habitable)
sl, ic, r, pv, _ = stats.linregress(lx, p.tfr)
rho = stats.spearmanr(p.density_habitable, p.tfr)
xs = np.linspace(lx.min(), lx.max(), 50)
ax.plot(np.exp(xs), ic + sl * xs, color=S.INK2, linewidth=1.4, zorder=2)
ax.text(0.98, 0.95, f"r = {r:+.2f}（p = {pv:.2f}）\n順位相関 ρ = {rho[0]:+.2f}（p = {rho[1]:.2f}）\n47都道府県", transform=ax.transAxes, ha="right", va="top", fontsize=10.5)
off = {"東京都": (-6, 6), "沖縄県": (6, 0), "北海道": (6, -3), "秋田県": (6, -10), "宮城県": (6, -9), "大阪府": (-6, 7), "神奈川県": (-6, -12),
       "滋賀県": (6, 4), "福井県": (6, 4), "宮崎県": (6, 3), "愛知県": (6, 4), "京都府": (6, -10), "岩手県": (-6, -11),
       "鹿児島県": (-6, 5), "山形県": (-6, 6), "青森県": (-6, -4), "埼玉県": (6, 4), "奈良県": (6, -9), "福岡県": (6, 4), "新潟県": (6, -9)}
for r_ in p.itertuples():
    if r_.name in off:
        dx, dy = off[r_.name]
        ax.annotate(r_.name.replace("県", "").replace("東京都", "東京").replace("大阪府", "大阪").replace("京都府", "京都"), (r_.density_habitable, r_.tfr),
                    xytext=(dx, dy), textcoords="offset points", fontsize=9, color=S.INK, ha="left" if dx >= 0 else "right")
ax.set_xlabel("可住地面積あたり人口密度（人/km², 対数目盛）")
ax.set_ylabel("合計特殊出生率（2018–2022年）")
ax.set_title("図9　国内でも「可住地人口密度」と出生率の関係は弱く、東西差のほうが大きい", loc="left", fontsize=12)
fig.text(0.02, -0.03, "出所: 厚生労働省 人口動態保健所・市区町村別統計（都道府県値）, 総務省 統計でみる市区町村のすがた2026（2020年人口÷2024年可住地面積）。", fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig9_japan_prefecture_density.png")
plt.close(fig)
print("ok")
