"""共通ユーティリティ: データ読み込みと国別パネルの構築"""
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
DATA = ROOT / "data"
FIG = ROOT / "figures"
RES = ROOT / "results"
for p in (FIG, RES):
    p.mkdir(exist_ok=True)

WDI = {
    "tfr": "sp_dyn_tfrt_in",            # 合計特殊出生率
    "gdp_pc_ppp": "ny_gdp_pcap_pp_kd",  # 一人当たりGDP (PPP, 2021年国際ドル実質)
    "gdp_pc_usd": "ny_gdp_pcap_cd",     # 一人当たりGDP (名目USD)
    "density": "en_pop_dnst",           # 人口密度 (人/km2, 陸地面積)
    "urban_pct": "sp_urb_totl_in_zs",   # 都市人口比率 (%)
    "pop": "sp_pop_totl",               # 総人口
    "arable_pct": "ag_lnd_arbl_zs",     # 耕地面積 (陸地の%)
    "agri_pct": "ag_lnd_agri_zs",       # 農用地面積 (陸地の%)
    "land_km2": "ag_lnd_totl_k2",       # 陸地面積
    "imr": "sp_dyn_imrt_in",            # 乳児死亡率
    "flfp": "sl_tlf_cact_fe_zs",        # 女性労働力率 (15歳以上)
    "largest_city_pct_urban": "en_urb_lcty_ur_zs",  # 最大都市人口 / 都市人口 (%)
    "agglo_1m_pct": "en_urb_mcty_tl_zs",            # 100万人超都市圏人口 / 総人口 (%)
}


def load_wdi(name: str) -> pd.DataFrame:
    code = WDI[name]
    d = pd.read_csv(RAW / f"wdi_{code}.csv")
    d.columns = ["geo", "year", name]
    return d


def load_long() -> pd.DataFrame:
    """全指標を geo-year で結合したロング形式パネル"""
    out = None
    for name in WDI:
        d = load_wdi(name)
        out = d if out is None else out.merge(d, on=["geo", "year"], how="outer")
    hdi = pd.read_csv(RAW / "gapminder_hdi.csv")
    hdi.columns = ["geo", "year", "hdi"]
    out = out.merge(hdi, on=["geo", "year"], how="left")
    ent = pd.read_csv(RAW / "ddf_entities_geo_country.csv")[
        ["country", "name", "world_4region", "world_6region", "income_groups", "un_state", "iso3166_1_alpha3"]
    ].rename(columns={"country": "geo", "iso3166_1_alpha3": "iso3"})
    out = out.merge(ent, on="geo", how="left")
    return out


def build_cross_section(year: int = 2023) -> pd.DataFrame:
    """指定年の国別クロスセクション。耕地・農用地など欠測は直近値で補完"""
    long = load_long().sort_values(["geo", "year"])
    fill_cols = ["arable_pct", "agri_pct", "land_km2", "flfp", "imr", "hdi",
                 "largest_city_pct_urban", "agglo_1m_pct", "gdp_pc_ppp", "density"]
    long[fill_cols] = long.groupby("geo")[fill_cols].ffill(limit=5)
    cs = long[long.year == year].copy()
    # 可住地の代理指標: 耕地あたり・農用地あたり人口密度
    cs["density_arable"] = cs["density"] / (cs["arable_pct"] / 100)
    cs["density_agri"] = cs["density"] / (cs["agri_pct"] / 100)
    for c in ["gdp_pc_ppp", "density", "density_arable", "density_agri", "pop"]:
        cs["ln_" + c] = np.log(cs[c].where(cs[c] > 0))
    cs["ln_tfr"] = np.log(cs["tfr"])
    return cs.reset_index(drop=True)
