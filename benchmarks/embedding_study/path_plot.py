"""Rebuild the study figures from the CSV summaries using non-interactive Matplotlib."""

import argparse
import csv
from pathlib import Path
import os

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import matplotlib

matplotlib.use("Agg")
from matplotlib import font_manager as fm
from matplotlib import pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
INK = "#1b3444"
NEUTRAL = "#617381"
GRAY = "#e2e9ed"
TEAL = "#057a76"
ORANGE = "#c65025"
VIOLET = "#7352a4"
BLUE = "#2467a0"
GOLD = "#a06d00"
NAMES = {
    "native": "通常連結",
    "closed": "全閉",
    "lower-06": "下6",
    "lower-13": "下13",
    "upper-06": "上6",
    "upper-13": "上13",
    "open": "全開",
    "parent-06": "同じ親・下6",
    "parent-13": "同じ親・下13",
    "balanced-06": "他パスを抑制・下6",
    "parent-24": "同じ親・全24",
}
SERIES = [
    ("closed", "o", NEUTRAL),
    ("lower-06", "^", ORANGE),
    ("upper-06", "s", BLUE),
    ("open", "D", VIOLET),
    ("parent-13", "P", TEAL),
]


def configure(font):
    if font:
        fm.fontManager.addfont(font)
        family = fm.FontProperties(fname=font).get_name()
    else:
        family = next(
            (
                f
                for f in ("Meiryo", "Yu Gothic", "Noto Sans CJK JP", "Hiragino Sans")
                if f in {font.name for font in fm.fontManager.ttflist}
            ),
            None,
        )
    if not family:
        raise ValueError("Use --font with a Japanese TrueType font")
    plt.rcParams.update(
        {
            "font.family": family,
            "text.color": INK,
            "axes.labelcolor": INK,
            "axes.titlelocation": "left",
            "axes.titlepad": 12,
            "axes.titlesize": 12.3,
            "axes.labelsize": 10,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.spines.left": False,
            "axes.edgecolor": GRAY,
            "xtick.color": NEUTRAL,
            "ytick.color": NEUTRAL,
            "xtick.major.size": 0,
            "ytick.major.size": 0,
            "xtick.major.pad": 7,
            "axes.axisbelow": True,
            "axes.unicode_minus": False,
            "font.size": 11,
            "legend.frameon": False,
            "grid.color": GRAY,
            "grid.linewidth": 0.7,
            "savefig.facecolor": "white",
            "figure.facecolor": "white",
        }
    )


def read(folder, stem):
    with (folder / (stem + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def select(rows, **kwargs):
    return [r for r in rows if all(r.get(k) == str(v) for k, v in kwargs.items())]


def header(fig, title, subtitle):
    fig.text(0.035, 0.962, title, va="top", fontsize=16.2, weight="bold")
    fig.text(
        0.035, 0.962 - 0.42 / fig.get_figheight(), subtitle, va="top", fontsize=10.6, color=NEUTRAL
    )


def save(fig, path, note):
    fig.text(0.035, 0.035, note, va="bottom", fontsize=9.3, color=NEUTRAL)
    fig.savefig(path, dpi=155)
    plt.close(fig)


def lines_legend(fig, lines, y=0.148):
    fig.legend(
        handles=lines,
        loc="center",
        bbox_to_anchor=(0.5, y),
        ncol=len(lines),
        fontsize=10,
        columnspacing=1.8,
    )


def heat(ax, mat, xlab, ylab, vmax, title, fmt="d"):
    cmap = LinearSegmentedColormap.from_list("ink", ["#f1f5f7", "#a7d8ce", TEAL])
    ax.imshow(mat, cmap=cmap, vmin=0, vmax=vmax, aspect="auto", interpolation="nearest")
    ax.set_xticks(range(len(xlab)), xlab, fontsize=10)
    ax.set_yticks(range(len(ylab)), ylab, fontsize=10)
    ax.tick_params(axis="x", pad=8)
    ax.tick_params(axis="y", pad=8)
    ax.spines["bottom"].set_visible(False)
    ax.set_title(title)
    for (i, j), val in np.ndenumerate(mat):
        rgb = np.array(cmap(float(val) / vmax)[:3])
        linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
        luminance = linear @ np.array([0.2126, 0.7152, 0.0722])
        label = format(int(val), fmt) if fmt == "d" else format(val, fmt)
        ax.text(
            j,
            i,
            label,
            ha="center",
            va="center",
            fontsize=11,
            color="white" if luminance < 0.179 else ("#02131a" if luminance < 0.32 else INK),
        )


def scale_plot(main, out):
    rows = read(main, "structure")
    fig, axes = plt.subplots(1, 3, figsize=(12.7, 5.65))
    fig.subplots_adjust(left=0.067, right=0.977, bottom=0.28, top=0.735, wspace=0.245)
    header(
        fig,
        "集合が大きくなるほど、2件だけの交換は見えにくくなる",
        "合成パス3配置の中央値　｜　集合ベクトルのL2距離、対数目盛　｜　パスごとに平均・正規化",
    )
    sizes = [4, 10, 25, 50, 100]
    methods = [("native", "x", INK), *SERIES]
    for ax, metric, title in zip(
        axes,
        ["pair_l2", "rotate_l2", "inside_l2"],
        ["ファイル名を2件だけ交換", "全ファイル名を循環移動", "各パスでディレクトリの上下を交換"],
        strict=True,
    ):
        for method, marker, color in methods:
            values = []
            for n in sizes:
                group = select(
                    rows, method=method, pool="native" if method == "native" else "path", n=n
                )
                scores = [float(x[metric]) for x in group if x["case"].startswith("tree")]
                values.append(max(1e-7, float(np.median(scores))) if len(scores) == 3 else np.nan)
            ax.plot(
                range(5),
                values,
                label=NAMES[method],
                ls="--" if method == "native" else "-",
                lw=1.7,
                color=color,
                marker=marker,
                ms=5,
            )
        ax.set_yscale("log")
        ax.set_ylim(2.5e-5, 0.75)
        ticks = [1e-4, 0.001, 0.01, 0.1]
        ax.set_yticks(ticks, ["0.0001", "0.001", "0.01", "0.1"], fontsize=9)
        ax.set_xticks(range(5), [str(n) for n in sizes])
        ax.grid(axis="y")
        ax.axhline(1e-4, ls=":", lw=1.4, color=NEUTRAL)
        ax.set_xlabel("パス数")
        ax.set_title(title, fontsize=11)
    lines_legend(fig, axes[0].get_lines()[:-1], 0.129)
    save(
        fig,
        out / "scale.png",
        "点線は数値許容差 0.0001。通常連結は入力順にも反応するため、そこから得た距離をそのまま優劣と見なさない。",
    )


def depth_plot(main, out):
    panel = select(read(main, "panel"), pool="path")
    if len(panel) != 48:
        return
    fig, axes = plt.subplots(2, 2, figsize=(12.0, 8))
    fig.subplots_adjust(left=0.085, right=0.973, top=0.81, bottom=0.202, hspace=0.45, wspace=0.215)
    header(
        fig,
        "開く層の数が同じでも、開く場所で結果が変わる",
        "全48条件の小規模検査　｜　語義は jaguar・bass・palm、所属と語順は各3対　｜　折れ線は隣接する測定点を結ぶ",
    )
    methods = [("lower", "下から開く", ORANGE, "o"), ("upper", "上から開く", BLUE, "s")]
    for ax, key, title in zip(
        axes.flat,
        ("pair_l2", "global_mean_margin", "binding_separation", "roles_separation"),
        (
            "10本中2本のファイル名交換　L2",
            "5本中の対象語　両文脈の平均正解差",
            "ファイルの所属の反転　L2の中央値",
            "動作主と対象の交換　L2の中央値",
        ),
        strict=True,
    ):
        for prefix, label, color, marker in methods:
            data = sorted(
                [
                    r
                    for r in panel
                    if r["method"].startswith(prefix) or r["method"] in ("closed", "open")
                ],
                key=lambda r: int(r["m"]),
            )
            ax.plot(
                [int(r["m"]) for r in data],
                [float(r[key]) for r in data],
                label=label,
                color=color,
                marker=marker,
                lw=1.8,
                ms=3.8,
                markerfacecolor="white" if prefix == "upper" else color,
            )
        ax.set_xticks([0, 6, 12, 18, 24], ["0（全閉）", "6", "12", "18", "24（全開）"], fontsize=9.5)
        ax.set_xlim(-0.65, 24.65)
        ax.grid()
        if key != "global_mean_margin":
            ax.set_ylim(bottom=0)
        else:
            ax.axhline(0, color=NEUTRAL, lw=0.9)
        ax.set_title(title)
    lines_legend(fig, axes.flat[0].get_lines(), 0.115)
    save(
        fig,
        out / "depth.png",
        "横軸は開いた層数。距離が正でも、意味の合う言い換えを選べるとは限らない。語義の正解差は正解側と誤答側のコサインの差。",
    )


def sense_plot(main, out, one=None):
    scores = read(main, "senses-summary")
    methods = [m for m in NAMES if len(select(scores, method=m)) == 4]
    order = [("global", 5), ("global", 100), ("crossed", 10), ("crossed", 100)]
    mat = np.array(
        [
            [int(select(scores, method=method, suite=scope, n=n)[0]["both"]) for scope, n in order]
            for method in methods
        ]
    )
    fig, axes = plt.subplots(1, 2, figsize=(12.8, 6.85), gridspec_kw={"width_ratios": [1, 1.22]})
    fig.subplots_adjust(left=0.163, right=0.974, top=0.78, bottom=0.236, wspace=0.27)
    header(
        fig,
        "対象語の語義を、両方の文脈で選べたか",
        "左は12語中の正解数。右は手がかりを交換したときの、同一語の層ごとの距離。",
    )
    heat(
        axes[0],
        mat,
        ["5本", "100本", "10本", "100本"],
        [NAMES[m] for m in methods],
        12,
        "語彙を変える　　　　赤・青間で交換",
    )
    layers = read(main, "layers")
    ax = axes[1]
    for method, marker, color in [
        ("lower-06", "o", ORANGE),
        ("upper-06", "s", BLUE),
        ("parent-06", "^", TEAL),
        ("parent-13", "D", VIOLET),
    ]:
        data = select(layers, method=method, n=100, suite="crossed", case="jaguar")
        if not data:
            continue
        ax.plot(
            [int(r["layer"]) for r in data],
            [max(float(r["target_l2"]), 1e-7) for r in data],
            label=NAMES[method],
            color=color,
            marker=marker,
            markersize=3.5,
            linewidth=1.65,
        )
    ax.set_yscale("log")
    ax.set_ylim(6e-8, 2.1)
    ax.set_xlim(0.5, 24.5)
    ax.set_yticks([1e-7, 1e-5, 0.001, 0.1, 1], ["≤ 1e-7", "1e-5", "0.001", "0.1", "1"])
    ax.set_xticks([1, 6, 12, 18, 24])
    ax.set_xlabel("処理を終えた層")
    ax.set_title("jaguar.txt　赤・青間の交換、100本　L2")
    ax.grid()
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=2, fontsize=9.1)
    note = "赤・青間で交換する条件では、語の総数と仮想位置も同じ。"
    if one and (one / "sense-summary.csv").is_file():
        item = select(read(one, "sense-summary"), n=100, variant="base")[0]
        note += f"  追試で同じ親の全24層を開くと100本で {item['both']}/12 語。"
    save(fig, out / "senses.png", note)


def relation_plot(rel, out):
    rows = read(rel, "robust")
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 4.8))
    fig.subplots_adjust(left=0.12, right=0.97, top=0.714, bottom=0.225, wspace=0.16)
    header(
        fig,
        "ファイルの所属を言い換えから復元できた対数",
        "各列12対　｜　すべての深度と乱数種で両方向とも正解した対を数えた　｜　Embedding MCP の独立ベクトル",
    )
    names = ["開発用・英語", "新規・英語", "日本語"]
    labels = ["完全パスの平均", "対応だけ", "内容と対応"]
    for i, (layout, title) in enumerate(
        [("only", "2本だけ"), ("separate", "別の枝に98本追加"), ("crowded", "同じ枝に98本追加")]
    ):
        ax = axes[i]
        values = np.array(
            [
                [
                    int(select(rows, layout=layout, split=s, method=m)[0]["all_depths_and_seeds"])
                    for s in ("original", "english", "japanese")
                ]
                for m in ("path_mean", "association", "combined")
            ]
        )
        heat(ax, values, names, labels if i == 0 else [""] * 3, 12, title)
    save(
        fig,
        out / "relations.png",
        "完全パスの平均と対応だけは各768次元。内容と対応を等重みで結合すると1536次元。最初の英語12対を使って追加方式を設計した。",
    )


def transfer_plot(folder, out):
    data = read(folder, "unknown-query")
    entries = [
        ("path_mean", "raw", "完全パスの平均"),
        ("association", "raw", "対応・補正なし"),
        ("association", "index", "候補だけで補正"),
        ("association", "prior16", "別の16件で補正"),
        ("association", "prior128", "別の128件で補正"),
        ("uncompressed", "raw", "外積・圧縮なし"),
    ]
    backends = list(dict.fromkeys(r["backend"] for r in data))
    fig, axes = plt.subplots(1, 2, figsize=(12.8, 6.1))
    fig.subplots_adjust(left=0.191, right=0.974, top=0.757, bottom=0.253, wspace=0.14)
    header(
        fig,
        "候補が少なくても、1対だけ違う誤答は難しい",
        "100本に含まれる英語12対と日本語12対　｜　元の集合から言い換えを検索　｜　背景52本が共通の256問",
    )
    for i, (field, title) in enumerate(
        [("top1", "256択　ランダムに選んだ所属"), ("near_top1", "25択　24個すべてが1対違い")]
    ):
        ax = axes[i]
        for j, (tag, color, marker, label) in enumerate(
            [("mcp", TEAL, "o", "Embedding MCP"), ("local", ORANGE, "s", "ローカル FP32")]
        ):
            if tag not in backends:
                continue
            for k, (method, norm, name) in enumerate(entries):
                values = [
                    int(r[field])
                    for r in select(
                        data,
                        backend=tag,
                        background="same",
                        method=method,
                        center=norm,
                        direction="original_to_alias",
                    )
                ]
                y = k + (-0.13 if j == 0 else 0.13)
                ax.plot(
                    [min(values), max(values)],
                    [y, y],
                    lw=2.4,
                    c=color,
                    alpha=0.76,
                    solid_capstyle="round",
                )
                ax.scatter(
                    values[0],
                    y,
                    c=color,
                    marker=marker,
                    s=35,
                    label=label if k == 0 else None,
                    zorder=4,
                )
                side = -1 if max(values) > 210 else 1
                position = min(values) - 10 if side < 0 else max(values) + 10
                ax.text(
                    position,
                    y,
                    str(values[0]),
                    fontsize=9,
                    va="center",
                    ha="right" if side < 0 else "left",
                    color=color,
                )
        ax.set_yticks(range(len(entries)), [e[-1] if i == 0 else "" for e in entries])
        ax.set_xlim(-7, 270)
        ax.set_ylim(len(entries) - 0.5, -0.5)
        ax.set_xticks([0, 64, 128, 192, 256])
        ax.grid(axis="x")
        ax.set_xlabel("1位正解数（256問中）")
        ax.set_title(title)
    lines_legend(fig, axes[0].get_legend_handles_labels()[0], 0.115)
    save(
        fig,
        out / "retrieval.png",
        "点は最初のシード、横線は3シードの範囲。対応は768次元、圧縮しない外積は589,824次元。補正には各側で平均を引いて再正規化する。",
    )


def lexical_plot(folder, out):
    data = read(folder, "minimal-edits")
    backends = [t for t in ("mcp", "local") if select(data, backend=t)]
    fig, axes = plt.subplots(1, 2, figsize=(12.9, 6.8))
    fig.subplots_adjust(left=0.185, right=0.969, top=0.795, bottom=0.235, wspace=0.17)
    header(
        fig,
        "言い換えの前後で、成分間の違いが逆向きになる例がある",
        "英語の新規12対　｜　方向は元の表記と別表記の差ベクトルのコサイン　｜　正解数は1対だけを変えた誤答との比較",
    )
    labels = []
    for tag, color, marker, offset, lab in [
        ("mcp", TEAL, "o", -0.135, "Embedding MCP"),
        ("local", ORANGE, "s", 0.135, "ローカル FP32"),
    ]:
        if tag not in backends:
            continue
        rows = select(
            data,
            backend=tag,
            method="uncompressed",
            direction="original_to_alias",
            center="prior128",
            split="english",
        )
        labels = [" / ".join(r["directories"].split(" / ")[:2]) for r in rows]
        for ax, key in zip(axes, ["directory_delta_cos", "wins"], strict=True):
            values = [float(r[key]) for r in rows]
            ax.scatter(
                values,
                np.arange(len(rows)) + offset,
                color=color,
                marker=marker,
                label=lab,
                s=30,
                zorder=4,
            )
    for i, ax in enumerate(axes):
        ax.set_yticks(range(12), labels if i == 0 else [""] * 12, fontsize=10)
        ax.set_ylim(11.6, -0.6)
        ax.grid()
        ax.axhspan(6.56, 7.44, color="#fcdfcf", alpha=0.55, zorder=1)
    axes[0].set_title("ディレクトリ名の対比と別表記の一致")
    axes[0].set_xlim(-0.45, 1.04)
    axes[0].axvline(0, color=NEUTRAL, lw=1.1)
    axes[1].set_title("当該1対を反転した候補との2択　正解数")
    axes[1].set_xlim(-7, 264)
    axes[1].set_xticks([0, 64, 128, 192, 256])
    lines_legend(fig, axes[0].get_legend_handles_labels()[0], 0.123)
    save(
        fig,
        out / "lexical.png",
        "同じ語彙で向きを変えた256問。圧縮なしの外積と事前の128件による補正を用いた。色帯は frozen / fresh と iced / unfrozen の対応。",
    )


def joint_plot(folder, out):
    data = read(folder, "summary")
    variants = [
        ("path_mean", "パスの平均"),
        ("association", "単独成分の対応"),
        ("combined", "単独成分＋内容"),
        ("context_association", "文脈つきの対応"),
        ("context_combined", "文脈つき＋内容"),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 5.3))
    fig.subplots_adjust(left=0.179, right=0.976, top=0.74, bottom=0.217, wspace=0.15)
    header(
        fig,
        "100本にある二つの違いを、同じ1回の推論から読む",
        "各言語12例 × 4通り × 2方向 ＝ 96問　｜　誤答は手がかりの交換、所属の交換、その両方　｜　最初の乱数種",
    )
    for i, (split, title) in enumerate(
        [
            ("english", "英語の所属と英語の語義手がかり"),
            ("japanese", "日本語の所属と英語の語義手がかり"),
        ]
    ):
        values = np.array(
            [
                [
                    int(select(data, split=split, method=method, seed=12021)[0][field])
                    for field in ("context_win", "binding_win", "four")
                ]
                for method, _ in variants
            ]
        )
        heat(
            axes[i],
            values,
            ["手がかり2択", "所属2択", "全体4択"],
            [s if not i else "" for _, s in variants],
            96,
            title,
        )
    save(
        fig,
        out / "joint.png",
        "2択は一方だけが違う誤答との比較。4択では3種類の誤答すべてに勝つ必要がある。対象語の部分ベクトルの採点とは区別する。",
    )


def sibling_plot(folder, out):
    rows = read(folder, "comparison")
    fig, axes = plt.subplots(2, 2, figsize=(11.8, 7.35))
    fig.subplots_adjust(left=0.072, right=0.967, bottom=0.205, top=0.79, wspace=0.135, hspace=0.48)
    header(
        fig,
        "同じ親だけを参照したとき、どの深さから語義を選べるか",
        "12語 × 2文脈、各5本　｜　上段は補正なし、下段は手がかりを置き換えた追試と語別の対照",
    )
    for ax, (kind, field, title) in zip(
        axes.flat,
        [
            ("raw", "original_shift", "元の手がかりに沿って動いた語数"),
            ("raw", "original", "元の両文脈で正しい語義を選んだ語数"),
            ("raw", "alias", "別の両文脈で正しい語義を選んだ語数"),
            ("closed", "alias", "全閉の値で補正後、別の両文脈で正解"),
        ],
        strict=True,
    ):
        for edge, color, marker, label in (
            ("lower", ORANGE, "o", "下から開く"),
            ("upper", BLUE, "s", "上から開く"),
        ):
            group = sorted(
                [
                    x
                    for x in select(rows, offset=kind)
                    if x["edge"] == edge or x["method"] in ("open", "closed")
                ],
                key=lambda r: int(r["m"]),
            )
            if len(group) != 25:
                raise ValueError("Incomplete sibling curves")
            ax.plot(
                range(25),
                [int(r[field]) for r in group],
                color=color,
                marker=marker,
                markersize=4.2,
                markerfacecolor="white" if edge == "upper" else color,
                linewidth=1.7,
                label=label,
            )
        ax.set_ylim(-0.55, 12.55)
        ax.set_yticks([0, 3, 6, 9, 12])
        ax.set_xticks([0, 6, 12, 18, 24], ["0（全閉）", "6", "12", "18", "24（全開）"], fontsize=9.5)
        ax.set_xlim(-0.65, 24.65)
        ax.set_title(title, fontsize=11.8)
        ax.grid()
    lines_legend(fig, axes[0, 0].get_lines(), 0.116)
    save(
        fig,
        out / "siblings.png",
        "横軸は開いた層数。左上は二つの文脈での相対的な変化を測る。他の3図はどちらの文脈でも正しい語義が勝つことを求める。",
    )


def triple_plot(folder, out):
    rows = read(folder, "robust")
    fig, axes = plt.subplots(1, 2, figsize=(11.9, 5.45))
    fig.subplots_adjust(left=0.179, right=0.977, bottom=0.205, top=0.735, wspace=0.13)
    header(
        fig,
        "任意の2位置の組が同数でも、三つ組の違いを見分けられるか",
        "英語12組と日本語12組　｜　3つの乱数種を使う方式は、すべてで成功した組だけを数えた",
    )
    methods = [
        ("phrases", "列全体の平均"),
        ("pairs", "全3対の合成"),
        ("triple", "三項・768次元"),
        ("combined", "列と三項の結合"),
        ("exact", "三項・非圧縮"),
    ]
    for i, (metric, title) in enumerate(
        [
            ("all_seeds_distinct", "三つ組の入れ替えを検出"),
            ("all_four", "両方向・両表記で言い換えも正解"),
        ]
    ):
        matrix = np.array(
            [
                [
                    int(select(rows, method=k, layout=g)[0][metric])
                    for g in ("only", "grid", "one_change", "mixed")
                ]
                for k, _ in methods
            ]
        )
        heat(
            axes[i],
            matrix,
            ["4列", "直積", "1列変更", "混在"],
            [t if i == 0 else "" for _, t in methods],
            24,
            title,
        )
    save(
        fig,
        out / "triples.png",
        "直積は背景96列を規則的に足した100列。1列変更はその背景の1か所を編集。混在は英日24組が同じ100列の中に含まれる。",
    )


def word_bias_plot(folder, out):
    """Display the same two scores for each word before and after one fixed offset."""
    data = read(folder, "thresholds")
    raw = sorted(
        select(data, method="upper-14", offset="raw"), key=lambda r: float(r["singleton"]), reverse=True
    )
    if len(raw) != 24:
        raise ValueError("Expected 24 transfer targets")
    fig, axes = plt.subplots(1, 2, figsize=(11.6, 9.7))
    fig.subplots_adjust(left=0.108, right=0.966, bottom=0.157, top=0.835, wspace=0.26)
    header(
        fig,
        "単独のときの偏りを引くと、二つの文脈を分けられるか",
        "新しい24語 × 100パス　｜　同じ親の上14層を開放。語ごとの2点を同じ量だけ平行移動する。",
    )
    pos = np.arange(len(raw))
    lines = []
    for j, (ax, offset, label, lim) in enumerate(
        zip(axes, ("raw", "single"), ("そのまま", "単独の差を引く"), (0.24, 0.095), strict=True)
    ):
        observations = [select(data, method="upper-14", offset=offset, word=r["word"])[0] for r in raw]
        a = np.array([float(r["a_margin"]) for r in observations])
        b = np.array([-float(r["b_margin"]) for r in observations])
        hits = np.array([int(r["both"]) for r in observations])
        if not np.array_equal((a > 1e-5) & (b < -1e-5), hits) or np.max(np.abs([a, b])) > lim:
            raise ValueError("Incorrect word labels or chart limits")
        for y, correct in zip(pos, hits, strict=True):
            if correct:
                ax.axhspan(y - 0.45, y + 0.45, color="#e7f4ee", zorder=0)
        ax.set_axisbelow(True)
        ax.grid(axis="x", linewidth=0.65)
        ax.hlines(pos - 0.5, -lim, lim, color=GRAY, linewidth=0.5, zorder=1)
        ax.axvline(0, color=INK, lw=1.08, zorder=2)
        ax.hlines(pos, b, a, color=NEUTRAL, linewidth=1.5, zorder=2)
        one = ax.scatter(a, pos, marker="o", s=36, color=TEAL, zorder=4, label="語義Aの手がかり")
        two = ax.scatter(b, pos, marker="^", s=39, color=ORANGE, zorder=4, label="語義Bの手がかり")
        if j == 0:
            lines = [one, two]
        ax.set_yticks(pos, [r["word"] for r in raw], fontsize=10)
        ax.set_xticks([-0.2, -0.1, 0, 0.1, 0.2] if j == 0 else [-0.08, -0.04, 0, 0.04, 0.08])
        ax.set_xlim(-lim, lim)
        ax.set_ylim(len(raw) - 0.43, -0.57)
        ax.set_title(f"{label}　 両側正解 {hits.sum()} / 24語")
        ax.set_xlabel("Bを選択　　　判定基準からの差　　　Aを選択", labelpad=8)
    lines_legend(fig, lines, 0.081)
    save(
        fig,
        out / "transfer.png",
        "三角が0の左、丸が0の右なら両方正解（淡い緑の行）。右図は横軸を拡大。補正によって同じ語の2点間の数値差は変わらない。",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--font", type=Path)
    for key in ("main", "relation", "retrieval", "joint", "one", "siblings", "triples", "transfer"):
        parser.add_argument("--" + key, type=Path, help="Folder containing the summary CSV files")
    args = parser.parse_args()
    configure(args.font)
    args.dest.mkdir(parents=True, exist_ok=True)
    if args.main:
        scale_plot(args.main, args.dest)
        depth_plot(args.main, args.dest)
        sense_plot(args.main, args.dest, args.one)
    if args.relation:
        relation_plot(args.relation, args.dest)
    if args.retrieval:
        transfer_plot(args.retrieval, args.dest)
        lexical_plot(args.retrieval, args.dest)
    if args.joint:
        joint_plot(args.joint, args.dest)
    if args.siblings:
        sibling_plot(args.siblings, args.dest)
    if args.triples:
        triple_plot(args.triples, args.dest)
    if args.transfer:
        word_bias_plot(args.transfer, args.dest)


if __name__ == "__main__":
    main()
