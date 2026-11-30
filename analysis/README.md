# 分析コードとデータ

「合計特殊出生率は一人当たりGDPと人口密度に反比例する」等の主張を検証するための再現用コード一式。
論文本体は [`../reports/出生率とGDPと人口密度の仮説検証.md`](../reports/出生率とGDPと人口密度の仮説検証.md)。

## 構成

| パス | 内容 |
|---|---|
| `scripts/common.py` | データ読み込み・国別パネル構築 |
| `scripts/style.py` | 図の共通スタイル |
| `scripts/01_world_analysis.py` | 国別の相関・回帰・残差・時系列分析（表1〜5） |
| `scripts/02_world_figures.py` | 図1〜6（色分け世界地図・散布図・残差地図など） |
| `scripts/03_extra_checks.py` | 大都市集中度・トッドの家族類型の追加検証 |
| `scripts/04_capital_region_figure.py` | 図7（バンコク・東京・ソウルの人口/GDPシェア） |
| `scripts/05_japan_distance.py` | 全国の市区町村について東京駅・大阪駅・名古屋駅からの直線距離と距離帯を計算 |
| `scripts/06_japan_municipal.py` | 市区町村別TFRの距離帯別集計・相関・回帰（表J1〜J8、トカイナカ仮説の検証） |
| `scripts/07_japan_figures.py` | 図8（距離帯別TFR）・図9（都道府県別TFRと可住地人口密度） |
| `data/raw/` | 元データ（下記）をそのまま保存したもの |
| `data/country_panel_2023.csv` | 2023年の国別データ（分析用に整形） |
| `data/country_residuals_2023.csv` | 所得+密度モデルの予測値と残差 |
| `data/japan_municipal_panel.csv` | 1,880市区町村のTFR・距離・可住地人口密度・課税所得・延べ面積 |
| `data/japan_prefecture_panel.csv` | 47都道府県の同様のデータ |
| `results/` | 数値結果（JSON, Markdown表） |
| `figures/` | 図（PNG） |

## 再現手順

```bash
pip install pandas numpy scipy statsmodels matplotlib geopandas openpyxl xlrd
python analysis/scripts/01_world_analysis.py
python analysis/scripts/02_world_figures.py
python analysis/scripts/03_extra_checks.py
python analysis/scripts/04_capital_region_figure.py
python analysis/scripts/05_japan_distance.py
python analysis/scripts/06_japan_municipal.py
python analysis/scripts/07_japan_figures.py
```

図の日本語表示には IPA ゴシック（`fonts-ipafont-gothic`）を使用している。

## データの出所

| ファイル | 出所 | ライセンス |
|---|---|---|
| `data/raw/wdi_*.csv` | 世界銀行 World Development Indicators。[open-numbers/ddf--open_numbers--world_development_indicators](https://github.com/open-numbers/ddf--open_numbers--world_development_indicators) のミラーから2026年11月30日に取得 | CC BY 4.0 |
| `data/raw/gapminder_hdi.csv` | 人間開発指数（UNDP Human Development Report 由来）。[open-numbers/ddf--gapminder--systema_globalis](https://github.com/open-numbers/ddf--gapminder--systema_globalis) | CC BY 4.0 |
| `data/raw/ddf_entities_geo_country.csv` | 国コード・地域区分（同上） | CC BY 4.0 |
| `data/raw/ne_110m_admin_0_countries.geojson` | [Natural Earth](https://www.naturalearthdata.com/) 1:110m 国境 | パブリックドメイン |
| `data/raw/localgovjp-utf8.csv` | 全国自治体の役所所在地座標 [code4fukui/localgovjp](https://github.com/code4fukui/localgovjp) | CC0 |
| `data/raw/estat/hyo2_h30r04.xlsx` | 厚生労働省「平成30年～令和4年 人口動態保健所・市区町村別統計」第2表（市区町村別合計特殊出生率, ベイズ推定値）。[e-Stat statInfId=000040174881](https://www.e-stat.go.jp/stat-search/files?stat_infid=000040174881) から2026年11月30日に取得 | 政府統計の利用規約（出典明示で利用可, CC BY 4.0 互換） |
| `data/raw/estat/sugata2026_*.xls` | 総務省統計局「統計でみる市区町村のすがた2026」基礎データ A 人口・世帯 / B 自然環境 / C 経済基盤 / H 居住。[e-Stat](https://www.e-stat.go.jp/stat-search/files?page=1&layout=datalist&lid=000001484933) から同日取得 | 同上 |
| `data/capital_region_shares.csv` | 各国統計（NESDC, 総務省, 内閣府, 韓国統計庁）から手入力。出所は同ファイルと調査ノート参照 | – |

WDI の指標コード: 合計特殊出生率 `SP.DYN.TFRT.IN`、一人当たりGDP（PPP・2021年国際ドル）`NY.GDP.PCAP.PP.KD`、人口密度 `EN.POP.DNST`、
都市人口比率 `SP.URB.TOTL.IN.ZS`、耕地面積比率 `AG.LND.ARBL.ZS`、農用地面積比率 `AG.LND.AGRI.ZS`、乳児死亡率 `SP.DYN.IMRT.IN`、
女性労働力率 `SL.TLF.CACT.FE.ZS`、最大都市人口比率 `EN.URB.LCTY.UR.ZS`、100万人超都市圏人口比率 `EN.URB.MCTY.TL.ZS`。
