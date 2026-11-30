"""国別データによる検証: 合計特殊出生率(TFR) × 一人当たりGDP × 人口密度

入力 : data/raw/ (世界銀行WDI・Gapminder HDI のミラーCSV, Natural Earth 国境)
出力 : data/country_panel_2023.csv, results/world_results.json, results/world_tables.md
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, RES, build_cross_section, load_long

YEAR = 2023
MIN_POP = 1_000_000  # 極小国(都市国家・島嶼)が密度の結果を支配しないよう主分析は人口100万人以上

res = {}
md = []


def corr(df, a, b):
    x = df[[a, b]].dropna()
    r, p = stats.pearsonr(x[a], x[b])
    rho, prho = stats.spearmanr(x[a], x[b])
    return {"n": int(len(x)), "pearson_r": round(r, 3), "p": float(f"{p:.3g}"),
            "spearman_rho": round(rho, 3), "p_rho": float(f"{prho:.3g}")}


cs = build_cross_section(YEAR)
keep = ["geo", "iso3", "name", "world_4region", "world_6region", "income_groups", "tfr", "gdp_pc_ppp",
        "gdp_pc_usd", "density", "density_arable", "density_agri", "hdi", "urban_pct", "pop", "imr",
        "flfp", "largest_city_pct_urban", "agglo_1m_pct", "arable_pct", "agri_pct"]
cs[keep].to_csv(DATA / f"country_panel_{YEAR}.csv", index=False)

full = cs.dropna(subset=["tfr", "gdp_pc_ppp", "density"]).copy()
main = full[full["pop"] >= MIN_POP].copy()
res["n_all"] = int(len(full))
res["n_main"] = int(len(main))

# ---------- 1. 単相関 ----------
labels = {
    "ln_gdp_pc_ppp": "一人当たりGDP (PPP, 対数)",
    "hdi": "人間開発指数 HDI",
    "ln_density": "人口密度 (対数)",
    "ln_density_arable": "耕地あたり人口密度 (対数)",
    "ln_density_agri": "農用地あたり人口密度 (対数)",
    "urban_pct": "都市人口比率",
    "imr": "乳児死亡率",
    "flfp": "女性労働力率",
}
res["correlations_all"] = {v: corr(full, "tfr", v) for v in labels}
res["correlations_main"] = {v: corr(main, "tfr", v) for v in labels}
res["corr_gdp_density"] = corr(main, "ln_gdp_pc_ppp", "ln_density")

md.append(f"### 表1 TFRとの単相関（{YEAR}年）\n")
md.append("| 説明変数 | 全サンプル n | r | ρ | 人口100万人以上 n | r | ρ |")
md.append("|---|---:|---:|---:|---:|---:|---:|")
for v, lab in labels.items():
    a, b = res["correlations_all"][v], res["correlations_main"][v]
    md.append(f"| {lab} | {a['n']} | {a['pearson_r']:+.2f} | {a['spearman_rho']:+.2f} | {b['n']} | {b['pearson_r']:+.2f} | {b['spearman_rho']:+.2f} |")
md.append("")

# ---------- 2. 回帰 ----------
specs = {
    "(1) GDPのみ": "tfr ~ ln_gdp_pc_ppp",
    "(2) 密度のみ": "tfr ~ ln_density",
    "(3) GDP+密度": "tfr ~ ln_gdp_pc_ppp + ln_density",
    "(4) HDI+密度": "tfr ~ hdi + ln_density",
    "(5) GDP+耕地あたり密度": "tfr ~ ln_gdp_pc_ppp + ln_density_arable",
    "(6) GDP+密度+都市化率": "tfr ~ ln_gdp_pc_ppp + ln_density + urban_pct",
    "(7) GDP+密度+乳児死亡率": "tfr ~ ln_gdp_pc_ppp + ln_density + imr",
    "(8) GDP+密度+地域固定効果": "tfr ~ ln_gdp_pc_ppp + ln_density + C(world_6region)",
}
reg = {}
md.append(f"### 表2 TFRの回帰（{YEAR}年・人口100万人以上・頑健標準誤差HC3）\n")
md.append("| モデル | n | GDP(対数)またはHDIの係数 | 密度(対数)の係数 | 密度のp値 | R² |")
md.append("|---|---:|---:|---:|---:|---:|")
for name, f in specs.items():
    d = main.dropna(subset=[c for c in ["hdi", "ln_density_arable", "urban_pct", "imr"] if c in f])
    m = smf.ols(f, d).fit(cov_type="HC3")
    dens_var = "ln_density_arable" if "ln_density_arable" in f else "ln_density"
    dev_var = "hdi" if "hdi" in f else "ln_gdp_pc_ppp"
    row = {"n": int(m.nobs), "r2": round(m.rsquared, 3)}
    for v in (dev_var, dens_var):
        if v in m.params:
            row[v] = {"b": round(float(m.params[v]), 3), "p": float(f"{m.pvalues[v]:.3g}")}
    reg[name] = row
    devs = f"{row[dev_var]['b']:+.2f}" if dev_var in row else "–"
    dens = f"{row[dens_var]['b']:+.3f}" if dens_var in row else "–"
    pd_ = f"{row[dens_var]['p']:.3g}" if dens_var in row else "–"
    md.append(f"| {name} | {row['n']} | {devs} | {dens} | {pd_} | {row['r2']:.3f} |")
md.append("")
res["regressions"] = reg

# 標準化係数（どちらが効いているか）
z = main[["tfr", "ln_gdp_pc_ppp", "ln_density"]].apply(lambda s: (s - s.mean()) / s.std())
mz = smf.ols("tfr ~ ln_gdp_pc_ppp + ln_density", z).fit()
res["standardized_beta"] = {k: round(float(v), 3) for k, v in mz.params.items() if k != "Intercept"}

# 「反比例」の文字どおりの検定: ln TFR = a + b ln GDP + c ln 密度 （反比例なら b = c = -1）
ml = smf.ols("ln_tfr ~ ln_gdp_pc_ppp + ln_density", main).fit(cov_type="HC3")
ci = ml.conf_int()
res["loglog_elasticity"] = {
    v: {"e": round(float(ml.params[v]), 3), "ci95": [round(float(ci.loc[v, 0]), 3), round(float(ci.loc[v, 1]), 3)]}
    for v in ["ln_gdp_pc_ppp", "ln_density"]
}
res["loglog_r2"] = round(ml.rsquared, 3)

# ---------- 3. サブサンプル ----------
subs = {
    "全サンプル(極小国含む)": full,
    "人口100万人以上": main,
    "サブサハラ・アフリカ除く": main[main.world_6region != "sub_saharan_africa"],
    "一人当たりGDP 3万ドル未満": main[main.gdp_pc_ppp < 30000],
    "一人当たりGDP 3万ドル以上": main[main.gdp_pc_ppp >= 30000],
    "3万ドル以上・香港とシンガポール除く": main[(main.gdp_pc_ppp >= 30000) & ~main.geo.isin(["hkg", "sgp"])],
    "TFR 2.1未満の国のみ": main[main.tfr < 2.1],
}
sub = {}
md.append("### 表3 サブサンプル別の相関と回帰\n")
md.append("| サンプル | n | r(TFR, GDP対数) | r(TFR, 密度対数) | ρ(TFR, 密度) | GDP+密度のR² | うちGDPのみのR² | 密度係数(p) |")
md.append("|---|---:|---:|---:|---:|---:|---:|---:|")
for name, d in subs.items():
    c1, c2 = corr(d, "tfr", "ln_gdp_pc_ppp"), corr(d, "tfr", "ln_density")
    m = smf.ols("tfr ~ ln_gdp_pc_ppp + ln_density", d).fit(cov_type="HC3")
    m0 = smf.ols("tfr ~ ln_gdp_pc_ppp", d).fit()
    sub[name] = {"n": int(len(d)), "r_gdp": c1["pearson_r"], "r_dens": c2["pearson_r"], "p_dens": c2["p"],
                 "rho_dens": c2["spearman_rho"], "p_rho_dens": c2["p_rho"], "r2_both": round(m.rsquared, 3),
                 "r2_gdp": round(m0.rsquared, 3), "b_dens": round(float(m.params["ln_density"]), 3),
                 "p_b_dens": float(f"{m.pvalues['ln_density']:.3g}")}
    s = sub[name]
    md.append(f"| {name} | {s['n']} | {s['r_gdp']:+.2f} | {s['r_dens']:+.2f} | {s['rho_dens']:+.2f} | {s['r2_both']:.3f} | {s['r2_gdp']:.3f} | {s['b_dens']:+.3f} ({s['p_b_dens']:.2g}) |")
md.append("")
res["subsamples"] = sub

# ---------- 4. GDP三分位 × 密度三分位 ----------
t = main.copy()
t["gdp_t"] = pd.qcut(t.gdp_pc_ppp, 3, labels=["低所得1/3", "中所得1/3", "高所得1/3"])
t["dens_t"] = pd.qcut(t.density, 3, labels=["低密度1/3", "中密度1/3", "高密度1/3"])
pv = t.pivot_table(index="gdp_t", columns="dens_t", values="tfr", aggfunc=["mean", "count"], observed=True)
res["tercile_mean_tfr"] = {str(i): {str(c): round(float(pv["mean"].loc[i, c]), 2) for c in pv["mean"].columns} for i in pv["mean"].index}
res["tercile_n"] = {str(i): {str(c): int(pv["count"].loc[i, c]) for c in pv["count"].columns} for i in pv["count"].index}
md.append("### 表4 所得三分位×人口密度三分位の平均TFR（カッコ内は国数）\n")
md.append("| | 低密度1/3 | 中密度1/3 | 高密度1/3 |")
md.append("|---|---:|---:|---:|")
for i in pv["mean"].index:
    md.append(f"| {i} | " + " | ".join(f"{pv['mean'].loc[i, c]:.2f} ({int(pv['count'].loc[i, c])})" for c in pv["mean"].columns) + " |")
md.append("")

# ---------- 5. 残差（GDP+密度モデルで説明できない部分） ----------
m = smf.ols("tfr ~ ln_gdp_pc_ppp + ln_density", main).fit()
main["pred"] = m.fittedvalues
main["resid"] = m.resid
m_g = smf.ols("tfr ~ ln_gdp_pc_ppp", main).fit()
main["pred_gdp"] = m_g.fittedvalues
main["resid_gdp"] = m_g.resid
res["model_main"] = {"intercept": round(float(m.params["Intercept"]), 3),
                     "b_ln_gdp": round(float(m.params["ln_gdp_pc_ppp"]), 3),
                     "b_ln_density": round(float(m.params["ln_density"]), 3),
                     "r2": round(m.rsquared, 3), "rmse": round(float(np.sqrt(m.mse_resid)), 3)}
main[["geo", "iso3", "name", "world_6region", "tfr", "gdp_pc_ppp", "density", "hdi", "pred", "resid",
      "pred_gdp", "resid_gdp"]].sort_values("resid").to_csv(DATA / "country_residuals_2023.csv", index=False)

focus = ["tha", "vnm", "mys", "idn", "phl", "mmr", "khm", "lao", "sgp", "jpn", "kor", "chn", "deu", "ita",
         "esp", "fra", "gbr", "usa", "swe", "fin", "isr", "aus", "can"]
ja = {"tha": "タイ", "vnm": "ベトナム", "mys": "マレーシア", "idn": "インドネシア", "phl": "フィリピン",
      "mmr": "ミャンマー", "khm": "カンボジア", "lao": "ラオス", "sgp": "シンガポール", "jpn": "日本",
      "kor": "韓国", "chn": "中国", "deu": "ドイツ", "ita": "イタリア", "esp": "スペイン", "fra": "フランス",
      "gbr": "英国", "usa": "米国", "swe": "スウェーデン", "fin": "フィンランド", "isr": "イスラエル",
      "aus": "オーストラリア", "can": "カナダ"}
fz = main.set_index("geo").loc[[g for g in focus if g in set(main.geo)]]
md.append("### 表5 主要国の実測TFRとモデル予測値（GDP+密度モデル）\n")
md.append("| 国 | 一人当たりGDP (PPP$) | 人口密度 (人/km²) | 実測TFR | 予測TFR | 残差 |")
md.append("|---|---:|---:|---:|---:|---:|")
res["focus"] = {}
for g, r in fz.iterrows():
    md.append(f"| {ja[g]} | {r.gdp_pc_ppp:,.0f} | {r.density:,.0f} | {r.tfr:.2f} | {r.pred:.2f} | {r.resid:+.2f} |")
    res["focus"][g] = {"tfr": round(float(r.tfr), 2), "pred": round(float(r.pred), 2), "resid": round(float(r.resid), 2),
                       "gdp_pc_ppp": round(float(r.gdp_pc_ppp)), "density": round(float(r.density), 1)}
md.append("")
rank = main.sort_values("resid").reset_index(drop=True)
res["thailand_resid_rank_from_bottom"] = int(rank.index[rank.geo == "tha"][0]) + 1
res["most_negative_resid"] = rank.head(12)[["name", "tfr", "pred", "resid"]].round(2).to_dict("records")
res["most_positive_resid"] = rank.tail(12)[["name", "tfr", "pred", "resid"]].round(2).to_dict("records")

# ---------- 6. 時系列（国内変化）----------
long = load_long()
p = long[(long.year >= 1990) & (long.year <= YEAR)].dropna(subset=["tfr", "gdp_pc_ppp", "density"]).copy()
p = p[p.geo.isin(main.geo)]
p["ln_gdp"] = np.log(p.gdp_pc_ppp)
p["ln_dens"] = np.log(p.density)
grp = p.geo.astype("category").cat.codes
fe = smf.ols("tfr ~ ln_gdp + ln_dens + C(geo) + C(year)", p).fit(cov_type="cluster", cov_kwds={"groups": grp})
res["panel_twfe"] = {"n_obs": int(fe.nobs), "n_countries": int(p.geo.nunique()),
                     "b_ln_gdp": round(float(fe.params["ln_gdp"]), 3), "p_ln_gdp": float(f"{fe.pvalues['ln_gdp']:.3g}"),
                     "b_ln_dens": round(float(fe.params["ln_dens"]), 3), "p_ln_dens": float(f"{fe.pvalues['ln_dens']:.3g}")}
a = p[p.year == 1990].set_index("geo")
b = p[p.year == YEAR].set_index("geo")
dd = pd.DataFrame({"d_tfr": b.tfr - a.tfr, "d_gdp": b.ln_gdp - a.ln_gdp, "d_dens": b.ln_dens - a.ln_dens,
                   "tfr0": a.tfr}).dropna()
ld1 = smf.ols("d_tfr ~ d_gdp + d_dens", dd).fit(cov_type="HC3")
ld2 = smf.ols("d_tfr ~ d_gdp + d_dens + tfr0", dd).fit(cov_type="HC3")
res["long_diff_1990_2023"] = {
    "n": int(len(dd)),
    "corr_d_dens_tfr0": round(float(dd.d_dens.corr(dd.tfr0)), 3),
    "without_initial_tfr": {"b_d_dens": round(float(ld1.params["d_dens"]), 3), "p": float(f"{ld1.pvalues['d_dens']:.3g}"),
                            "b_d_gdp": round(float(ld1.params["d_gdp"]), 3), "p_gdp": float(f"{ld1.pvalues['d_gdp']:.3g}"),
                            "r2": round(ld1.rsquared, 3)},
    "with_initial_tfr": {"b_d_dens": round(float(ld2.params["d_dens"]), 3), "p": float(f"{ld2.pvalues['d_dens']:.3g}"),
                         "b_d_gdp": round(float(ld2.params["d_gdp"]), 3), "p_gdp": float(f"{ld2.pvalues['d_gdp']:.3g}"),
                         "b_tfr0": round(float(ld2.params["tfr0"]), 3), "r2": round(ld2.rsquared, 3)},
}
dd.reset_index().to_csv(DATA / "country_long_diff_1990_2023.csv", index=False)

# ---------- 7. 首都・最大都市への集中度（WDI） ----------
conc = cs[cs.geo.isin(["tha", "jpn", "kor", "mys", "vnm", "idn", "phl", "khm", "mmr", "deu", "fra", "gbr"])][
    ["geo", "name", "urban_pct", "largest_city_pct_urban", "agglo_1m_pct"]].copy()
conc["largest_city_pct_total"] = conc.largest_city_pct_urban * conc.urban_pct / 100
res["concentration_wdi"] = conc.round(1).to_dict("records")

(RES / "world_results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
(RES / "world_tables.md").write_text("\n".join(md))
print("\n".join(md))
print(json.dumps({k: res[k] for k in ["n_all", "n_main", "standardized_beta", "loglog_elasticity", "model_main",
                                      "panel_twfe", "long_diff_1990_2023", "thailand_resid_rank_from_bottom",
                                      "corr_gdp_density", "concentration_wdi"]}, ensure_ascii=False, indent=1))
