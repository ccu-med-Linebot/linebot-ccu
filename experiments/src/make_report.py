"""Generate experiments/results/RESULTS.md tables from the saved CSV and JSON results."""
import json
import math
from pathlib import Path

import pandas as pd

from common import DATA, ROOT

RESULTS = ROOT / "experiments" / "results"
FIG_DIR = RESULTS / "figures"
SAMPLES_DIR = FIG_DIR / "samples"

MAIN_METHODS = ("gemini", "tesseract_tuned", "combined")
DISPLAY_NAMES = {
    "gemini": "Gemini",
    "tesseract_tuned": "Tesseract (tuned)*",
    "combined": "Combined",
}
TUNED_FOOTNOTE = "* Rules tuned on the digital test labels; on 84 fresh labels the same rules scored 9.3 %."


def fmt_num(val, decimals: int = 1) -> str:
    if val is None or val == "" or (isinstance(val, float) and math.isnan(val)):
        return "—"
    return f"{float(val):.{decimals}f}"


def fmt_pct(val, decimals: int = 1) -> str:
    s = fmt_num(val, decimals)
    return "—" if s == "—" else f"{s}%"


def fmt_ci(pct, lo, hi, decimals: int = 1) -> str:
    return f"{float(pct):.{decimals}f}% [{float(lo):.{decimals}f}–{float(hi):.{decimals}f}]"


def fmt_comp(text: str) -> str:
    return (
        str(text)
        .replace("tesseract_tuned", "Tesseract (tuned)*")
        .replace("tesseract_base", "Tesseract (pre-registered)")
        .replace("gemini_r2", "Gemini r2")
        .replace("gemini_r3", "Gemini r3")
        .replace("gemini", "Gemini")
    )


def md_table(headers: list[str], rows: list[list[str]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in rows:
        safe = [str(c).replace("|", "\\|").replace("\n", " ") for c in row]
        lines.append("| " + " | ".join(safe) + " |")
    return "\n".join(lines)


def section_1_testset(gt: pd.DataFrame) -> list[str]:
    lines = ["## 1. Test set", ""]
    total_imgs = gt["image"].nunique()
    total_drugs = len(gt)
    rows = []
    specs = [
        ("source", ["mock_digital", "mock_photo", "web_photo"]),
        ("condition", ["digital", "clear", "original"]),
        ("format", ["F1", "F2", "F3", "F4", "F5", "F6", "F7", "web"]),
        ("direction_type", ["explicit", "three_meals", "freq_only", "half", "prn", "no_meal", "web"]),
        ("time_style", ["text", "symbols", "both", ""]),
    ]
    for col, order in specs:
        present = [v for v in order if (gt[col] == v).any()]
        for val in present:
            sub = gt[gt[col] == val]
            label = val if val != "" else "(none)"
            rows.append([col, label, str(sub["image"].nunique()), str(len(sub))])
    rows.append(["**total**", "**all**", f"**{total_imgs}**", f"**{total_drugs}**"])
    lines.append(md_table(["Dimension", "Value", "Images", "Drugs"], rows))
    lines.append("")
    lines.append(
        "> Label layouts and institution names reproduce publicly available sample medicine bags "
        "(sources cited); all drug, dose, patient and contact data are synthetic, and every label is marked MOCK. "
        "The pictograms in F5 and F7 are simple drawings made for this project; only the idea of ticked picture "
        "boxes comes from the real bags."
    )
    lines.append("")
    return lines


def section_2_environment(env: dict) -> list[str]:
    lines = ["## 2. Environment", ""]
    rows = [[k, str(v)] for k, v in env.items()]
    lines.append(md_table(["Key", "Value"], rows))
    lines.append("")
    return lines


def section_3_accuracy(summary: pd.DataFrame) -> list[str]:
    lines = ["## 3. Accuracy per source", ""]
    src_order = ["mock_digital", "mock_photo", "web_photo", "all"]
    for stage in ("raw", "checked"):
        lines.append(f"### Stage: `{stage}`")
        lines.append("")
        rows = []
        sub = summary[summary["stage"] == stage]
        for src in src_order:
            for method in MAIN_METHODS:
                match = sub[(sub["source"] == src) & (sub["method"] == method)]
                if match.empty:
                    continue
                r = match.iloc[0]
                rows.append([
                    src,
                    DISPLAY_NAMES[method],
                    f"{int(r['n_images'])} / {int(r['n_gt_drugs'])}",
                    fmt_ci(r["drug_fully_correct_pct"], r["drug_fully_correct_low"], r["drug_fully_correct_high"]),
                    fmt_ci(r["image_fully_correct_pct"], r["image_fully_correct_low"], r["image_fully_correct_high"]),
                    fmt_pct(r["drug_recall_pct"]),
                    fmt_pct(r["drug_precision_pct"]),
                    fmt_pct(r["image_failure_pct"]),
                    f"{fmt_num(r['name_cer_mean'], 3)} / {fmt_num(r['name_cer_median'], 3)}",
                    str(int(r["meal_none"])),
                ])
        lines.append(
            md_table(
                [
                    "Source",
                    "Method",
                    "Images / Drugs",
                    "Drug fully correct [95% CI]",
                    "Image fully correct [95% CI]",
                    "Recall",
                    "Precision",
                    "Failure",
                    "Name CER (mean/med)",
                    "meal='none'",
                ],
                rows,
            )
        )
        lines.append("")
        lines.append(TUNED_FOOTNOTE)
        lines.append("")
    return lines


def section_4_per_field(summary: pd.DataFrame) -> list[str]:
    lines = ["## 4. Per-field outcomes (correct / abstain / wrong % of paired drugs)", ""]
    fields = [("name", "Name"), ("pills_per_dose", "Pills/dose"), ("slots", "Slots"), ("meal", "Meal")]
    for stage in ("raw", "checked"):
        lines.append(f"### Stage: `{stage}`")
        lines.append("")
        rows = []
        sub = summary[summary["stage"] == stage]
        for src in ("mock_digital", "mock_photo", "all"):
            for method in MAIN_METHODS:
                match = sub[(sub["source"] == src) & (sub["method"] == method)]
                if match.empty:
                    continue
                r = match.iloc[0]
                row = [src, DISPLAY_NAMES[method], f"{int(r['n_paired'])} / {int(r['n_gt_drugs'])}"]
                for fkey, _ in fields:
                    c = fmt_num(r[f"{fkey}_correct_pct"])
                    a = fmt_num(r[f"{fkey}_abstain_pct"])
                    w = fmt_num(r[f"{fkey}_wrong_pct"])
                    row.append(f"{c} / {a} / {w}%")
                row.append(str(int(r["meal_none"])))
                rows.append(row)
        lines.append(
            md_table(
                ["Source", "Method", "Paired / GT", "Name (C/A/W)", "Pills/dose (C/A/W)", "Slots (C/A/W)", "Meal (C/A/W)", "meal='none'"],
                rows,
            )
        )
        lines.append("")
        lines.append(TUNED_FOOTNOTE)
        lines.append("")
    return lines


def section_5_text_level(text_level: pd.DataFrame) -> list[str]:
    lines = ["## 5. Text-level Tesseract raw OCR vs Gemini names", ""]
    rows = []
    for _, r in text_level.iterrows():
        rows.append([
            r["group_by"],
            r["group"],
            str(int(r["n_drugs"])),
            fmt_ci(r["tesseract_text_found_pct"], r["tesseract_text_found_low"], r["tesseract_text_found_high"]),
            fmt_ci(r["gemini_name_correct_pct"], r["gemini_name_correct_low"], r["gemini_name_correct_high"]),
        ])
    lines.append(
        md_table(
            ["Group by", "Group", "Drugs", "Tesseract raw text found [95% CI]", "Gemini name correct [95% CI]"],
            rows,
        )
    )
    lines.append("")
    return lines


def section_6_digital_vs_photo(dvp: pd.DataFrame) -> list[str]:
    lines = ["## 6. Digital vs photo (same 13 labels)", ""]
    sub = dvp[dvp["record_type"] == "summary"]
    rows = []
    for stage in ("raw", "checked"):
        for method in MAIN_METHODS:
            match = sub[(sub["stage"] == stage) & (sub["method"] == method)]
            if match.empty:
                continue
            r = match.iloc[0]
            rows.append([
                stage,
                DISPLAY_NAMES[method],
                str(int(r["n_drugs"])),
                f"{fmt_num(r['digital_fully_correct_pct'])}%",
                f"{fmt_num(r['photo_fully_correct_pct'])}%",
                f"{float(r['drop_pct']):+.1f} pp",
            ])
    lines.append(md_table(["Stage", "Method", "Drugs", "Digital", "Photo", "Drop (dig - photo)"], rows))
    lines.append("")
    lines.append(TUNED_FOOTNOTE)
    lines.append("")
    return lines


def section_7_breakdowns(breakdown: pd.DataFrame) -> list[str]:
    lines = ["## 7. Breakdowns (raw stage, drug fully correct %)", ""]
    sub = breakdown[breakdown["stage"] == "raw"]
    specs = [
        ("condition", ["digital", "clear", "original"]),
        ("format", ["F1", "F2", "F3", "F4", "F5", "F6", "F7"]),
        ("direction_type", ["explicit", "three_meals", "freq_only", "half", "prn", "no_meal"]),
        ("time_style", ["text", "symbols", "both"]),
    ]
    for gby, order in specs:
        lines.append(f"### By `{gby}`")
        lines.append("")
        rows = []
        gsub = sub[sub["group_by"] == gby]
        for grp in order:
            g_rows = gsub[gsub["group"] == grp]
            if g_rows.empty:
                continue
            for method in MAIN_METHODS:
                match = g_rows[g_rows["method"] == method]
                if match.empty:
                    continue
                r = match.iloc[0]
                rows.append([
                    grp,
                    DISPLAY_NAMES[method],
                    f"{int(r['n_paired'])} / {int(r['n_drugs'])}",
                    fmt_ci(r["fully_correct_pct"], r["fully_correct_low"], r["fully_correct_high"]),
                    fmt_pct(r["name_wrong_pct"]),
                    fmt_pct(r["pills_per_dose_wrong_pct"]),
                    fmt_pct(r["slots_wrong_pct"]),
                    fmt_pct(r["meal_wrong_pct"]),
                ])
        lines.append(
            md_table(
                [gby, "Method", "Paired / Drugs", "Fully correct [95% CI]", "Name wrong", "Pills wrong", "Slots wrong", "Meal wrong"],
                rows,
            )
        )
        lines.append("")
        lines.append(TUNED_FOOTNOTE)
        lines.append("")
    return lines


def section_8_time(time_df: pd.DataFrame) -> list[str]:
    lines = ["## 8. Processing time (seconds per image)", ""]
    rows = []
    for src in ("mock_digital", "mock_photo", "web_photo", "all"):
        for method in MAIN_METHODS:
            match = time_df[(time_df["source"] == src) & (time_df["method"] == method)]
            if match.empty:
                continue
            r = match.iloc[0]
            rows.append([
                src,
                DISPLAY_NAMES[method],
                str(int(r["n"])),
                fmt_num(r["median"], 2),
                fmt_num(r["p90"], 2),
                fmt_num(r["mean"], 2),
                fmt_num(r["min"], 2),
                fmt_num(r["max"], 2),
            ])
    lines.append(md_table(["Source", "Method", "n", "Median (s)", "P90 (s)", "Mean (s)", "Min (s)", "Max (s)"], rows))
    lines.append("")
    lines.append(TUNED_FOOTNOTE)
    lines.append("")
    return lines


def section_9_figures(manifest: dict) -> list[str]:
    lines = ["## 9. Figures and sample results", ""]
    fig_rows = [
        ["(a) Per-field outcomes (raw)", "[fields_raw.png](figures/fields_raw.png)"],
        ["(a) Per-field outcomes (checked)", "[fields_checked.png](figures/fields_checked.png)"],
        ["(b) Processing time (log y)", "[time.png](figures/time.png)"],
        ["(c) By condition", "[by_condition.png](figures/by_condition.png)"],
        ["(d) By direction type", "[by_direction_type.png](figures/by_direction_type.png)"],
        ["(e) By format", "[by_format.png](figures/by_format.png)"],
        ["(f) Text-level names", "[text_level.png](figures/text_level.png)"],
    ]
    lines.append(md_table(["Figure", "File"], fig_rows))
    lines.append("")
    empty_cats = ", ".join(manifest.get("empty_categories", [])) or "none"
    lines.append(f"Empty sample categories: `{empty_cats}`.")
    lines.append("")
    sample_rows = []
    for card in manifest.get("cards", []):
        cats = ", ".join(card["categories"])
        fname = card["file"]
        sample_rows.append([cats, card["source"], card["image"], f"[{fname}](figures/samples/{fname})"])
    lines.append(md_table(["Categories", "Source", "Image", "Sample card"], sample_rows))
    lines.append("")
    return lines


def _format_paired_rows(df: pd.DataFrame, extra_col: str | None = None) -> list[list[str]]:
    rows = []
    for _, r in df.iterrows():
        base = [
            fmt_comp(r["comparison"]),
            str(int(r["n_drugs"])),
            f"{fmt_num(r['gemini_pct'])}%",
            f"{fmt_num(r['other_pct'])}%",
            str(int(r["b_gemini_only"])),
            str(int(r["c_other_only"])),
            f"{float(r['p_mcnemar']):.3g}",
            f"{float(r['p_holm']):.3g}",
            f"{float(r['diff_pct']):+.1f} [{float(r['ci_low']):.1f}, {float(r['ci_high']):.1f}]",
            str(r["decision"]),
        ]
        if extra_col:
            base.insert(0, str(r[extra_col]))
        rows.append(base)
    return rows


def section_10_hypothesis_and_checks(
    primary: pd.DataFrame,
    secondary: pd.DataFrame,
    fresh: pd.DataFrame,
    sensitivity: pd.DataFrame,
) -> list[str]:
    lines = ["## 10. Main test, fresh-label check, and sensitivity checks", ""]
    cols = ["Comparison", "n", "Gemini", "Other", "b (Gem only)", "c (Other only)", "p (McNemar)", "p (Holm)", "Diff % [95% CI]", "Decision"]

    lines.append("### Main test (`mock_digital`, `raw` stage)")
    lines.append("")
    lines.append(md_table(cols, _format_paired_rows(primary)))
    lines.append("")
    lines.append(TUNED_FOOTNOTE)
    lines.append("")

    lines.append("### Fresh-label check (seed 2027, `name_en_overlap = 0`, 84 fresh vs 84 test digital labels)")
    lines.append("")
    fresh_names = {
        "tesseract_base": "Tesseract (pre-registered)",
        "tesseract_tuned": "Tesseract (tuned)*",
    }
    f_rows = []
    for _, r in fresh.iterrows():
        f_rows.append([
            fresh_names.get(r["method"], r["method"]),
            f"{int(r['fresh_n_images'])} / {int(r['fresh_n_drugs'])}",
            fmt_ci(r["fresh_fully_correct_pct"], r["fresh_fully_correct_low"], r["fresh_fully_correct_high"]),
            f"{fmt_num(r['fresh_name_correct_pct'])} / {fmt_num(r['fresh_pills_correct_pct'])} / {fmt_num(r['fresh_slots_correct_pct'])} / {fmt_num(r['fresh_meal_correct_pct'])}%",
            f"{int(r['test_n_images'])} / {int(r['test_n_drugs'])}",
            fmt_ci(r["test_fully_correct_pct"], r["test_fully_correct_low"], r["test_fully_correct_high"]),
            f"{fmt_num(r['test_name_correct_pct'])} / {fmt_num(r['test_pills_correct_pct'])} / {fmt_num(r['test_slots_correct_pct'])} / {fmt_num(r['test_meal_correct_pct'])}%",
            str(int(r["name_en_overlap"])),
        ])
    lines.append(
        md_table(
            [
                "Method",
                "Fresh (img/drugs)",
                "Fresh fully correct [95% CI]",
                "Fresh fields N/P/S/M",
                "Test (img/drugs)",
                "Test fully correct [95% CI]",
                "Test fields N/P/S/M",
                "name_en overlap",
            ],
            f_rows,
        )
    )
    lines.append("")
    lines.append(TUNED_FOOTNOTE)
    lines.append("")

    lines.append("### Sensitivity checks (`mock_digital`)")
    lines.append("")
    lines.append(md_table(["Check"] + cols, _format_paired_rows(sensitivity, extra_col="check")))
    lines.append("")
    lines.append(TUNED_FOOTNOTE)
    lines.append("")

    if not secondary.empty:
        s = secondary.iloc[0]
        lines.append(
            f"Pre-registered comparison (footnote): Gemini vs Tesseract with untuned rules: "
            f"{float(s['gemini_pct']):.1f} % vs {float(s['other_pct']):.1f} %, "
            f"difference {float(s['diff_pct']):+.1f} [{float(s['ci_low']):.1f}–{float(s['ci_high']):.1f}], "
            f"{s['decision']}."
        )
        lines.append("")
    return lines


def section_11_consistency(consistency: pd.DataFrame) -> list[str]:
    lines = ["## 11. Gemini consistency (3 repeats on 26 paired digital/photo images)", ""]
    rows = []
    for _, r in consistency.iterrows():
        rows.append([
            r["source"],
            str(int(r["n_images"])),
            str(int(r["n_gt_drugs"])),
            str(int(r["n_all3_paired"])),
            fmt_ci(r["consistent_pct"], r["consistent_low"], r["consistent_high"]),
            f"{fmt_num(r['r1_fully_correct_pct'])}%",
            f"{fmt_num(r['r2_fully_correct_pct'])}%",
            f"{fmt_num(r['r3_fully_correct_pct'])}%",
        ])
    lines.append(
        md_table(
            ["Source", "Images", "GT drugs", "All 3 paired", "Identical across 3 runs [95% CI]", "Run 1", "Run 2", "Run 3"],
            rows,
        )
    )
    lines.append("")
    return lines


def section_12_cost_and_privacy(cost: pd.DataFrame) -> list[str]:
    lines = ["## 12. Tokens, cost, and privacy", ""]
    rows = []
    for _, r in cost.iterrows():
        rows.append([
            r["source"],
            str(int(r["n_images"])),
            f"{fmt_num(r['prompt_mean'])} / {fmt_num(r['prompt_median'])}",
            f"{fmt_num(r['output_mean'])} / {fmt_num(r['output_median'])}",
            f"{fmt_num(r['thoughts_mean'])} / {fmt_num(r['thoughts_median'])}",
            f"{fmt_num(r['total_mean'])} / {fmt_num(r['total_median'])}",
        ])
    lines.append(
        md_table(
            ["Source", "Images", "Prompt tokens (mean/med)", "Output tokens (mean/med)", "Thoughts (mean/med)", "Total tokens (mean/med)"],
            rows,
        )
    )
    lines.append("")
    lines.append("Cost: **$0 on the free plan; daily limits apply**.")
    lines.append("")
    privacy_rows = [
        [
            "Gemini (Unpaid / free plan)",
            "Image sent to Google's cloud API; on the free plan Google may use inputs to improve products, human reviewers may read them, and terms state not to submit sensitive, confidential, or personal information (source: https://aistudio.google.com/docs/terms, effective 2026-03-23).",
        ],
        [
            "Tesseract",
            "Processed locally on the device; no image data leaves the device.",
        ],
    ]
    lines.append(md_table(["Method", "Privacy / data handling"], privacy_rows))
    lines.append("")
    return lines


def section_13_consensus_audit(audit: pd.DataFrame) -> list[str]:
    lines = ["## 13. Consensus audit", ""]
    lines.append(f"Total consensus-audit cases (Gemini + Combined agreed on an answer differing from GT): **{len(audit)}**.")
    lines.append("")
    rows = [
        [r["image"], r["source"], r["label_id"], str(r["drug_no"]), r["field"], r["gt_value"], r["agreed_pred"], r["methods"]]
        for _, r in audit.iterrows()
    ]
    lines.append(md_table(["Image", "Source", "Label ID", "Drug #", "Field", "GT value", "Agreed prediction", "Methods"], rows))
    lines.append("")
    return lines


def main() -> None:
    gt = pd.read_csv(DATA / "ground_truth.csv", dtype=str, keep_default_na=False)
    env = json.loads((RESULTS / "environment.json").read_text(encoding="utf-8"))
    summary = pd.read_csv(RESULTS / "summary.csv")
    text_level = pd.read_csv(RESULTS / "text_level.csv")
    dvp = pd.read_csv(RESULTS / "digital_vs_photo.csv")
    breakdown = pd.read_csv(RESULTS / "breakdown.csv")
    time_df = pd.read_csv(RESULTS / "time.csv")
    manifest = json.loads((SAMPLES_DIR / "manifest.json").read_text(encoding="utf-8"))
    primary = pd.read_csv(RESULTS / "primary.csv")
    secondary = pd.read_csv(RESULTS / "secondary.csv")
    fresh = pd.read_csv(RESULTS / "fresh_check.csv")
    sensitivity = pd.read_csv(RESULTS / "sensitivity.csv")
    consistency = pd.read_csv(RESULTS / "consistency.csv")
    cost = pd.read_csv(RESULTS / "cost.csv")
    audit = pd.read_csv(RESULTS / "consensus_audit.csv", dtype=str, keep_default_na=False)

    doc = ["# Experimental Results: Gemini vs Tesseract", ""]
    doc.extend(section_1_testset(gt))
    doc.extend(section_2_environment(env))
    doc.extend(section_3_accuracy(summary))
    doc.extend(section_4_per_field(summary))
    doc.extend(section_5_text_level(text_level))
    doc.extend(section_6_digital_vs_photo(dvp))
    doc.extend(section_7_breakdowns(breakdown))
    doc.extend(section_8_time(time_df))
    doc.extend(section_9_figures(manifest))
    doc.extend(section_10_hypothesis_and_checks(primary, secondary, fresh, sensitivity))
    doc.extend(section_11_consistency(consistency))
    doc.extend(section_12_cost_and_privacy(cost))
    doc.extend(section_13_consensus_audit(audit))

    out_path = RESULTS / "RESULTS.md"
    out_path.write_text("\n".join(doc), encoding="utf-8")
    print(f"Wrote {out_path} ({len(doc)} lines)")


if __name__ == "__main__":
    main()
