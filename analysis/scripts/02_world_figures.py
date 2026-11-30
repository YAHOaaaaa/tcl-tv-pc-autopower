"""国別データの図: 色分け世界地図3枚, 散布図, 残差, 高所得国, ASEAN比較"""
import sys
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from matplotlib.colors import BoundaryNorm
from matplotlib.patches import Patch
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, FIG, RAW, build_cross_section
import style as S

S.setup()
YEAR = 2023
cs = build_cross_section(YEAR)
main = cs.dropna(subset=["tfr", "gdp_pc_ppp", "density"])
main = main[main["pop"] >= 1e6].copy()
m = smf.ols("tfr ~ ln_gdp_pc_ppp + ln_density", main).fit()
main["pred"] = m.fittedvalues
main["resid"] = m.resid
mg = smf.ols("tfr ~ ln_gdp_pc_ppp", main).fit()
main["resid_gdp"] = mg.resid

JA = {"jpn": "日本", "kor": "韓国", "tha": "タイ", "sgp": "シンガポール", "hkg": "香港", "isr": "イスラエル",
      "chn": "中国", "ind": "インド", "usa": "米国", "deu": "ドイツ", "fra": "フランス", "ner": "ニジェール",
      "bgd": "バングラデシュ", "aus": "オーストラリア", "mng": "モンゴル", "nga": "ナイジェリア",
      "vnm": "ベトナム", "mys": "マレーシア", "idn": "インドネシア", "phl": "フィリピン", "mmr": "ミャンマー",
      "khm": "カンボジア", "lao": "ラオス", "can": "カナダ", "fin": "フィンランド", "nld": "オランダ",
      "rus": "ロシア", "sau": "サウジアラビア", "kaz": "カザフスタン", "esp": "スペイン", "ita": "イタリア",
      "gbr": "英国", "swe": "スウェーデン", "rwa": "ルワンダ", "ukr": "ウクライナ", "chl": "チリ",
      "tcd": "チャド", "ago": "アンゴラ", "bra": "ブラジル", "cod": "コンゴ民主", "bel": "ベルギー",
      "nor": "ノルウェー", "pol": "ポーランド", "are": "UAE", "bhr": "バーレーン", "nzl": "ニュージーランド",
      "qat": "カタール", "irl": "アイルランド", "che": "スイス", "bdi": "ブルンジ", "som": "ソマリア",
      "npl": "ネパール", "pak": "パキスタン", "egy": "エジプト", "afg": "アフガニスタン"}

# ------------------------------------------------------------------ 図1 色分け世界地図
world = gpd.read_file(RAW / "ne_110m_admin_0_countries.geojson")
world = world[world.NAME != "Antarctica"].copy()
world["iso"] = world["ISO_A3_EH"].where(world["ISO_A3_EH"] != "-99", world["ADM0_A3"]).str.lower()
world.loc[world.NAME == "Kosovo", "iso"] = "kos"
world = world.to_crs("+proj=robin +lon_0=0")
wm = world.merge(cs[["geo", "tfr", "gdp_pc_ppp", "density"]], left_on="iso", right_on="geo", how="left")
wm = wm.merge(main[["geo", "resid", "resid_gdp"]], on="geo", how="left")

panels = [
    ("tfr", f"合計特殊出生率（{YEAR}年）", [0, 1.3, 1.7, 2.1, 3, 4, 5, 9],
     ["1.3未満", "1.3–1.7", "1.7–2.1", "2.1–3", "3–4", "4–5", "5以上"]),
    ("gdp_pc_ppp", f"一人当たりGDP（{YEAR}年, 購買力平価・2021年国際ドル）", [0, 2500, 5000, 10000, 20000, 40000, 80000, 1e7],
     ["2,500未満", "2,500–5,000", "5,000–1万", "1万–2万", "2万–4万", "4万–8万", "8万以上"]),
    ("density", f"人口密度（{YEAR}年, 人/km²）", [0, 10, 25, 50, 100, 200, 400, 1e6],
     ["10未満", "10–25", "25–50", "50–100", "100–200", "200–400", "400以上"]),
]
fig, axes = plt.subplots(3, 1, figsize=(9.5, 13.6))
for ax, (col, title, bins, labs) in zip(axes, panels):
    cmap = S.seq_cmap(7)
    norm = BoundaryNorm(bins, cmap.N)
    wm.plot(ax=ax, color=S.NODATA, edgecolor="white", linewidth=0.3)
    wm.dropna(subset=[col]).plot(ax=ax, column=col, cmap=cmap, norm=norm, edgecolor="white", linewidth=0.3)
    ax.set_title(title, loc="left", fontsize=12.5, pad=4)
    ax.set_axis_off()
    handles = [Patch(facecolor=S.SEQ_BLUE[i], label=labs[i]) for i in range(7)]
    handles.append(Patch(facecolor=S.NODATA, edgecolor=S.AXIS, linewidth=0.5, label="データなし"))
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.0, 0.02), fontsize=8.5, handlelength=1.2,
              handleheight=1.0, labelspacing=0.25, borderpad=0.2)
fig.suptitle("図1　出生率・所得・人口密度の色分け世界地図（色が濃いほど値が大きい）", x=0.02, y=0.995, ha="left", fontsize=13.5)
fig.text(0.02, 0.008, "出所: 世界銀行 World Development Indicators（open-numbers ミラー）, Natural Earth。", fontsize=8.5, color=S.INK2)
fig.tight_layout(rect=(0, 0.015, 1, 0.985))
fig.savefig(FIG / "fig1_world_maps.png")
plt.close(fig)


# ------------------------------------------------------------------ 図2 散布図
def label_points(ax, df, xcol, ycol, geos, offsets=None):
    offsets = offsets or {}
    for g in geos:
        r = df[df.geo == g]
        if r.empty:
            continue
        r = r.iloc[0]
        dx, dy = offsets.get(g, (5, 4))
        ax.annotate(JA.get(g, r["name"]), (r[xcol], r[ycol]), xytext=(dx, dy), textcoords="offset points",
                    fontsize=8.5, color=S.INK, ha="left" if dx >= 0 else "right")


fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.6), sharey=True)
ssa = main.world_6region == "sub_saharan_africa"
for ax, xcol, xlabel in [(axes[0], "gdp_pc_ppp", "一人当たりGDP（PPP, 対数目盛）"),
                         (axes[1], "density", "人口密度（人/km², 対数目盛）")]:
    ax.scatter(main.loc[~ssa, xcol], main.loc[~ssa, "tfr"], s=26, color=S.BLUE, edgecolor="white", linewidth=0.6,
               label="その他の地域", zorder=3)
    ax.scatter(main.loc[ssa, xcol], main.loc[ssa, "tfr"], s=26, color=S.ORANGE, edgecolor="white", linewidth=0.6,
               label="サブサハラ・アフリカ", zorder=3)
    ax.set_xscale("log")
    lx = np.log(main[xcol])
    sl, ic, r, p, _ = stats.linregress(lx, main.tfr)
    xs = np.linspace(lx.min(), lx.max(), 50)
    ax.plot(np.exp(xs), ic + sl * xs, color=S.INK2, linewidth=1.4, zorder=2)
    ax.set_xlabel(xlabel)
    ax.text(0.97, 0.95, f"r = {r:+.2f}\nR² = {r*r:.2f}\nn = {len(main)}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color=S.INK)
axes[0].set_ylabel("合計特殊出生率")
axes[0].set_title("所得とは強い負の相関", loc="left")
axes[1].set_title("人口密度とは弱い負の相関", loc="left")
label_points(axes[0], main, "gdp_pc_ppp", "tfr", ["jpn", "kor", "tha", "sgp", "isr", "chn", "ner", "usa", "ago", "ukr", "sau", "kaz"],
             {"kor": (5, -10), "jpn": (-6, -11), "tha": (-6, -3), "chn": (5, -9), "sgp": (-5, 6), "usa": (4, 6), "ukr": (-6, -4)})
label_points(axes[1], main, "density", "tfr", ["jpn", "kor", "tha", "sgp", "isr", "bgd", "aus", "mng", "ner", "rwa", "can", "bdi", "nld", "ind", "fin"],
             {"kor": (5, -9), "jpn": (5, -11), "tha": (-6, -12), "sgp": (-5, 7), "aus": (-4, 7), "can": (-5, -12), "fin": (6, -13),
              "nld": (5, 5), "ind": (6, 5), "mng": (5, 3)})
axes[0].legend(loc="lower left", fontsize=9)
fig.suptitle(f"図2　合計特殊出生率と所得・人口密度（{YEAR}年, 人口100万人以上の152か国）", x=0.02, y=1.0, ha="left", fontsize=13.5)
fig.text(0.02, -0.02, "出所: 世界銀行 WDI。直線は対数値への単回帰。", fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig2_scatter_gdp_density.png")
plt.close(fig)

# ------------------------------------------------------------------ 図3 所得を除いた後の密度の効果（偏回帰プロット）
md_ = smf.ols("ln_density ~ ln_gdp_pc_ppp", main).fit()
main["dens_resid"] = md_.resid
fig, ax = plt.subplots(figsize=(7.4, 5.4))
ax.scatter(main.dens_resid, main.resid_gdp, s=26, color=S.BLUE, edgecolor="white", linewidth=0.6, zorder=3)
sl, ic, r, p, _ = stats.linregress(main.dens_resid, main.resid_gdp)
xs = np.linspace(main.dens_resid.min(), main.dens_resid.max(), 50)
ax.plot(xs, ic + sl * xs, color=S.INK2, linewidth=1.4, zorder=2)
ax.axhline(0, color=S.AXIS, linewidth=0.8)
ax.set_xlabel("所得から予想されるより人口密度が高い →（対数, 所得調整後）")
ax.set_ylabel("所得から予想されるよりTFRが高い →")
ax.text(0.97, 0.95, f"偏相関 r = {r:+.2f}\n傾き = {sl:+.3f}（p = {p:.3f}）", transform=ax.transAxes, ha="right", va="top", fontsize=10.5)
tmp = main.rename(columns={"dens_resid": "x", "resid_gdp": "y"})
label_points(ax, tmp, "x", "y", ["isr", "sgp", "kor", "tha", "chn", "jpn", "bgd", "aus", "mng", "ago", "ukr", "rwa", "kaz", "can", "nga"],
             {"jpn": (5, -10), "kor": (5, -9), "tha": (-6, -3), "chn": (5, -10), "can": (5, -9), "nga": (-6, 5),
              "isr": (6, 4), "mng": (-2, -13), "aus": (2, 7)})
ax.set_title("図3　所得の影響を除くと、人口密度の説明力はわずか", loc="left", fontsize=12.5)
fig.text(0.02, -0.02, "出所: 世界銀行 WDI, 2023年, 152か国。両軸とも一人当たりGDP(対数)に回帰した残差。", fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig3_partial_density.png")
plt.close(fig)

# ------------------------------------------------------------------ 図4 残差の世界地図
bins = [-3, -1.0, -0.6, -0.2, 0.2, 0.6, 1.0, 3]
labs = ["−1.0未満（予測より大幅に低い）", "−1.0〜−0.6", "−0.6〜−0.2", "±0.2以内（ほぼ予測どおり）", "+0.2〜+0.6", "+0.6〜+1.0", "+1.0超（予測より大幅に高い）"]
fig, ax = plt.subplots(figsize=(10.5, 5.2))
cmap = S.div_cmap()
norm = BoundaryNorm(bins, cmap.N)
wm.plot(ax=ax, color="white", edgecolor=S.AXIS, linewidth=0.4)
wm.dropna(subset=["resid"]).plot(ax=ax, column="resid", cmap=cmap, norm=norm, edgecolor="white", linewidth=0.3)
ax.set_axis_off()
handles = [Patch(facecolor=S.DIV[i], label=labs[i]) for i in range(7)] + [Patch(facecolor="white", edgecolor=S.AXIS, linewidth=0.6, label="対象外・データなし（白抜き）")]
ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(-0.02, 0.0), fontsize=8.5, handlelength=1.2, labelspacing=0.25)
ax.set_title("図4　所得と人口密度では説明できない部分（実測TFR − 予測TFR）", loc="left", fontsize=12.5)
fig.text(0.02, 0.0, "出所: 世界銀行 WDI, 2023年。予測は TFR = 11.75 − 0.90·ln(一人当たりGDP) − 0.14·ln(人口密度)。人口100万人未満は対象外。", fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig4_residual_map.png")
plt.close(fig)

# ------------------------------------------------------------------ 図5 高所得国に限ると
rich = main[main.gdp_pc_ppp >= 30000].copy()
fig, ax = plt.subplots(figsize=(8.6, 5.4))
ax.scatter(rich.density, rich.tfr, s=30, color=S.BLUE, edgecolor="white", linewidth=0.6, zorder=3)
ax.set_xscale("log")
r_all = stats.pearsonr(np.log(rich.density), rich.tfr)
rho_all = stats.spearmanr(rich.density, rich.tfr)
ex = rich[~rich.geo.isin(["sgp", "hkg"])]
r_ex = stats.pearsonr(np.log(ex.density), ex.tfr)
ax.axhline(2.1, color=S.AXIS, linewidth=0.8)
ax.text(rich.density.min(), 2.13, "人口置換水準 2.1", fontsize=8.5, color=S.INK2)
ax.set_xlabel("人口密度（人/km², 対数目盛）")
ax.set_ylabel("合計特殊出生率")
ax.text(0.98, 0.80, f"全{len(rich)}か国: r = {r_all[0]:+.2f}（p = {r_all[1]:.2f}）, 順位相関 ρ = {rho_all[0]:+.2f}（p = {rho_all[1]:.2f}）\n"
        f"香港・シンガポールを除く: r = {r_ex[0]:+.2f}（p = {r_ex[1]:.2f}）",
        transform=ax.transAxes, ha="right", va="top", fontsize=9.5)
label_points(ax, rich, "density", "tfr", ["isr", "sgp", "hkg", "kor", "jpn", "aus", "can", "fin", "nld", "kaz", "sau", "usa", "fra", "esp", "ita", "deu", "bhr", "nor"],
             {"jpn": (5, -10), "kor": (5, -4), "can": (5, -10), "fin": (5, -10), "esp": (-6, -10), "ita": (5, -10), "deu": (5, -9),
              "pol": (-6, -9), "rus": (5, 4), "nor": (-6, 5), "nld": (5, 3), "hkg": (-6, -4), "sgp": (-6, 6), "aus": (5, 4), "fra": (-6, 5), "usa": (-6, 5)})
ax.set_title("図5　高所得国（一人当たりGDP 3万ドル以上）では密度と出生率の関係はほぼ消える", loc="left", fontsize=12)
fig.text(0.02, -0.02, "出所: 世界銀行 WDI, 2023年, 人口100万人以上の50か国。", fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig5_rich_countries_density.png")
plt.close(fig)

# ------------------------------------------------------------------ 図6 ASEAN: 実測と予測
asean = ["mmr", "khm", "lao", "phl", "vnm", "idn", "tha", "mys", "sgp"]
a = main.set_index("geo").loc[asean].sort_values("gdp_pc_ppp")
fig, ax = plt.subplots(figsize=(8.2, 4.8))
y = np.arange(len(a))
for yi, (g, r) in zip(y, a.iterrows()):
    ax.plot([r.pred, r.tfr], [yi, yi], color=S.AXIS, linewidth=2, zorder=2, solid_capstyle="round")
ax.scatter(a.pred, y, s=70, facecolor="white", edgecolor=S.INK2, linewidth=1.6, zorder=3, label="所得と密度からの予測値")
ax.scatter(a.tfr, y, s=70, color=S.BLUE, edgecolor="white", linewidth=1.0, zorder=4, label="実測値")
ax.set_yticks(y)
ax.set_yticklabels([f"{JA[g]}（{r.gdp_pc_ppp/1000:.0f}千ドル, {r.density:,.0f}人/km²）" for g, r in a.iterrows()], fontsize=9.5, color=S.INK)
for yi, (g, r) in zip(y, a.iterrows()):
    ax.text(max(r.tfr, r.pred) + 0.08, yi, f"{r.tfr - r.pred:+.2f}", va="center", fontsize=9.5, color=S.INK)
ax.set_xlabel("合計特殊出生率")
ax.set_xlim(-0.4, 4.0)
ax.grid(axis="y", visible=False)
ax.legend(loc="upper right", fontsize=9)
fig.suptitle("図6　東南アジア: タイの出生率は所得・密度の水準から見て突出して低い", x=0.02, y=0.99, ha="left", fontsize=12.5)
fig.text(0.02, -0.05, "出所: 世界銀行 WDI, 2023年。数字は実測−予測。国名の後は一人当たりGDP(PPP)と人口密度。所得の低い順。\n"
         "シンガポールの予測値が負になるのは線形モデルを極端な値に外挿したため（都市国家はモデルの適用範囲外）。", fontsize=8.5, color=S.INK2)
fig.tight_layout()
fig.savefig(FIG / "fig6_asean_actual_vs_predicted.png")
plt.close(fig)
print("figures written:", sorted(p.name for p in FIG.glob("*.png")))
