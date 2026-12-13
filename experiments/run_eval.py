"""Evaluate Gemini VLM and Tesseract OCR on labelled medicine-bag images."""
import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from common import DATA, ROOT, SAM, setup

RESULTS = ROOT / "experiments" / "results"
SOURCE_ORDER = {"mock_digital": 0, "web_photo": 1, "mock_photo": 2, "group_photo": 3}
TRANSIENT = ("network error or timeout", "access denied or model unavailable")


def is_transient(exc) -> bool:
    """Return True for network/timeout/availability errors that should stop instead of saving ok=False."""
    import httpx

    if isinstance(exc, (httpx.HTTPError, TimeoutError)):
        return True
    if str(SAM) not in sys.path:
        sys.path.insert(0, str(SAM))
    from f1_prepare.vlm import VLMError

    return isinstance(exc, VLMError) and any(s in str(exc) for s in TRANSIENT)


def tesseract_executable():
    """Return the Tesseract binary path using the exact rule in ocr_fallback.py."""
    return os.environ.get("TESSERACT_PATH") or (
        r"D:\OCR\tesseract.exe" if Path(r"D:\OCR\tesseract.exe").is_file() else "tesseract"
    )


def tesseract_version(executable):
    """Return the first line of `tesseract --version`."""
    try:
        proc = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=10)
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[0] if out else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def ocr_text(image_bytes):
    """Run raw Tesseract OCR matching ocr_fallback.py lines 132, 145-146, 151."""
    executable = tesseract_executable()
    try:
        proc = subprocess.run(
            [executable, "stdin", "stdout", "-l", "chi_tra+eng", "--psm", "6"],
            input=image_bytes,
            capture_output=True,
            timeout=50,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode or b"Failed loading language" in proc.stderr:
        return None
    return proc.stdout.decode("utf-8", errors="replace").strip()


def git_output(args):
    try:
        proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10)
        return proc.stdout.strip() if proc.returncode == 0 else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def write_environment(config, executable):
    """Write results/environment.json once with host, binary, and commit metadata."""
    env_path = RESULTS / "environment.json"
    if env_path.exists():
        return
    env_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "os": platform.platform(),
        "cpu": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "tesseract_version": tesseract_version(executable),
        "gemini_model": config["gemini_model"],
        "sam_commit": git_output(["log", "-n", "1", "--format=%H", "--", "Sam_Function1_LINE_Bot"]),
        "git_head": git_output(["rev-parse", "HEAD"]),
        "date": datetime.now().astimezone().date().isoformat(),
    }
    env_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def install_token_logger(vlm_mod):
    """Wrap vlm._client at runtime to capture response.usage_metadata without editing vlm.py."""
    orig_client_fn = vlm_mod._client
    last_usage = {"data": None}

    def wrapped_client():
        client = orig_client_fn()
        orig_gen = client.models.generate_content

        def wrapped_generate_content(*args, **kwargs):
            response = orig_gen(*args, **kwargs)
            meta = getattr(response, "usage_metadata", None)
            if meta is None:
                last_usage["data"] = None
            else:
                last_usage["data"] = {
                    "prompt_token_count": getattr(meta, "prompt_token_count", None),
                    "candidates_token_count": getattr(meta, "candidates_token_count", None),
                    "thoughts_token_count": getattr(meta, "thoughts_token_count", None),
                    "total_token_count": getattr(meta, "total_token_count", None),
                }
            return response

        client.models.generate_content = wrapped_generate_content
        return client

    vlm_mod._client = wrapped_client
    return last_usage


def load_target_images(source_filter, labels_filter, subset, limit):
    """Load unique ground-truth images ordered by source priority and image path."""
    rows = list(csv.DictReader((DATA / "ground_truth.csv").open("r", encoding="utf-8", newline="")))

    consistency_labels = {r["label_id"] for r in rows if r["source"] == "mock_photo"}
    wanted_labels = {x.strip() for x in labels_filter.split(",") if x.strip()} if labels_filter else None

    seen = {}
    for r in rows:
        img = r["image"]
        src = r["source"]
        lid = r["label_id"]
        if source_filter and src != source_filter:
            continue
        if wanted_labels is not None and lid not in wanted_labels:
            continue
        if subset == "consistency":
            if not (src == "mock_photo" or (src == "mock_digital" and lid in consistency_labels)):
                continue
        if img not in seen:
            seen[img] = src

    ordered = sorted(seen.items(), key=lambda item: (SOURCE_ORDER.get(item[1], 99), item[0]))
    if limit is not None:
        ordered = ordered[:limit]
    return [img for img, _ in ordered]


def parse_methods(raw_methods):
    """Parse --methods supporting space- or comma-separated names."""
    if not raw_methods:
        return ["gemini", "tesseract"]
    out = []
    for item in raw_methods:
        for part in item.split(","):
            name = part.strip()
            if name and name not in out:
                out.append(name)
    invalid = [m for m in out if m not in ("gemini", "tesseract")]
    if invalid:
        raise SystemExit(f"Unsupported method(s): {invalid}")
    return out


def save_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Run Gemini and Tesseract evaluation.")
    parser.add_argument("--methods", nargs="+", default=None, help="gemini, tesseract (default: both)")
    parser.add_argument("--limit", type=int, default=None, help="First N images after filtering")
    parser.add_argument("--source", type=str, default=None, help="Filter by ground_truth source")
    parser.add_argument("--labels", type=str, default=None, help="Comma-separated label_ids")
    parser.add_argument("--subset", choices=["consistency"], default=None, help="Optional subset filter")
    parser.add_argument("--run-tag", choices=["r2", "r3"], default=None, help="Gemini repeat tag")
    args = parser.parse_args()

    methods = parse_methods(args.methods)
    if args.run_tag and "tesseract" in methods:
        raise SystemExit("--run-tag is for gemini only (use --methods gemini --run-tag r2|r3)")

    config = setup()
    os.environ["GEMINI_MODELS"] = config["gemini_model"]

    import httpx
    from f1_prepare import ocr_fallback, vlm

    if "gemini" in methods and vlm.mode() != "gemini":
        raise SystemExit(f"Aborting: vlm.mode() is {vlm.mode()!r}, expected 'gemini'")

    last_usage = install_token_logger(vlm)
    executable = tesseract_executable()
    tess_ver = tesseract_version(executable)
    write_environment(config, executable)

    images = load_target_images(args.source, args.labels, args.subset, args.limit)
    print(f"Running methods={methods} on {len(images)} image(s) (run_tag={args.run_tag})")

    for image in images:
        img_bytes = (DATA / image).read_bytes()
        fname = image.replace("/", "__") + ".json"

        for method in methods:
            method_dir = f"gemini_{args.run_tag}" if (method == "gemini" and args.run_tag) else method
            out_path = RESULTS / "raw" / method_dir / fname
            if out_path.exists():
                print(f"skipped {method_dir} {image}")
                continue

            started_at = datetime.now().astimezone().isoformat(timespec="seconds")

            if method == "gemini":
                vlm._results.items.clear()
                last_usage["data"] = None
                t0 = time.perf_counter()
                ok = True
                err_type = None
                err_msg = None
                drugs = []
                try:
                    drugs = [d.model_dump() for d in vlm._gemini(img_bytes)]
                except vlm.VLMQuota:
                    print("Gemini quota reached, re-run later")
                    sys.exit(2)
                except (vlm.VLMError, vlm.VLMUnavailable, httpx.HTTPError, TimeoutError) as e:
                    if is_transient(e):
                        print(f"Transient Gemini error ({type(e).__name__}: {e}), re-run later")
                        sys.exit(3)
                    ok = False
                    err_type = type(e).__name__
                    err_msg = str(e)
                elapsed = time.perf_counter() - t0

                save_json(
                    out_path,
                    {
                        "image": image,
                        "method": method_dir,
                        "model": config["gemini_model"],
                        "started_at": started_at,
                        "ok": ok,
                        "error_type": err_type,
                        "error_message": err_msg,
                        "seconds": [elapsed],
                        "usage": last_usage["data"],
                        "drugs": drugs,
                    },
                )
                print(f"wrote {method_dir} {image} ok={ok} ({elapsed:.2f}s)")
                time.sleep(config["gemini_sleep_s"])

            else:
                runs = config["tesseract_runs"]
                seconds = []
                ok = True
                err_type = None
                err_msg = None
                drugs = []
                for idx in range(runs):
                    t0 = time.perf_counter()
                    run_ok = True
                    run_err_type = None
                    run_err_msg = None
                    run_drugs = []
                    try:
                        run_drugs = [d.model_dump() for d in ocr_fallback.read_ocr(img_bytes)]
                    except ocr_fallback.LayoutReview as e:
                        run_ok = False
                        run_err_type = "LayoutReview"
                        run_err_msg = str(e)
                    except vlm.VLMError as e:
                        run_ok = False
                        run_err_type = "OCRFailed"
                        run_err_msg = str(e)
                    seconds.append(time.perf_counter() - t0)
                    if idx == 0:
                        ok, err_type, err_msg, drugs = run_ok, run_err_type, run_err_msg, run_drugs

                text_seconds = []
                raw_text = None
                for idx in range(runs):
                    t0 = time.perf_counter()
                    txt = ocr_text(img_bytes)
                    text_seconds.append(time.perf_counter() - t0)
                    if idx == 0:
                        raw_text = txt

                save_json(
                    out_path,
                    {
                        "image": image,
                        "method": "tesseract",
                        "model": tess_ver,
                        "started_at": started_at,
                        "ok": ok,
                        "error_type": err_type,
                        "error_message": err_msg,
                        "seconds": seconds,
                        "ocr_text_seconds": text_seconds,
                        "ocr_text": raw_text,
                        "drugs": drugs,
                    },
                )
                print(f"wrote tesseract {image} ok={ok} err={err_type}")


if __name__ == "__main__":
    main()
