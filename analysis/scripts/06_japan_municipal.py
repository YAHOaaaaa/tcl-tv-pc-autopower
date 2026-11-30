"""日本の市区町村データによるトカイナカ仮説の検証

入力:
  data/raw/estat/hyo2_h30r04.xlsx          厚労省 人口動態保健所・市区町村別統計 第2表（2018–2022年, ベイズ推定TFR）
  data/raw/estat/sugata2026_{A,B,C,H}*.xls 総務省 統計でみる市区町村のすがた2026 基礎データ
  data/japan_municipal_distance.csv        05_japan_distance.py の出力（三大都市中心からの距離）
出力:
  data/japan_municipal_panel.csv, data/japan_prefecture_panel.csv
  results/japan_results.json, results/japan_tables.md
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd
import statsmodels.formula.api as smf
import xlrd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, RAW, RES

EST = RAW / "estat"
BAND_LABELS = ["0–10km", "10–20km", "20–30km", "30–50km", "50–100km", "100–150km", "150–200km", "200–300km", "300km以上"]

# ---------------------------------------------------------------- 1. TFR表の読み込み
ws = openpyxl.load_workbook(EST / "hyo2_h30r04.xlsx", read_only=True, data_only=True).worksheets[0]
rows = []
for i, row in enumerate(ws.iter_rows(values_only=True)):
    if i < 9 or row[0] is None:
        continue
    lab = str(row[0]).replace("　", "").strip()
    m = re.match(r"^(\d{2,5})(.*)$", lab)
    if lab.startswith("全国"):
        rows.append(("00", "全国", "national", row[1]))
    elif m:
        level = {2: "pref", 4: "hc", 5: "muni"}.get(len(m.group(1)))
        rows.append((m.group(1), m.group(2).strip(), level, row[1]))
tfr = pd.DataFrame(rows, columns=["code", "name", "level", "tfr"])
tfr["tfr"] = pd.to_numeric(tfr["tfr"], errors="coerce")
NATIONAL = float(tfr.loc[tfr.level == "national", "tfr"].iloc[0])


# ---------------------------------------------------------------- 2. 市区町村のすがた
def read_sugata(fname, cols):
    s = xlrd.open_workbook(EST / fname).sheet_by_index(0)
    codes = s.row_values(7)
    idx = {c: codes.index(c) for c in cols}
    out = []
    for r in range(10, s.nrows):
        v = s.row_values(r)
        code = str(v[7]).strip()
        if not re.fullmatch(r"\d{2}|\d{5}", code):
            continue
        rec = {"code": code}
        for c, j in idx.items():
            rec[c] = pd.to_numeric(v[j], errors="coerce")
        out.append(rec)
    return pd.DataFrame(out)


a = read_sugata("sugata2026_A_population.xls", ["A1101", "A1801", "A9101"])
b = read_sugata("sugata2026_B_environment.xls", ["B1101", "B1103"])
c = read_sugata("sugata2026_C_economy.xls", ["C120110", "C120120"])
h = read_sugata("sugata2026_H_housing.xls", ["H1101", "H1310", "H2130"])
sg = a.merge(b, on="code", how="outer").merge(c, on="code", how="outer").merge(h, on="code", how="outer")
sg = sg.rename(columns={"A1101": "pop", "A1801": "did_pop", "A9101": "marriages", "B1101": "area_km2",
                        "B1103": "habitable_km2", "C120110": "taxable_income_myen", "C120120": "taxpayers",
                        "H1101": "dwellings", "H1310": "owned", "H2130": "floor_m2"})
sg["income_per_taxpayer"] = sg.taxable_income_myen / sg.taxpayers * 100  # 万円
sg["density_habitable"] = sg["pop"] / sg.habitable_km2
sg["density_total"] = sg["pop"] / sg.area_km2
sg["did_share"] = sg.did_pop / sg["pop"]
sg["own_rate"] = sg.owned / sg.dwellings

# ---------------------------------------------------------------- 3. 市区町村パネル
muni = tfr[tfr.level == "muni"].merge(sg, on="code", how="left")
dist = pd.read_csv(DATA / "japan_municipal_distance.csv", dtype={"code5": str})
muni = muni.merge(dist.rename(columns={"code5": "code"})[["code", "lat", "lng", "nearest_core", "dist_nearest_km", "band"]],
                  on="code", how="left")
muni["pref_code"] = muni.code.str[:2]

# 政令市・特別区部は「区」を分析単位とし、市全体（区部全体）の行は除く。区に無い所得は親の市の値で補う
parents = sorted(set(c for c in muni.code if any((muni.code > c) & (muni.code < str(int(c) + 30).zfill(5)) & muni.name.str.contains("区"))
                     and (c.endswith("00") or c.endswith("30") or c.endswith("40") or c.endswith("50"))))
parent_of = {}
for p in parents:
    for c2 in muni.code[(muni.code > p) & (muni.code < str(int(p) + 30).zfill(5))]:
        if c2 not in parents:
            parent_of[c2] = p
inc = muni.set_index("code").income_per_taxpayer
muni["income_src"] = "own"
for ward, p in parent_of.items():
    if pd.isna(inc.get(ward)):
        muni.loc[muni.code == ward, "income_per_taxpayer"] = inc.get(p)
        muni.loc[muni.code == ward, "income_src"] = "parent_city"
muni["is_parent_total"] = muni.code.isin(parents)
units = muni[~muni.is_parent_total & muni.tfr.notna() & muni.dist_nearest_km.notna() & muni["pop"].notna()].copy()
units["band"] = pd.Categorical(units.band, BAND_LABELS, ordered=True)
for v in ["density_habitable", "income_per_taxpayer", "dist_nearest_km"]:
    units["ln_" + v] = np.log(units[v])
units.to_csv(DATA / "japan_municipal_panel.csv", index=False)

res = {"national_tfr_2018_2022": NATIONAL, "n_units": int(len(units)), "n_parent_totals_dropped": int(len(parents)),
       "n_missing_join": int((~muni.is_parent_total & muni.tfr.notna() & (muni.dist_nearest_km.isna() | muni["pop"].isna())).sum())}
md = []


def wmean(d, v="tfr", w="pop"):
    x = d.dropna(subset=[v, w])
    return float(np.average(x[v], weights=x[w])) if len(x) else np.nan


# ---------------------------------------------------------------- 4. 距離帯別の集計
def band_table(d):
    g = d.groupby("band", observed=True)
    t = pd.DataFrame({"n": g.size(), "pop_万人": g["pop"].sum() / 1e4, "tfr_単純平均": g.tfr.mean(),
                      "tfr_人口加重": g.apply(wmean, include_groups=False), "tfr_中央値": g.tfr.median(),
                      "可住地人口密度_中央値": g.density_habitable.median(),
                      "納税者1人当たり課税所得_万円_加重": g.apply(lambda x: wmean(x, "income_per_taxpayer", "taxpayers") if x.taxpayers.notna().any() else wmean(x, "income_per_taxpayer"), include_groups=False),
                      "延べ面積_m2_中央値": g.floor_m2.median()})
    return t


all_t = band_table(units)
res["bands_all"] = json.loads(all_t.round(3).to_json(orient="index", force_ascii=False))
md.append(f"### 表J1 三大都市（東京・大阪・名古屋）の最寄り中心からの距離帯別TFR（2018–2022年, 全国値 {NATIONAL:.2f}）\n")
md.append("| 距離帯 | 市区町村数 | 人口(万人) | TFR 人口加重平均 | TFR 単純平均 | TFR 中央値 | 可住地人口密度 中央値(人/km²) | 納税者1人当たり課税所得(万円) | 1住宅当たり延べ面積 中央値(㎡) |")
md.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
for bnd, r in all_t.iterrows():
    md.append(f"| {bnd} | {int(r.n)} | {r['pop_万人']:,.0f} | {r['tfr_人口加重']:.3f} | {r['tfr_単純平均']:.3f} | {r['tfr_中央値']:.2f} | {r['可住地人口密度_中央値']:,.0f} | {r['納税者1人当たり課税所得_万円_加重']:.0f} | {r['延べ面積_m2_中央値']:.0f} |")
md.append("")

res["bands_by_core"] = {}
md.append("### 表J2 都市圏別・距離帯別のTFR（人口加重平均, カッコ内は市区町村数）\n")
md.append("| 距離帯 | 東京から | 大阪から | 名古屋から |")
md.append("|---|---:|---:|---:|")
core_tabs = {}
for core in ["東京", "大阪", "名古屋"]:
    t = band_table(units[units.nearest_core == core])
    core_tabs[core] = t
    res["bands_by_core"][core] = json.loads(t[["n", "tfr_人口加重", "tfr_単純平均"]].round(3).to_json(orient="index", force_ascii=False))
for bnd in BAND_LABELS:
    cells = []
    for core in ["東京", "大阪", "名古屋"]:
        t = core_tabs[core]
        cells.append(f"{t.loc[bnd, 'tfr_人口加重']:.3f} ({int(t.loc[bnd, 'n'])})" if bnd in t.index else "–")
    md.append(f"| {bnd} | " + " | ".join(cells) + " |")
md.append("")

# 50–100km帯と他の帯の比較（市区町村を単位とするウェルチのt検定）
tok = units[units.band == "50–100km"]
cmp_ = {}
for lab, other in {"0–50km": units[units.dist_nearest_km < 50], "100–300km": units[(units.dist_nearest_km >= 100) & (units.dist_nearest_km < 300)],
                   "300km以上": units[units.dist_nearest_km >= 300]}.items():
    t = stats.ttest_ind(tok.tfr, other.tfr, equal_var=False)
    cmp_[lab] = {"n": int(len(other)), "mean_unweighted": round(float(other.tfr.mean()), 3), "mean_weighted": round(wmean(other), 3),
                 "diff_vs_50_100_unweighted": round(float(tok.tfr.mean() - other.tfr.mean()), 3), "p": float(f"{t.pvalue:.3g}")}
res["tokainaka_vs_others"] = {"50–100km": {"n": int(len(tok)), "mean_unweighted": round(float(tok.tfr.mean()), 3), "mean_weighted": round(wmean(tok), 3)}, **cmp_}

# ---------------------------------------------------------------- 5. 上位・下位の所在
top = units.sort_values("tfr", ascending=False)
n_top = 100
res["top100_by_band"] = top.head(n_top).band.value_counts().reindex(BAND_LABELS, fill_value=0).to_dict()
res["bottom100_by_band"] = top.tail(n_top).band.value_counts().reindex(BAND_LABELS, fill_value=0).to_dict()
res["all_by_band"] = units.band.value_counts().reindex(BAND_LABELS, fill_value=0).to_dict()
res["top10"] = top.head(10)[["code", "name", "tfr", "dist_nearest_km"]].round(2).to_dict("records")
res["bottom10"] = top.tail(10)[["code", "name", "tfr", "dist_nearest_km"]].round(2).to_dict("records")
best_tok = tok.sort_values("tfr", ascending=False).head(10)
res["top10_in_50_100km"] = best_tok[["code", "name", "tfr", "nearest_core", "dist_nearest_km"]].round(2).to_dict("records")
md.append("### 表J3 TFR上位100・下位100市区町村の距離帯分布\n")
md.append("| 距離帯 | 全市区町村に占める割合 | 上位100に占める数 | 下位100に占める数 |")
md.append("|---|---:|---:|---:|")
for bnd in BAND_LABELS:
    md.append(f"| {bnd} | {res['all_by_band'][bnd] / len(units) * 100:.1f}% | {res['top100_by_band'][bnd]} | {res['bottom100_by_band'][bnd]} |")
md.append("")

# ---------------------------------------------------------------- 6. 可住地人口密度・所得・住宅面積との関係
cor = {}
for v, lab in [("ln_density_habitable", "可住地人口密度(対数)"), ("ln_income_per_taxpayer", "納税者1人当たり課税所得(対数)"),
               ("floor_m2", "1住宅当たり延べ面積"), ("own_rate", "持ち家率"), ("did_share", "人口集中地区人口比率"),
               ("ln_dist_nearest_km", "三大都市中心からの距離(対数)")]:
    x = units.dropna(subset=[v, "tfr"])
    x = x[np.isfinite(x[v])]
    r, p = stats.pearsonr(x.tfr, x[v])
    rho, _ = stats.spearmanr(x.tfr, x[v])
    # 都道府県内の関係（都道府県平均を引いた偏相関）
    xd = x.assign(t=x.tfr - x.groupby("pref_code").tfr.transform("mean"), u=x[v] - x.groupby("pref_code")[v].transform("mean"))
    rw, pw = stats.pearsonr(xd.t, xd.u)
    cor[v] = {"label": lab, "n": int(len(x)), "r": round(float(r), 3), "rho": round(float(rho), 3), "r_within_pref": round(float(rw), 3)}
res["municipal_correlations"] = cor
md.append("### 表J4 市区町村別TFRとの相関（2018–2022年）\n")
md.append("| 変数 | n | 相関 r | 順位相関 ρ | 同一都道府県内の相関 r |")
md.append("|---|---:|---:|---:|---:|")
for v, cdict in cor.items():
    md.append(f"| {cdict['label']} | {cdict['n']} | {cdict['r']:+.2f} | {cdict['rho']:+.2f} | {cdict['r_within_pref']:+.2f} |")
md.append("")

reg = units.dropna(subset=["ln_density_habitable", "ln_income_per_taxpayer", "floor_m2"]).copy()
reg = reg[np.isfinite(reg.ln_density_habitable)]
reg["band_c"] = reg.band.astype(str)
models = {
    "(1) 密度のみ": "tfr ~ ln_density_habitable",
    "(2) 密度+所得": "tfr ~ ln_density_habitable + ln_income_per_taxpayer",
    "(3) 密度+所得+延べ面積": "tfr ~ ln_density_habitable + ln_income_per_taxpayer + floor_m2",
    "(4) (3)+都道府県固定効果": "tfr ~ ln_density_habitable + ln_income_per_taxpayer + floor_m2 + C(pref_code)",
}
res["municipal_regressions"] = {}
md.append("### 表J5 市区町村別TFRの回帰（頑健標準誤差HC3）\n")
md.append("| モデル | n | 可住地人口密度(対数) | 課税所得(対数) | 延べ面積(10㎡あたり) | R² |")
md.append("|---|---:|---:|---:|---:|---:|")
for name, f in models.items():
    m = smf.ols(f, reg).fit(cov_type="HC3")
    row = {"n": int(m.nobs), "r2": round(m.rsquared, 3)}
    cells = []
    for v in ["ln_density_habitable", "ln_income_per_taxpayer", "floor_m2"]:
        if v in m.params:
            row[v] = {"b": round(float(m.params[v]), 4), "p": float(f"{m.pvalues[v]:.3g}")}
            bb = m.params[v] * (10 if v == "floor_m2" else 1)
            star = "***" if m.pvalues[v] < 0.001 else "**" if m.pvalues[v] < 0.01 else "*" if m.pvalues[v] < 0.05 else ""
            cells.append(f"{bb:+.3f}{star}")
        else:
            cells.append("–")
    res["municipal_regressions"][name] = row
    md.append(f"| {name} | {row['n']} | " + " | ".join(cells) + f" | {row['r2']:.3f} |")
md.append("\n（* p<0.05, ** p<0.01, *** p<0.001）\n")

# 距離帯ダミー（密度・所得・延べ面積を統制、基準=50–100km帯）
mb = smf.ols("tfr ~ C(band_c, Treatment(reference='50–100km')) + ln_density_habitable + ln_income_per_taxpayer + floor_m2", reg).fit(cov_type="HC3")
mb0 = smf.ols("tfr ~ C(band_c, Treatment(reference='50–100km'))", reg).fit(cov_type="HC3")
res["band_dummies"] = {}
md.append("### 表J6 50–100km帯を基準とした各距離帯のTFR差（市区町村単位の回帰）\n")
md.append("| 距離帯 | 単純な差 | p値 | 密度・所得・延べ面積を統制した差 | p値 |")
md.append("|---|---:|---:|---:|---:|")
for bnd in BAND_LABELS:
    if bnd == "50–100km":
        md.append(f"| {bnd}（基準） | 0 | – | 0 | – |")
        continue
    k = f"C(band_c, Treatment(reference='50–100km'))[T.{bnd}]"
    res["band_dummies"][bnd] = {"raw": round(float(mb0.params[k]), 3), "p_raw": float(f"{mb0.pvalues[k]:.3g}"),
                                "adj": round(float(mb.params[k]), 3), "p_adj": float(f"{mb.pvalues[k]:.3g}")}
    md.append(f"| {bnd} | {mb0.params[k]:+.3f} | {mb0.pvalues[k]:.3g} | {mb.params[k]:+.3f} | {mb.pvalues[k]:.3g} |")
md.append("")

# ---------------------------------------------------------------- 7. 都道府県パネル
pref = tfr[tfr.level == "pref"].merge(sg, on="code", how="left")
pref["ln_density_habitable"] = np.log(pref.density_habitable)
pref["ln_income"] = np.log(pref.income_per_taxpayer)
# 都道府県の「距離」: 人口加重平均した市区町村の最寄り中心からの距離
pd_ = units.groupby("pref_code").apply(lambda x: np.average(x.dist_nearest_km, weights=x["pop"]), include_groups=False)
pref["dist_km_popweighted"] = pref.code.map(pd_)
pref = pref.sort_values("tfr", ascending=False).reset_index(drop=True)
pref["rank"] = pref.tfr.rank(ascending=False, method="min").astype(int)
pref.to_csv(DATA / "japan_prefecture_panel.csv", index=False)
pc = {}
for v, lab in [("ln_density_habitable", "可住地人口密度(対数)"), ("ln_income", "納税者1人当たり課税所得(対数)"), ("floor_m2", "1住宅当たり延べ面積"),
               ("dist_km_popweighted", "三大都市中心からの距離(人口加重)")]:
    r, p = stats.pearsonr(pref.tfr, pref[v])
    rho, pr = stats.spearmanr(pref.tfr, pref[v])
    pc[v] = {"label": lab, "r": round(float(r), 3), "p": float(f"{p:.3g}"), "rho": round(float(rho), 3)}
res["prefecture_correlations"] = pc
mp = smf.ols("tfr ~ ln_density_habitable + ln_income", pref).fit(cov_type="HC3")
res["prefecture_regression"] = {"b_density": round(float(mp.params["ln_density_habitable"]), 3), "p_density": float(f"{mp.pvalues['ln_density_habitable']:.3g}"),
                                "b_income": round(float(mp.params["ln_income"]), 3), "p_income": float(f"{mp.pvalues['ln_income']:.3g}"), "r2": round(mp.rsquared, 3)}
pref["resid"] = mp.resid
res["prefecture_table"] = pref[["code", "name", "tfr", "rank", "density_habitable", "income_per_taxpayer", "floor_m2", "dist_km_popweighted", "resid"]].round(2).to_dict("records")
md.append("### 表J7 都道府県別TFR（2018–2022年ベイズ推定値）と可住地人口密度・所得・距離\n")
md.append("| 順位 | 都道府県 | TFR | 可住地人口密度(人/km²) | 納税者1人当たり課税所得(万円) | 延べ面積(㎡) | 三大都市中心からの距離(km, 人口加重) | 密度+所得モデルの残差 |")
md.append("|---:|---|---:|---:|---:|---:|---:|---:|")
for r in pref.itertuples():
    md.append(f"| {r.rank} | {r.name} | {r.tfr:.2f} | {r.density_habitable:,.0f} | {r.income_per_taxpayer:.0f} | {r.floor_m2:.0f} | {r.dist_km_popweighted:,.0f} | {r.resid:+.2f} |")
md.append("")
md.append("### 表J8 都道府県別TFRとの相関（47都道府県）\n")
md.append("| 変数 | r | p値 | ρ |")
md.append("|---|---:|---:|---:|")
for v, cdict in pc.items():
    md.append(f"| {cdict['label']} | {cdict['r']:+.2f} | {cdict['p']:.3g} | {cdict['rho']:+.2f} |")
md.append("")

(RES / "japan_results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
(RES / "japan_tables.md").write_text("\n".join(md))
print("\n".join(md))
for k in ["national_tfr_2018_2022", "n_units", "n_parent_totals_dropped", "n_missing_join", "tokainaka_vs_others", "top10", "bottom10",
          "top10_in_50_100km", "prefecture_regression"]:
    print(k, json.dumps(res[k], ensure_ascii=False))
