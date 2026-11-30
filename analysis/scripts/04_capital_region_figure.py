"""図7: 首都圏の人口シェアとGDPシェア（バンコク・東京・ソウル）
数値の出所は data/capital_region_shares.csv と research_notes の bangkok_tokyo_concentration.md を参照。
"""
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, FIG
import style as S

S.setup()
d = pd.read_csv(DATA / "capital_region_shares.csv").iloc[::-1].reset_index(drop=True)
fig, ax = plt.subplots(figsize=(9.0, 4.2))
y = np.arange(len(d))
h = 0.34
gap = 0.03
ax.barh(y + h / 2 + gap, d.pop_share_pct, height=h, color=S.BLUE, label="人口シェア")
ax.barh(y - h / 2 - gap, d.gdp_share_pct, height=h, color=S.ORANGE, label="GDPシェア")
for yi, r in zip(y, d.itertuples()):
    ax.text(r.pop_share_pct + 0.8, yi + h / 2 + gap, f"{r.pop_share_pct:.1f}%", va="center", fontsize=10, color=S.INK)
    ax.text(r.gdp_share_pct + 0.8, yi - h / 2 - gap, f"{r.gdp_share_pct:.1f}%", va="center", fontsize=10, color=S.INK)
    ax.text(69, yi, f"GDP÷人口 = {r.gdp_share_pct / r.pop_share_pct:.2f}倍", va="center", ha="right", fontsize=10, color=S.INK)
ax.set_yticks(y)
ax.set_yticklabels(d.region_ja, fontsize=10, color=S.INK)
ax.set_xlim(0, 70)
ax.set_xlabel("全国に占める割合（%）")
ax.grid(axis="y", visible=False)
ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, fontsize=9.5)
fig.suptitle("図7　首都圏への集中: バンコクは人口より「富」の集中が際立つ", x=0.02, y=1.02, ha="left", fontsize=12.5)
fig.text(0.02, -0.09, "出所: タイNESDC地域勘定(2023年), 総務省 国勢調査(2025年)・内閣府 県民経済計算(2022年度), 韓国統計庁。\n"
         "定義と年次は地域により異なる（詳細は data/capital_region_shares.csv）。元の主張は「バンコク圏: 人口25%・富60%、東京圏: GDPせいぜい30%」。",
         fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig7_capital_region_shares.png")
print("ok")
