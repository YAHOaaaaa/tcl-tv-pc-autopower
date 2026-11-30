"""追加検証: (a) 首都・大都市への集中度とTFR, (b) トッドの家族類型とTFR残差

(b) は『第三惑星』(1983) の国単位の分類を粗くコーディングした参考値。
国内の地域差（例: フランス南部・スペイン北部の直系家族）は無視している。
出力: results/extra_checks.json, results/extra_tables.md
"""
import json
import sys
from pathlib import Path

import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RES, build_cross_section

cs = build_cross_section(2023)
d = cs.dropna(subset=["tfr", "gdp_pc_ppp", "density"])
d = d[d["pop"] >= 1e6].copy()
d["largest_city_pct_total"] = d.largest_city_pct_urban * d.urban_pct / 100
m = smf.ols("tfr ~ ln_gdp_pc_ppp + ln_density", d).fit()
d["resid"] = m.resid

res, md = {}, []

# ---- (a) 集中度
labels = {"largest_city_pct_total": "最大都市の人口 / 総人口 (%)",
          "agglo_1m_pct": "100万人超の都市圏人口 / 総人口 (%)",
          "urban_pct": "都市人口比率 (%)"}
md.append("### 表A 大都市への集中度とTFR（所得・密度を統制）\n")
md.append("| 指標 | n | TFRとの単相関 r | 所得+密度モデルに追加したときの係数 | p値 |")
md.append("|---|---:|---:|---:|---:|")
res["concentration"] = {}
for v, lab in labels.items():
    x = d.dropna(subset=[v])
    r = stats.pearsonr(x.tfr, x[v])[0]
    mm = smf.ols(f"tfr ~ ln_gdp_pc_ppp + ln_density + {v}", x).fit(cov_type="HC3")
    res["concentration"][v] = {"n": int(len(x)), "r": round(float(r), 3), "b": round(float(mm.params[v]), 4),
                               "p": round(float(mm.pvalues[v]), 3)}
    md.append(f"| {lab} | {len(x)} | {r:+.2f} | {mm.params[v]:+.4f} | {mm.pvalues[v]:.2f} |")
md.append("")

# ---- (b) トッドの家族類型（粗いコーディング）
todd = {
    "権威主義家族（直系家族）": ["deu", "aut", "che", "swe", "nor", "bel", "cze", "irl", "jpn", "kor", "isr"],
    "絶対核家族": ["gbr", "usa", "aus", "nzl", "can", "nld", "dnk"],
    "平等主義核家族": ["fra", "ita", "esp", "prt", "grc", "rou", "pol", "arg", "bra", "mex", "chl", "col", "per", "ven"],
    "外婚制共同体家族": ["rus", "srb", "svk", "bgr", "hun", "fin", "alb", "chn", "vnm", "cub", "mng"],
    "内婚制共同体家族": ["egy", "sau", "irq", "syr", "jor", "mar", "dza", "tun", "tur", "irn", "afg", "pak", "uzb", "tjk", "tkm", "aze"],
    "アノミー家族": ["mmr", "khm", "lao", "tha", "mys", "idn", "phl", "mdg", "lka"],
}
md.append("### 表B トッドの家族類型別のTFRと残差（粗いコーディングによる参考値）\n")
md.append("| 家族類型 | 国数 | 平均TFR | 残差の平均 | 残差の中央値 | 一人当たりGDP中央値 |")
md.append("|---|---:|---:|---:|---:|---:|")
res["todd"] = {}
rows = []
for k, geos in todd.items():
    x = d[d.geo.isin(geos)]
    res["todd"][k] = {"n": int(len(x)), "tfr_mean": round(float(x.tfr.mean()), 2),
                      "resid_mean": round(float(x.resid.mean()), 2), "resid_median": round(float(x.resid.median()), 2),
                      "gdp_median": round(float(x.gdp_pc_ppp.median())),
                      "countries": {r.geo: {"tfr": round(float(r.tfr), 2), "resid": round(float(r.resid), 2)} for r in x.itertuples()}}
    md.append(f"| {k} | {len(x)} | {x.tfr.mean():.2f} | {x.resid.mean():+.2f} | {x.resid.median():+.2f} | {x.gdp_pc_ppp.median():,.0f} |")
    for r in x.itertuples():
        rows.append({"type": k, "geo": r.geo, "name": r.name, "tfr": r.tfr, "resid": r.resid,
                     "largest_city_pct_total": r.largest_city_pct_total})
md.append("")
pd.DataFrame(rows).round(3).to_csv(RES / "todd_types_residuals.csv", index=False)

stem = d[d.geo.isin(todd["権威主義家族（直系家族）"])]
other_rich = d[(d.gdp_pc_ppp >= 30000) & ~d.geo.isin(todd["権威主義家族（直系家族）"])]
t = stats.ttest_ind(stem.tfr, other_rich.tfr, equal_var=False)
res["stem_vs_other_rich_tfr"] = {"stem_mean": round(float(stem.tfr.mean()), 2), "other_rich_mean": round(float(other_rich.tfr.mean()), 2),
                                 "n_stem": int(len(stem)), "n_other": int(len(other_rich)), "p": round(float(t.pvalue), 3)}

(RES / "extra_checks.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
(RES / "extra_tables.md").write_text("\n".join(md))
print("\n".join(md))
print(json.dumps(res["stem_vs_other_rich_tfr"], ensure_ascii=False))
