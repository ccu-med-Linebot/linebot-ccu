"""Generate evaluation figures (a-f) and sample comparison cards (g) from saved results."""
import json
import statistics
import textwrap
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator
import numpy as np
import pandas as pd
from PIL import Image

from common import DATA, ROOT, setup
import score

RESULTS = ROOT / "experiments" / "results"
FIG_DIR = RESULTS / "figures"
SAMPLES_DIR = FIG_DIR / "samples"

MAIN_METHODS = ("gemini", "tesseract_base", "tesseract_tuned", "combined")
DISPLAY_NAMES = {
    "gemini": "Gemini",
    "tesseract_base": "Tesseract (pre-registered)",
    "tesseract_tuned": "Tesseract (tuned on test labels)*",
    "combined": "Combined",
}
DISPLAY_SHORT = {
    "gemini": "Gemini",
    "tesseract_base": "Tesseract\n(pre-reg.)",
    "tesseract_tuned": "Tesseract\n(tuned)*",
    "combined": "Combined",
}
METHOD_COLORS = {
    "gemini": "#1f77b4",
    "tesseract_base": "#ff7f0e",
    "tesseract_tuned": "#9467bd",
    "combined": "#2ca02c",
}
FIELDS = ("name", "pills_per_dose", "slots", "meal")
FIELD_LABELS = {
    "name": "Drug name",
    "pills_per_dose": "Pills / dose",
    "slots": "Time slots",
    "meal": "Meal timing",
}
EXPLORATORY_NOTE = "* Secondary / exploratory (tuned on the digital test labels' OCR text)."


def configure_matplotlib() -> None:
    """Configure fonts and crisp figure styling with CJK support."""
    plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 160
    plt.rcParams["savefig.dpi"] = 160


def plot_fields_stage(summary: pd.DataFrame, stage: str, out_path: Path) -> None:
    """(a) Stacked horizontal bars of correct/abstain/wrong % per field for mock_digital and mock_photo."""
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 6.8), sharey=False)
    panels = [("mock_digital", "Digital mock labels (primary)"), ("mock_photo", "Printed & photographed labels")]

    y_positions = []
    pos = 0.0
    for f_idx, _field in enumerate(FIELDS):
        for _method in reversed(MAIN_METHODS):
            y_positions.append(pos)
            pos += 1.0
        if f_idx < len(FIELDS) - 1:
            pos += 0.6

    for panel_idx, (ax, (src, panel_title)) in enumerate(zip(axes, panels)):
        sub = summary[(summary["stage"] == stage) & (summary["source"] == src)]
        n_drugs = int(sub["n_gt_drugs"].iloc[0])
        corr_vals, abst_vals, wrng_vals, row_labels = [], [], [], []
        for field in FIELDS:
            for method in reversed(MAIN_METHODS):
                row = sub[sub["method"] == method].iloc[0]
                n_paired = int(row["n_paired"])
                corr_vals.append(float(row[f"{field}_correct_pct"]))
                abst_vals.append(float(row[f"{field}_abstain_pct"]))
                wrng_vals.append(float(row[f"{field}_wrong_pct"]))
                if panel_idx == 0:
                    row_labels.append(f"{FIELD_LABELS[field]} — {DISPLAY_NAMES[method]} (n={n_paired})")
                else:
                    row_labels.append(f"(n={n_paired})")

        corr = np.array(corr_vals)
        abst = np.array(abst_vals)
        wrng = np.array(wrng_vals)

        ax.barh(y_positions, corr, height=0.76, color="#2ca02c", label="Correct")
        ax.barh(y_positions, abst, left=corr, height=0.76, color="#9e9e9e", label="Abstain (null)")
        ax.barh(y_positions, wrng, left=corr + abst, height=0.76, color="#d62728", label="Wrong")

        for y, c, a, w in zip(y_positions, corr, abst, wrng):
            if c >= 9.0:
                ax.text(c / 2, y, f"{c:.1f}%", va="center", ha="center", color="white", fontsize=7.5, fontweight="bold")
            if a >= 9.0:
                ax.text(c + a / 2, y, f"{a:.1f}%", va="center", ha="center", color="white", fontsize=7.5, fontweight="bold")
            if w >= 9.0:
                ax.text(c + a + w / 2, y, f"{w:.1f}%", va="center", ha="center", color="white", fontsize=7.5, fontweight="bold")

        ax.set_yticks(y_positions)
        ax.set_yticklabels(row_labels, fontsize=8.3)
        ax.set_ylim(-0.6, y_positions[-1] + 0.6)
        ax.set_xlim(0, 100)
        ax.set_xlabel("% of paired drugs")
        ax.set_title(f"{panel_title} (n={n_drugs} drugs)", fontsize=10.5, fontweight="bold")
        ax.grid(axis="x", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 0.96), fontsize=9.5)
    fig.suptitle(f"Per-field outcomes ({stage} stage)", fontsize=12.5, fontweight="bold", y=0.995)
    fig.text(0.5, 0.005, EXPLORATORY_NOTE, ha="center", fontsize=8.5, color="#444444")
    fig.tight_layout(rect=[0, 0.03, 1, 0.92])
    fig.savefig(out_path)
    plt.close(fig)


def plot_time(gt_by_img: dict, raw_by_method: dict, out_path: Path) -> None:
    """(b) Box plot of wall-clock seconds per image per method on a log y-axis."""
    data = []
    labels = []
    medians = []
    for method in MAIN_METHODS:
        rec_map = raw_by_method[method]
        vals = []
        for image in gt_by_img:
            rec = rec_map.get(image) or {}
            secs = rec.get("seconds") or []
            if secs:
                # Match score.build_time: MAIN_METHODS store the per-image runtime in secs[0].
                vals.append(float(secs[0]))
        data.append(vals)
        labels.append(f"{DISPLAY_SHORT[method]}\n(n={len(vals)})")
        medians.append(float(statistics.median(vals)) if vals else float("nan"))

    fig, ax = plt.subplots(figsize=(8.2, 5.2))
    bp = ax.boxplot(data, tick_labels=labels, patch_artist=True, showfliers=True, widths=0.5)
    for box, method in zip(bp["boxes"], MAIN_METHODS):
        box.set_facecolor(METHOD_COLORS[method])
        box.set_alpha(0.65)
    for median_line in bp["medians"]:
        median_line.set_color("#111111")
        median_line.set_linewidth(1.8)

    ax.set_yscale("log")
    ax.yaxis.set_major_locator(FixedLocator([1, 2, 3, 5, 10]))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{int(y)}"))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.set_ylabel("Seconds per image (log scale)")
    ax.set_title("Processing time per image (all 98 test images)", fontsize=11.5, fontweight="bold")
    ax.grid(axis="y", which="major", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)

    _y_min, y_max = ax.get_ylim()
    ax.set_ylim(1.0, max(14.0, y_max * 1.25))
    for idx, (med, vals) in enumerate(zip(medians, data), start=1):
        top = max(vals)
        ax.text(idx, top * 1.08, f"med {med:.2f}s", ha="center", va="bottom", fontsize=8.5, fontweight="bold")

    fig.text(0.5, 0.01, EXPLORATORY_NOTE, ha="center", fontsize=8.5, color="#444444")
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    fig.savefig(out_path)
    plt.close(fig)


def plot_grouped_breakdown(
    breakdown: pd.DataFrame,
    group_by: str,
    group_order: list[str],
    title: str,
    out_path: Path,
    group_labels: dict[str, str] | None = None,
) -> None:
    """(c, d, e) Grouped bar chart of drug_fully_correct % with asymmetric 95% Wilson error bars."""
    sub = breakdown[(breakdown["stage"] == "raw") & (breakdown["group_by"] == group_by)]
    present_groups = [g for g in group_order if (sub["group"] == g).any()]
    x = np.arange(len(present_groups), dtype=float)
    width = 0.19

    fig, ax = plt.subplots(figsize=(max(8.5, 1.45 * len(present_groups)), 5.4))
    for m_idx, method in enumerate(MAIN_METHODS):
        offset = (m_idx - 1.5) * width
        pcts, err_lo, err_hi, n_vals = [], [], [], []
        for grp in present_groups:
            row = sub[(sub["method"] == method) & (sub["group"] == grp)].iloc[0]
            pct = float(row["fully_correct_pct"])
            lo = max(0.0, pct - float(row["fully_correct_low"]))
            hi = max(0.0, float(row["fully_correct_high"]) - pct)
            pcts.append(pct)
            err_lo.append(lo)
            err_hi.append(hi)
            n_vals.append(int(row["n_drugs"]))
        bars = ax.bar(
            x + offset,
            pcts,
            width=width,
            yerr=[err_lo, err_hi],
            capsize=2.5,
            error_kw={"elinewidth": 1.0, "ecolor": "#333333"},
            color=METHOD_COLORS[method],
            label=DISPLAY_NAMES[method],
            alpha=0.88,
        )
        for bar, pct, n_d in zip(bars, pcts, n_vals):
            if n_d > 0:
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    pct + 1.2,
                    f"{pct:.0f}",
                    ha="center",
                    va="bottom",
                    fontsize=6.8,
                )

    x_tick_labels = []
    for grp in present_groups:
        n_drugs = int(sub[sub["group"] == grp]["n_drugs"].iloc[0])
        nice = group_labels.get(grp, grp) if group_labels else grp
        x_tick_labels.append(f"{nice}\n(n={n_drugs})")

    ax.set_xticks(x)
    ax.set_xticklabels(x_tick_labels, fontsize=9)
    ax.set_ylim(0, 110)
    ax.set_ylabel("Drugs fully correct (%)")
    ax.set_title(title, fontsize=11.5, fontweight="bold", pad=30)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=4, frameon=False, fontsize=8.5)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)

    # Put value labels with subtle white backing so error bars never obscure the digits.
    for txt in ax.texts:
        txt.set_bbox({"boxstyle": "round,pad=0.12", "facecolor": "white", "edgecolor": "none", "alpha": 0.78})

    fig.text(0.5, 0.01, f"Error bars: 95% Wilson CI.  {EXPLORATORY_NOTE}", ha="center", fontsize=8.5, color="#444444")
    fig.tight_layout(rect=[0, 0.04, 1, 0.96])
    fig.savefig(out_path)
    plt.close(fig)


def plot_text_level(text_level: pd.DataFrame, out_path: Path) -> None:
    """(f) Tesseract raw-text name found % vs Gemini raw name correct % per format."""
    sub = text_level[text_level["group_by"] == "format"]
    fmt_order = ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "web"]
    groups = [g for g in fmt_order if (sub["group"] == g).any()]
    x = np.arange(len(groups), dtype=float)
    width = 0.34

    tess_pcts, tess_lo, tess_hi = [], [], []
    gem_pcts, gem_lo, gem_hi = [], [], []
    x_labels = []
    for grp in groups:
        row = sub[sub["group"] == grp].iloc[0]
        n_drugs = int(row["n_drugs"])
        x_labels.append(f"{grp}\n(n={n_drugs})")
        tp = float(row["tesseract_text_found_pct"])
        tess_pcts.append(tp)
        tess_lo.append(max(0.0, tp - float(row["tesseract_text_found_low"])))
        tess_hi.append(max(0.0, float(row["tesseract_text_found_high"]) - tp))
        gp = float(row["gemini_name_correct_pct"])
        gem_pcts.append(gp)
        gem_lo.append(max(0.0, gp - float(row["gemini_name_correct_low"])))
        gem_hi.append(max(0.0, float(row["gemini_name_correct_high"]) - gp))

    fig, ax = plt.subplots(figsize=(10.5, 5.2))
    b1 = ax.bar(
        x - width / 2,
        tess_pcts,
        width=width,
        yerr=[tess_lo, tess_hi],
        capsize=3,
        error_kw={"elinewidth": 1.0, "ecolor": "#333333"},
        color="#ff7f0e",
        alpha=0.88,
        label="Tesseract raw text (name found %)",
    )
    b2 = ax.bar(
        x + width / 2,
        gem_pcts,
        width=width,
        yerr=[gem_lo, gem_hi],
        capsize=3,
        error_kw={"elinewidth": 1.0, "ecolor": "#333333"},
        color="#1f77b4",
        alpha=0.88,
        label="Gemini (name correct %)",
    )
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + 1.5, f"{h:.0f}%", ha="center", va="bottom", fontsize=8)

    ax.set_xticks(x)
    ax.set_xticklabels(x_labels, fontsize=9.5)
    ax.set_ylim(0, 112)
    ax.set_ylabel("Drug name accuracy / recall (%)")
    ax.set_title("Text-level name detection: Tesseract raw OCR text vs Gemini", fontsize=11.5, fontweight="bold", pad=28)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=2, frameon=False, fontsize=9)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    for txt in ax.texts:
        txt.set_bbox({"boxstyle": "round,pad=0.12", "facecolor": "white", "edgecolor": "none", "alpha": 0.78})
    fig.text(0.5, 0.01, "Error bars: 95% Wilson CI (all 98 images).", ha="center", fontsize=8.5, color="#444444")
    fig.tight_layout(rect=[0, 0.04, 1, 0.96])
    fig.savefig(out_path)
    plt.close(fig)


def _format_val(val) -> str:
    if val is None or val == "":
        return "—"
    if isinstance(val, list):
        return ", ".join(val) if val else "—"
    return str(val)


def _wrap(text: str, width: int = 24) -> str:
    text = text.replace(" | ", "\n")
    lines = []
    for part in text.splitlines():
        wrapped = textwrap.wrap(part, width=width, break_long_words=True, break_on_hyphens=False)
        lines.extend(wrapped or [""])
    return "\n".join(lines[:3]) + ("\n..." if len(lines) > 3 else "")


def render_sample_card(
    image: str,
    cats: list[str],
    gts: list[dict],
    img_rec_by_method: dict,
    drug_recs_by_method: dict,
    out_path: Path,
) -> None:
    """Render one sample PNG with the photo on the left (max 900 px) and comparison table on the right."""
    pil_img = Image.open(DATA / image).convert("RGB")
    w, h = pil_img.size
    scale = min(1.0, 900.0 / max(w, h))
    if scale < 1.0:
        pil_img = pil_img.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)

    col_labels = ["Field", "GT", "Gemini", "Tesseract\n(pre-reg.)", "Tesseract\n(tuned)*", "Combined"]
    cell_text = []
    cell_colors = []

    color_map = {
        "correct": "#e8f5e9",
        "abstain": "#e2e3e5",
        "wrong": "#f8d7da",
        "missed": "#f8d7da",
    }

    multi = len(gts) > 1
    for gt in gts:
        dno = gt["drug_no"]
        prefix = f"D{dno} " if multi else ""
        rec_by_m = {m: drug_recs_by_method[m].get((image, dno)) for m in MAIN_METHODS}
        field_specs = [
            ("name", f"{prefix}name", _format_val(" | ".join(p for p in (gt["name_zh"], gt["name_en"]) if p))),
            ("pills_per_dose", f"{prefix}pills", _format_val(gt["pills_per_dose"])),
            ("slots", f"{prefix}slots", _format_val(gt["slots"].replace(";", ", "))),
            ("meal", f"{prefix}meal", _format_val(gt["meal"])),
        ]
        for field, flabel, gt_str in field_specs:
            row_vals = [flabel, _wrap(gt_str, 26)]
            row_cols = ["#f8f9fa", "#ffffff"]
            for m in MAIN_METHODS:
                dr = rec_by_m[m]
                if not dr or not dr["paired"]:
                    row_vals.append("(missed)")
                    row_cols.append(color_map["missed"])
                else:
                    pred_obj = dr["pred"] or {}
                    p_val = pred_obj.get(field)
                    row_vals.append(_wrap(_format_val(p_val), 22))
                    out = dr["outcomes"].get(field, "wrong")
                    row_cols.append(color_map.get(out, "#ffffff"))
            cell_text.append(row_vals)
            cell_colors.append(row_cols)

    fig_h = max(6.2, 1.8 + 0.52 * len(cell_text))
    fig, (ax_img, ax_tbl) = plt.subplots(
        1, 2, figsize=(15.5, fig_h), gridspec_kw={"width_ratios": [1.0, 1.55]}
    )
    ax_img.imshow(pil_img)
    ax_img.axis("off")
    src = gts[0]["source"]
    cond = gts[0]["condition"]
    fmt = gts[0]["format"]
    ax_img.set_title(f"{image}\n({src}, {fmt}, {cond})", fontsize=10, fontweight="bold")

    ax_tbl.axis("off")
    table = ax_tbl.table(
        cellText=cell_text,
        colLabels=col_labels,
        cellColours=cell_colors,
        colWidths=[0.11, 0.21, 0.17, 0.17, 0.17, 0.17],
        loc="center",
        cellLoc="left",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(7.5)
    table.scale(1.0, 2.25 if not multi else 1.55)
    for (r_idx, _c_idx), cell in table.get_celld().items():
        if r_idx == 0:
            cell.set_facecolor("#dfe6ee")
            cell.set_text_props(weight="bold", fontsize=8.0)
        elif (r_idx - 1) % 4 == 0:
            # Extra vertical room for wrapped bilingual drug names.
            cell.set_height(cell.get_height() * 1.45)

    extras = [
        f"{DISPLAY_NAMES[m]} extra={img_rec_by_method[m][image]['n_extra']}"
        for m in MAIN_METHODS
        if img_rec_by_method[m][image]["n_extra"] > 0
    ]
    extra_txt = " | Extras: " + ", ".join(extras) if extras else ""
    cat_str = ", ".join(cats)
    ax_tbl.set_title(f"Category: {cat_str} (raw stage){extra_txt}", fontsize=10, fontweight="bold")

    fig.text(
        0.5,
        0.01,
        f"Green = correct, Grey = abstain (null), Red = wrong / missed.  {EXPLORATORY_NOTE}",
        ha="center",
        fontsize=8.5,
        color="#444444",
    )
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    fig.savefig(out_path)
    plt.close(fig)


def generate_samples(gt_by_img: dict, raw_by_method: dict, pair_threshold: float) -> dict:
    """(g) Select up to 2 non-digital images per category A-G and render sample cards."""
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    for old_png in SAMPLES_DIR.glob("*.png"):
        old_png.unlink()

    non_dig_gt = {img: rows for img, rows in gt_by_img.items() if rows[0]["source"] != "mock_digital"}
    main_parsed = {m: raw_by_method[m] for m in MAIN_METHODS}
    _, drug_records, image_records = score.evaluate_dataset(non_dig_gt, main_parsed, pair_threshold)

    img_rec_by_m = {m: {} for m in MAIN_METHODS}
    for r in image_records:
        if r["stage"] == "raw":
            img_rec_by_m[r["method"]][r["image"]] = r

    drug_rec_by_m = {m: {} for m in MAIN_METHODS}
    for r in drug_records:
        if r["stage"] == "raw":
            drug_rec_by_m[r["method"]][(r["image"], r["drug_no"])] = r

    def has_wrong(method: str, image: str) -> bool:
        for gt in non_dig_gt[image]:
            dr = drug_rec_by_m[method].get((image, gt["drug_no"]))
            if dr and any(v == "wrong" for v in dr["outcomes"].values()):
                return True
        return False

    images_sorted = sorted(non_dig_gt.keys())
    category_matches = {cat: [] for cat in ("A", "B", "C", "D", "E", "F", "G")}
    for image in images_sorted:
        gts = non_dig_gt[image]
        src = gts[0]["source"]
        fmt = gts[0]["format"]
        ts = gts[0]["time_style"]
        g_ok = img_rec_by_m["gemini"][image]["fully_correct"]
        t_ok = img_rec_by_m["tesseract_base"][image]["fully_correct"]
        t_fail = img_rec_by_m["tesseract_base"][image]["failure"]

        if g_ok and t_ok:
            category_matches["A"].append(image)
        if g_ok and (t_fail or not t_ok):
            category_matches["B"].append(image)
        if has_wrong("gemini", image):
            category_matches["C"].append(image)
        if all(img_rec_by_m[m][image]["failure"] for m in MAIN_METHODS):
            category_matches["D"].append(image)
        if src == "web_photo":
            category_matches["E"].append(image)
        if src == "group_photo":
            category_matches["F"].append(image)
        if src == "mock_photo" and fmt in ("F5", "F7") and ts == "symbols":
            category_matches["G"].append(image)

    empty_categories = [cat for cat, imgs in category_matches.items() if not imgs]
    print("Empty sample categories:", ", ".join(empty_categories) if empty_categories else "none")

    selected_by_cat = {cat: imgs[:2] for cat, imgs in category_matches.items() if imgs}
    # Merge multiple categories onto one card when the same image fits several categories.
    image_to_cats: dict[str, list[str]] = {}
    for cat in ("A", "B", "C", "D", "E", "F", "G"):
        for image in selected_by_cat.get(cat, []):
            image_to_cats.setdefault(image, []).append(cat)

    manifest_items = []
    for image, cats in image_to_cats.items():
        stem = Path(image).stem
        out_name = f"{''.join(cats)}_{stem}.png"
        render_sample_card(image, cats, non_dig_gt[image], img_rec_by_m, drug_rec_by_m, SAMPLES_DIR / out_name)
        manifest_items.append({"file": out_name, "image": image, "categories": cats, "source": non_dig_gt[image][0]["source"]})

    manifest = {
        "empty_categories": empty_categories,
        "selected_by_category": selected_by_cat,
        "cards": manifest_items,
    }
    (SAMPLES_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    config = setup()
    configure_matplotlib()
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    summary = pd.read_csv(RESULTS / "summary.csv")
    breakdown = pd.read_csv(RESULTS / "breakdown.csv")
    text_level = pd.read_csv(RESULTS / "text_level.csv")
    gt_by_img = score.load_ground_truth()
    raw_by_method = {m: score.load_raw_results(m, set(gt_by_img.keys())) for m in MAIN_METHODS}

    # (a) Per-field outcomes (raw and checked)
    plot_fields_stage(summary, "raw", FIG_DIR / "fields_raw.png")
    plot_fields_stage(summary, "checked", FIG_DIR / "fields_checked.png")

    # (b) Time per image
    plot_time(gt_by_img, raw_by_method, FIG_DIR / "time.png")

    # (c) By condition (including digital)
    plot_grouped_breakdown(
        breakdown,
        "condition",
        ["digital", "clear", "original"],
        "Drug fully correct % by image condition (raw stage)",
        FIG_DIR / "by_condition.png",
        group_labels={"digital": "digital (mock)", "clear": "clear (photo)", "original": "original (W7)"},
    )

    # (d) By direction type (mock sources only)
    plot_grouped_breakdown(
        breakdown,
        "direction_type",
        ["explicit", "three_meals", "freq_only", "half", "prn", "no_meal"],
        "Drug fully correct % by direction type (mock sources, raw stage)",
        FIG_DIR / "by_direction_type.png",
    )

    # (e) By format (mock sources only)
    plot_grouped_breakdown(
        breakdown,
        "format",
        ["F1", "F2", "F3", "F4", "F5", "F6", "F7"],
        "Drug fully correct % by label format (mock sources, raw stage)",
        FIG_DIR / "by_format.png",
    )

    # (f) Text-level Tesseract vs Gemini name
    plot_text_level(text_level, FIG_DIR / "text_level.png")

    # (g) Sample comparison cards
    manifest = generate_samples(gt_by_img, raw_by_method, config["pair_threshold"])
    print(f"Generated 7 overview figures and {len(manifest['cards'])} sample cards in {FIG_DIR}")


if __name__ == "__main__":
    main()
