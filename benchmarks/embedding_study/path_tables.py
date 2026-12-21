"""Build the numerical appendix from public run tables. No inference, plotting, or network."""

import argparse
import csv
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
RUNS = {
    "primary": "period-012-paths-20261221",
    "relations": "period-012-component-binding-20261221",
    "one": "period-012-association-one-pass-20261221",
    "search": "period-012-path-retrieval-20261221",
    "joint": "period-012-joint-paths-20261221",
    "readout": "period-012-set-readout-20261221",
    "triples": "period-012-sequence-triples-20261221",
    "siblings": "period-012-sibling-depth-20261221",
    "transfer": "period-012-sense-transfer-20261221",
}
METHODS = {
    "native": "通常連結",
    "closed": "全閉",
    "lower-06": "下6",
    "lower-13": "下13",
    "upper-06": "上6",
    "upper-13": "上13",
    "open": "全開",
    "parent-06": "親内・下6",
    "parent-13": "親内・下13",
    "balanced-06": "抑制・下6",
}
REPRESENTATIONS = {
    "path_mean": "パス平均",
    "association": "単独成分の対応",
    "combined": "単独成分＋内容",
    "context_association": "文脈つきの対応",
    "context_combined": "文脈つき＋内容",
    "uncompressed": "非圧縮外積",
}
SPLITS = {"original": "開発用英語", "english": "新規英語", "japanese": "日本語"}
LAYOUTS = {"only": "2本", "separate": "別の枝", "crowded": "同じ枝"}


def csv_data(key, name):
    with (ROOT / "runs" / RUNS[key] / "summaries" / (name + ".csv")).open(
        encoding="utf-8-sig", newline=""
    ) as f:
        return list(csv.DictReader(f))


def filt(rows, **kw):
    return [r for r in rows if all(r[k] == str(v) for k, v in kw.items())]


def match(rows, **kw):
    values = filt(rows, **kw)
    if len(values) != 1:
        raise ValueError(f"{kw} yielded {len(values)} matches")
    return values[0]


def number(n):
    n = float(n)
    if n == 0:
        return "0"
    return f"{n:.2e}" if abs(n) < 1e-4 else f"{n:.6f}"


def typical(rows, key):
    return number(median(float(r[key]) for r in rows))


def span(rows, key):
    values = [int(r[key]) for r in rows]
    return (
        str(values[0]) if min(values) == max(values) else f"{values[0]} ({min(values)}–{max(values)})"
    )


def table(lines, fields, rows):
    if not rows or any(len(row) != len(fields) for row in rows):
        raise ValueError("Invalid report table")
    lines.append("")
    for row in [fields, ["---"] + ["---:"] * (len(fields) - 1), *rows]:
        lines.append("| " + " | ".join(map(str, row)) + " |")
    lines.append("")


def geometry(lines):
    data = csv_data("primary", "structure")
    lines.extend(
        [
            "## 100パスの構造",
            "",
            "数値はL2。合成3配置では各配置の測定値の中央値を取った。外順は1配置の8順列の全組合せの最大値。2件と20件、全件は末尾のファイル名を循環移動した。内部は成分2番目と3番目を交換した。通常連結以外はパス別に等重みを与えた。",
        ]
    )
    rows = []
    for m, label in METHODS.items():
        pool = "native" if m == "native" else "path"
        part = filt(data, method=m, n=100, pool=pool)
        trees = [r for r in part if r["case"].startswith("tree")]
        rows.append(
            [
                label,
                *(
                    typical(trees, k)
                    for k in (
                        "outer_max",
                        "pair_l2",
                        "fifth_l2",
                        "rotate_l2",
                        "inside_l2",
                        "rename_l2",
                        "remove_l2",
                    )
                ),
            ]
        )
    edits = ["条件", "外順", "2件", "20件", "全件", "内部", "改名", "削除"]
    table(lines, edits, rows)
    lines.extend(
        [
            "### 実在名の100パス",
            "",
            "Transformers の実在する50個のディレクトリから、設定名と実装名を2本ずつ取った。深さは同じでも名前のトークン数は異なり、末尾の交換で仮想位置付きトークンの個数も変化する。編集後は架空の木である。",
        ]
    )
    rows = []
    for m, label in METHODS.items():
        item = match(data, method=m, n=100, case="package", pool="native" if m == "native" else "path")
        rows.append(
            [
                label,
                *[
                    number(item[k])
                    for k in (
                        "outer_max",
                        "pair_l2",
                        "fifth_l2",
                        "rotate_l2",
                        "inside_l2",
                        "rename_l2",
                        "remove_l2",
                    )
                ],
            ]
        )
    table(lines, edits, rows)
    lines.extend(
        [
            "### プーリングと通常の埋め込み",
            "",
            "基準の合成100本（tree0）。同じモデル出力から得たパス別平均と全トークン平均の2件交換差を比較する。右側の比較はパス別平均で行う。通し位置平均は通常連結8順列の算術平均を単位化したもの。",
        ]
    )
    rows = []
    for m, label in METHODS.items():
        part = filt(data, method=m, n=100, case="tree0")
        a = match(part, pool="path" if m != "native" else "native")
        token = number(match(part, pool="tokens")["pair_l2"]) if m != "native" else "—"
        rows.append(
            [
                label,
                number(a["pair_l2"]),
                token,
                *(
                    number(a[k])
                    for k in (
                        "centroid_cos",
                        "centroid_l2",
                        "native_cos",
                        "native_l2",
                        "native_order_mean_cos",
                        "native_order_mean_l2",
                    )
                ),
            ]
        )
    table(
        lines,
        [
            "条件",
            "2件・パス",
            "2件・一括",
            "重心cos",
            "重心L2",
            "連結cos",
            "連結L2",
            "順列平均cos",
            "順列平均L2",
        ],
        rows,
    )
    lines.append(
        "基準100本の単独重心の正規化前ノルムは "
        + number(a["centroid_norm"])
        + "。正規化前の重心までのL2も structure.csv に含む。"
    )
    lines.extend(
        [
            "",
            "### 集合の中にある元のパスを選べるか",
            "",
            "同じ親に属する正しいパスと、末尾の名前だけ違うパスの単独埋め込みを、元の集合と交換後の集合の両方に照合した。両方で正しい候補に10⁻⁵を超える差を付けた件数。合成の母数は3配置を合計した。",
        ]
    )
    data = csv_data("primary", "membership")
    rows = []
    for m, label in METHODS.items():
        branch = filt(data, n=100, pool="native" if m == "native" else "path", method=m)
        counts = []
        for real in (False, True):
            for edit in ("pair", "rotate"):
                items = [r for r in branch if (r["case"] == "package") == real and r["edit"] == edit]
                counts.append(
                    str(sum(int(r["both"]) for r in items))
                    + "/"
                    + str(sum(int(r["file_pairs"]) for r in items))
                )
        rows.append([label, *counts])
    table(lines, ["条件", "合成・2件", "合成・全件", "実在名・2件", "実在名・全件"], rows)


def semantics(lines):
    lines.extend(
        [
            "",
            "## 語義と意味の合う言い換え",
            "",
            "語義は各12語。表記の置換は対象語以外の手がかりを4語入れ替える。親の交換は赤と青にある4語ずつを交換する。括弧の前は両方向正解の語数、括弧内は24方向の正解数。語義は最終射影後の対象語だけを使う。",
        ]
    )
    a = csv_data("primary", "senses-summary")
    rows = []
    for m, label in METHODS.items():
        vals = [
            match(a, method=m, suite=s, n=n)
            for s, n in (("global", 5), ("global", 100), ("crossed", 10), ("crossed", 100))
        ]
        rows.append([label, *[f"{x['both']} ({x['directions']})" for x in vals]])
    extra = csv_data("one", "sense-summary")
    rows.append(
        [
            "親内・全24",
            "—",
            "—",
            *[
                f"{r['both']} ({r['directions']})"
                for r in sorted(filt(extra, variant="base"), key=lambda d: int(d["n"]))
            ],
        ]
    )
    table(lines, ["条件", "語彙置換5本", "語彙置換100本", "親の交換10本", "親の交換100本"], rows)
    lines.extend(
        [
            "### jaguar の変化",
            "",
            "100本で赤と青を交換。車の手がかりのときの車・動物、動物の手がかりのときの動物・車の参照とのコサイン。最後の列だけは文脈の異なる対象語どうしのL2。",
        ]
    )
    a = csv_data("primary", "senses")
    rows = []
    for m, label in [*METHODS.items(), ("parent-24", "親内・全24")]:
        r = (
            match(csv_data("one", "senses"), case="jaguar", variant="base", n=100)
            if m == "parent-24"
            else match(a, method=m, case="jaguar", suite="crossed", n=100)
        )
        rows.append(
            [label, *(number(r[k]) for k in ("a_match", "a_foil", "b_match", "b_foil", "source_l2"))]
        )
    table(lines, ["条件", "車→車", "車→動物", "動物→動物", "動物→車", "語のL2"], rows)
    lines.extend(
        [
            "### 所属と動作主の言い換え",
            "",
            "各12対。パスでは修飾語と対象の対応を、語列では能動文と受動文の主客を照合する。両方向正解数。括弧内は判定閾値を10⁻⁵から10⁻¹²に下げた場合。共通の親を仮定できない語列では親内条件を使わない。",
        ]
    )
    a = csv_data("primary", "binding-summary")
    rows = []
    for m, label in METHODS.items():
        for pool in ("native",) if m == "native" else ("path", "tokens"):
            scores = []
            for s in ("binding", "roles"):
                for n in (2, 10, 100):
                    if s == "roles" and m.startswith("parent"):
                        scores.append("—")
                    else:
                        r = match(a, method=m, suite=s, pool=pool, n=n)
                        scores.append(f"{r['both']} ({r['both_sign']})")
            rows.append([label + ("・一括" if pool == "tokens" else ""), *scores])
    table(lines, ["条件", "所属2本", "10本", "100本", "語列2本", "10本", "100本"], rows)
    lines.extend(
        [
            "### 主題の検索",
            "",
            "10主題の正解数。各主題を表す10本を使い、100本条件のみ共通の90本を足す。補正は全件を使ってコサイン行列の行平均・列平均を引き、全平均を加えた診断。",
        ]
    )
    a = csv_data("primary", "themes")
    rows = []
    for m, label in METHODS.items():
        scores = []
        for n, t in ((10, "raw"), (100, "raw"), (100, "centered")):
            for d in ("text_to_set", "set_to_text"):
                r = match(
                    a, method=m, pool="native" if m == "native" else "path", n=n, direction=d, scoring=t
                )
                scores.append(r["strict_top1"])
        rows.append([label, *scores])
    table(
        lines,
        [
            "条件",
            "文→集合10",
            "集合→文10",
            "文→集合100",
            "集合→文100",
            "文→集合100補正",
            "集合→文100補正",
        ],
        rows,
    )


def associations(lines):
    lines.extend(
        [
            "",
            "## 共通の中間ディレクトリを挟んだ所属の復元",
            "",
            "各セルは12対中の両方向正解数。前半は Embedding MCP の個別埋め込みで0・1・3・6階層すべて、後半はローカルの1回推論で3階層。どちらも乱数を用いる方式では3シードすべての成功を必要とする。",
        ]
    )
    remote = csv_data("relations", "robust")
    local = csv_data("one", "robust")
    rows = []
    for s, label in SPLITS.items():
        for layout, name in LAYOUTS.items():
            scores = [
                match(t, split=s, layout=layout, method=m)[key]
                for t, key in ((remote, "all_depths_and_seeds"), (local, "all_seeds"))
                for m in ("path_mean", "association", "combined")
            ]
            rows.append([label + "・" + name, *scores])
    table(lines, ["分割と背景", "MCP 平均", "対応", "結合", "1回 平均", "対応", "結合"], rows)
    lines.extend(
        [
            "### 同じ100本に文脈交換と末尾交換を同時に入れた結果",
            "",
            "各言語で12例、各例4通り、検索の向きは2通り。96問中の正解数。最後の列だけは8問を全て正解した例数で、母数は12。値の後ろの範囲は3シードの最小・最大。",
        ]
    )
    data = csv_data("joint", "summary")
    rows = []
    for split in ("english", "japanese"):
        for method in list(REPRESENTATIONS)[:5]:
            group = filt(data, split=split, method=method)
            rows.append(
                [
                    SPLITS[split] + "・" + REPRESENTATIONS[method],
                    *(
                        span(group, k)
                        for k in ("context_win", "binding_win", "four", "four_sign", "perfect_8")
                    ),
                ]
            )
    table(
        lines, ["所属の表記と方式", "手がかり2択", "所属2択", "両方4択", "4択・符号", "8問全正解"], rows
    )
    lines.extend(
        [
            "### 統合検査の対象語",
            "",
            "各側における正解差の最小値。所属の2通りとそれを英語で出すか日本語で出すかの全4条件を通して集計した。",
        ]
    )
    data = csv_data("joint", "by-word")
    rows = []
    for word in dict.fromkeys(r["word"] for r in data):
        rows.append(
            [
                word,
                *[
                    number(match(data, form=f, word=word)[k])
                    for f in ("original", "alias")
                    for k in ("min_a_margin", "min_b_margin")
                ],
            ]
        )
    table(lines, ["対象語", "元の手がかりA", "元の手がかりB", "別の手がかりA", "別の手がかりB"], rows)
    lines.extend(
        [
            "### 検索と対象語の語義が同じ例で成立したか",
            "",
            "追加の集計。全シードで同じ問題に正解した数を数えた。全8問成功は英日合計24例が母数。さらに元と別の手がかりでどちらの語義にも正解した場合を「語義も成功」とした。多義語12語を英語の所属・日本語の所属でそれぞれ一度使っている。",
        ]
    )
    results = csv_data("joint", "rankings")
    words = {
        r["word"]
        for r in data
        if all(
            match(data, word=r["word"], form=kind)["both_every_time"] == "1"
            for kind in ("original", "alias")
        )
    }
    rows = []
    for method in list(REPRESENTATIONS)[:5]:
        by_question = {}
        for r in filt(results, method=method):
            q = tuple(r[k] for k in ("split", "word", "direction", "side", "binding"))
            by_question.setdefault(q, []).append(int(r["four"]))
        if len(by_question) != 192 or any(
            len(v) != (1 if method == "path_mean" else 3) for v in by_question.values()
        ):
            raise ValueError("Incomplete set of joint decisions")
        by_example = {}
        for k, v in by_question.items():
            by_example.setdefault(k[:2], []).append(all(v))
        if len(by_example) != 24 or any(len(v) != 8 for v in by_example.values()):
            raise ValueError("Expected 24 joint examples")
        passed = {k for k, v in by_example.items() if all(v)}
        both = sorted((lang, w) for lang, w in passed if w in words)
        rows.append(
            [
                REPRESENTATIONS[method],
                sum(all(v) for v in by_question.values()),
                len(passed),
                len(both),
                *[
                    ", ".join(w for lang, w in both if lang == s) or "—"
                    for s in ("english", "japanese")
                ],
            ]
        )
    table(
        lines,
        ["方式", "4択192問", "全8問成功", "語義も成功", "英語の所属と両立", "日本語の所属と両立"],
        rows,
    )


def readout(lines):
    lines.extend(
        [
            "### 固定した検索方向で集合ベクトルだけを調べる",
            "",
            "語義は単位検索方向と同じ集合ベクトルの内積の符号で選び、正解の符号を掛けて10⁻⁵を超えた問を数えた。シード別は12021、12022、12023の順で、他は全シードに共通する成功数。単純平均は乱数を使わない。「置換」は対象ファイル1本の文脈つき末尾を独立な同名語に戻した集約を指す。英語と日本語の所属をまたぐ16問も1語と数える。",
        ]
    )
    per_seed = csv_data("readout", "by-method")
    labels = {**REPRESENTATIONS, "keyed": "完全パス指定", "combined_keyed": "単独対応＋完全パス指定"}
    rows = []
    for r in csv_data("readout", "robust"):
        sub = filt(per_seed, variant=r["variant"], method=r["method"])
        rows.append(
            [
                labels[r["method"]],
                "置換" if r["variant"] == "reset" else "元",
                "・".join(x["sense"] for x in sub),
                r["sense"],
                r["four"],
                r["joint"],
                r["sense8"],
                r["joint8"],
                r["sense16"],
                r["joint16"],
            ]
        )
    table(
        lines,
        [
            "方式",
            "入力",
            "語義シード別",
            "語義192",
            "4択192",
            "両方192",
            "語義24例",
            "両方24例",
            "語義12語",
            "両方12語",
        ],
        rows,
    )

    # Same words, different questions. Intersect the actual examples, not the counts.
    lexical = csv_data("joint", "by-word")
    details = csv_data("readout", "details")
    rows = []
    for method in ("association", "context_association"):
        cases = {}
        for r in filt(details, variant="vectors", method=method):
            cases.setdefault((r["split"], r["word"]), []).append(r)
        if len(cases) != 24 or any(len(v) != 24 for v in cases.values()):
            raise ValueError("Expected 24 examples with 8 decisions for each of 3 seeds")
        for lang in ("english", "japanese"):
            both = []
            for (split, word), decisions in sorted(cases.items()):
                if lang != split or not all(int(r["joint"]) for r in decisions):
                    continue
                if all(
                    match(lexical, word=word, form=f)["both_every_time"] == "1"
                    for f in ("original", "alias")
                ):
                    both.append(word)
            rows.append([labels[method], SPLITS[lang], len(both), ", ".join(both) or "—"])
    lines.extend(
        [
            "### 同じ例で4択・フォルダーの語義・対象語自体の語義がすべて合ったか",
            "",
            "追加の照合。英語と日本語の各12例で、対象語は同じ12語。集合ベクトルと対象語の両方を使用した。",
        ]
    )
    table(lines, ["方式", "所属", "成功例", "対象語"], rows)


def retrieval(lines):
    lines.extend(
        [
            "",
            "## 100本の異なる所属を持つ256候補から検索",
            "",
            "独立ベクトルの再利用。新規英日24対の言い換えを探す。背景52本は共通。補正なし、事前に保存した16件・128件ずつからの補正、検索先だけの補正を比較する。各セルは最初の乱数種の正解数と、3種で幅があればその最小・最大。母数は256問。25択ではすべての誤答が1対だけ違う。",
        ]
    )
    queries = csv_data("search", "unknown-query")
    for backend, label in (("mcp", "Embedding MCP"), ("local", "ローカル FP32")):
        lines.append("### " + label)
        rows = []
        for method in ("path_mean", "association", "combined", "uncompressed"):
            for center, name in (
                ("raw", "そのまま"),
                ("index", "候補のみ"),
                ("prior16", "事前16"),
                ("prior128", "事前128"),
            ):
                group = filt(queries, backend=backend, method=method, background="same", center=center)
                cells = [
                    span(filt(group, direction=d), metric)
                    for d in ("original_to_alias", "alias_to_original")
                    for metric in ("top1", "near_top1")
                ]
                rows.append([REPRESENTATIONS[method] + "・" + name, *cells])
        table(lines, ["方式と補正", "元→別256択", "元→別25択", "別→元256択", "別→元25択"], rows)
    lines.extend(
        [
            "### 共通背景の影響",
            "",
            "元→別の256択。候補側の背景52件のうち46件を変更し、共通の背景が6件だけになった場合。事前補正の平均は同じものを使う。",
        ]
    )
    rows = []
    for backend in ("mcp", "local"):
        for method in ("path_mean", "association", "combined", "uncompressed"):
            group = filt(queries, backend=backend, direction="original_to_alias", method=method)
            rows.append(
                [
                    backend + "・" + REPRESENTATIONS[method],
                    *[
                        span(filt(group, background=b, center=c), "top1")
                        for c in ("raw", "prior128")
                        for b in ("same", "changed")
                    ],
                ]
            )
    table(lines, ["方式", "補正なし・共通", "補正なし・変更", "事前128・共通", "事前128・変更"], rows)


def siblings(lines):
    a = csv_data("siblings", "comparison")
    lines.extend(
        [
            "## 同じ親の5本での語義",
            "",
            "12語。方向は2文脈×12語の24問。反応は正しい側へ相対的に動いた語数。両方はそれぞれの手がかりで2文脈とも正解した語数、共通は手がかりを変えても両方が正解だった語数。まず補正なしの代表条件を示す。",
        ]
    )
    rows = []
    raw = filt(a, offset="raw")
    for r in raw:
        if int(r["m"]) in (0, 6, 12, 13, 14, 18, 19, 20, 21, 22, 23, 24):
            rows.append(
                [
                    r["method"],
                    *[
                        r[k]
                        for k in (
                            "original_shift",
                            "original_dir",
                            "original",
                            "alias_shift",
                            "alias_dir",
                            "alias",
                            "retained",
                        )
                    ],
                ]
            )
    table(
        lines,
        ["方式", "元・反応", "元・方向", "元・両方", "別・反応", "別・方向", "別・両方", "共通"],
        rows,
    )
    lines.extend(
        [
            "### 元の文脈で方式を決めたときの再現",
            "",
            "元の手がかりで方式を選択してから、別の手がかりで採点した。両文脈正解の単位は語。共通は最大12語。",
        ]
    )
    rules = {
        "raw": "無補正",
        "closed": "全閉基準",
        "notes": "番号名",
        "generic": "一般名",
        "average": "番号名と一般名の平均",
    }
    rows = []
    for r in csv_data("siblings", "selected"):
        rows.append(
            [
                rules[r["offset"]],
                r["method"],
                r["original"],
                r["alias"],
                r["retained"],
                r["words"] or "—",
            ]
        )
    table(lines, ["基準", "選択条件", "元", "別", "共通", "共通の語"], rows)


def transfer(lines):
    lines.extend(
        [
            "## 初めて対象語にした24語を100本で判定",
            "",
            "各側24問。両方は2文脈とも成功した語数。方向は48問での正解数。変化は、文脈を比べると単語自体が正しい側へ動いた語数。補正には独立な対象パスだけを使った。補正で新たに両方成功した語と、両方成功から外れた語も示す。",
        ]
    )
    scores = csv_data("transfer", "summary")
    changes = csv_data("transfer", "changes")
    vals = []
    for x in sorted(
        changes,
        key=lambda r: (
            int(r["method"][-2:]) if "-" in r["method"] else (0 if r["method"] == "closed" else 24),
            r["method"],
        ),
    ):
        m = x["method"]
        a, b = (match(scores, method=m, offset=k) for k in ("raw", "single"))
        if a["shift"] != b["shift"] or int(b["both"]) - int(a["both"]) != int(x["gained"]) - int(
            x["lost"]
        ):
            raise ValueError("Inconsistent transfer diagnostics")
        vals.append(
            [
                m,
                a["shift"],
                a["directions"],
                a["both"],
                b["directions"],
                b["both"],
                x["gained"],
                x["lost"],
                number(float(b["median_l2"])),
            ]
        )
    table(
        lines,
        [
            "方式",
            "変化",
            "元・方向",
            "元・両方",
            "補正・方向",
            "補正・両方",
            "増",
            "減",
            "文脈間L2中央値",
        ],
        vals,
    )
    lines.extend(
        [
            "### 語ごとにどちらの文脈を選べたか",
            "",
            "○ は2文脈とも正解、A と B は該当する側の文脈だけ正解、× は両方失敗。基準は対象パス1本の A 参照重心と B 参照重心へのコサイン差。絶対値が大きいほど単独で片側を好む。",
        ]
    )
    details = csv_data("transfer", "thresholds")
    examples = json.loads(
        (ROOT / "datasets/path-sets/transfer-v1/senses.json").read_text(encoding="utf8")
    )["words"]

    def code(r):
        return ("×", "A", "B", "○")[
            int(float(r["a_margin"]) > 1e-5) + 2 * int(float(r["b_margin"]) > 1e-5)
        ]

    vals = []
    for w, (a, b) in examples.items():
        sub = filt(details, word=w)
        vals.append(
            [
                w,
                a[0],
                b[0],
                number(float(sub[0]["singleton"])),
                *[
                    code(match(sub, method=m, offset=k))
                    for m, k in (
                        ("upper-14", "raw"),
                        ("upper-14", "single"),
                        ("upper-21", "raw"),
                        ("upper-23", "single"),
                    )
                ],
            ]
        )
    table(lines, ["対象語", "A", "B", "基準", "上14", "上14補正", "上21", "上23補正"], vals)


def triples(lines):
    labels = {
        "phrases": "列全体の平均",
        "pairs": "全3対",
        "triple": "三項768次元",
        "combined": "列と三項の結合",
        "exact": "非圧縮の三項",
    }
    layouts = {"only": "4列", "grid": "直積100列", "one_change": "1列変更", "mixed": "24組混在"}
    lines.extend(
        [
            "## 2位置の出現数がすべて同じ語列",
            "",
            "英日24組。3シードのある方式は、全シードで条件を満たした組数。各セルは元表記と逆の表記でどちらも正しい別表現を選べた組数と、さらに逆向きの検索も両方成功した組数。",
        ]
    )
    stable = csv_data("triples", "robust")
    rows = []
    for method, label in labels.items():
        values = [match(stable, method=method, layout=k) for k in layouts]
        rows.append([label, *[r["both"] + " / " + r["all_four"] for r in values]])
    table(lines, ["方式", *layouts.values()], rows)
    lines.extend(
        [
            "### 語列の距離と25択",
            "",
            "表現間のL2は最初の乱数種における24組の中央値。混在の25択は基準と24個の1組変更からなる25問。3シードのある方式で成績に差があれば範囲を付記。",
        ]
    )
    raw = csv_data("triples", "scores")
    links = csv_data("triples", "search")
    rows = []
    for method, label in labels.items():
        first = filt(raw, method=method, seed=0 if method == "exact" else 12021)
        rows.append(
            [
                label,
                *[typical(filt(first, layout=k), "source_l2") for k in layouts],
                *[
                    span(filt(links, method=method, direction=d), "strict_top1")
                    for d in ("forward", "reverse")
                ],
            ]
        )
    table(lines, ["方式", *layouts.values(), "元→別", "別→元"], rows)


def report():
    lines = [
        "# 第12期の数値表",
        "",
        "[実験結果と解釈](RESULTS.md) · [表現の定義](REPRESENTATION.md) · [再現手順](../REPRODUCE.md)",
        "",
        "順列・乱数種・語の反復は独立した意味例として合算しない。特記した場合を除き、正解と最良の誤答とのコサイン差が10⁻⁵を超えたときだけ正解と数えた。",
        "",
    ]
    geometry(lines)
    semantics(lines)
    siblings(lines)
    transfer(lines)
    associations(lines)
    readout(lines)
    retrieval(lines)
    triples(lines)
    lines.extend(["", "## 使用した集計ファイル", ""])
    for key, slug in RUNS.items():
        folder = ROOT / "runs" / slug
        title = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["title"]
        lines.append(f"- [{title}](../../../runs/{slug}/summaries/)")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "experiments/period-012/reports/TABLES.md"
    )
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = report()
    if args.check:
        if args.output.read_text(encoding="utf-8") != content:
            raise SystemExit("The numerical appendix does not reproduce")
        print("Numerical appendix reproduced")
    else:
        args.output.write_text(content, encoding="utf-8", newline="\n")
