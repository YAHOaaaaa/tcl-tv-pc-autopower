"""図の共通スタイル（単色の順序スケール・発散スケール、控えめな罫線）"""
import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap

INK = "#191919"
INK2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
BLUE = "#257de0"     # 系列1
ORANGE = "#f47230"   # 系列2
AQUA = "#00b894"     # 系列3
NEUTRAL = "#b9b9b9"  # 強調しない点
NODATA = "#f3f3f3"

# 順序スケール（青 1色, 明→暗）
SEQ_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
# 発散スケール（青↔赤, 中央は無彩色）
DIV = ["#1757ac", "#519ced", "#b6d5f8", "#e1e1e1", "#f6b9b9", "#ec6a6b", "#b92c2d"]


def setup():
    mpl.rcParams.update({
        "font.family": "IPAGothic",
        "font.size": 10,
        "axes.edgecolor": AXIS,
        "axes.labelcolor": INK2,
        "axes.titlecolor": INK,
        "axes.titlesize": 12,
        "axes.titleweight": "normal",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "axes.axisbelow": True,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
        "text.color": INK,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "savefig.dpi": 200,
        "savefig.bbox": "tight",
        "legend.frameon": False,
        "axes.unicode_minus": False,
    })


def seq_cmap(n=7):
    return ListedColormap(SEQ_BLUE[:n])


def div_cmap():
    return ListedColormap(DIV)
