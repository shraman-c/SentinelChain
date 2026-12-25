# SentinelChain Benchmark Graph Generator (Google Colab Ready)
# Paste this entire script into a single Google Colab cell and run it.
# Uses only standard matplotlib (no custom themes or special graphics).
# Optionally, if benchmarks/results.json exists locally, it loads from there;
# otherwise it uses the embedded measured results from this repository.

import json
import shutil
import sys
from pathlib import Path

import matplotlib.pyplot as plt


# Embedded measured results from benchmarks/results.json
# (Windows 11, 12 threads, Go 1.26.2, Python 3.13.9, 500 ms integrity poll interval)
EMBEDDED_RESULTS = {
    "tamper_detection_latency": {
        "summary": {
            "min_ms": 49.11,
            "max_ms": 484.84,
            "mean_ms": 271.38,
            "median_ms": 285.04,
            "p95_ms": 460.72,
        },
        "trials": [
            {"trial": 1, "latency_ms": 342.79, "detected": True},
            {"trial": 2, "latency_ms": 356.83, "detected": True},
            {"trial": 3, "latency_ms": 232.67, "detected": True},
            {"trial": 4, "latency_ms": 230.31, "detected": True},
            {"trial": 5, "latency_ms": 459.45, "detected": True},
            {"trial": 6, "latency_ms": 49.11, "detected": True},
            {"trial": 7, "latency_ms": 442.49, "detected": True},
            {"trial": 8, "latency_ms": 323.72, "detected": True},
            {"trial": 9, "latency_ms": 174.38, "detected": True},
            {"trial": 10, "latency_ms": 372.5, "detected": True},
            {"trial": 11, "latency_ms": 280.6, "detected": True},
            {"trial": 12, "latency_ms": 113.24, "detected": True},
            {"trial": 13, "latency_ms": 373.9, "detected": True},
            {"trial": 14, "latency_ms": 289.48, "detected": True},
            {"trial": 15, "latency_ms": 63.46, "detected": True},
            {"trial": 16, "latency_ms": 114.74, "detected": True},
            {"trial": 17, "latency_ms": 278.85, "detected": True},
            {"trial": 18, "latency_ms": 65.33, "detected": True},
            {"trial": 19, "latency_ms": 484.84, "detected": True},
            {"trial": 20, "latency_ms": 378.95, "detected": True},
        ],
    },
    "throughput_concurrency": {
        "seq_1w_200": {"total_requests": 200, "errors": 0, "throughput_rps": 85.61},
        "conc_2w_200": {"total_requests": 200, "errors": 74, "throughput_rps": 140.55},
        "conc_4w_200": {"total_requests": 200, "errors": 166, "throughput_rps": 90.81},
        "conc_8w_200": {"total_requests": 200, "errors": 197, "throughput_rps": 11.93},
    },
    "scaling_and_storage": [
        {"blocks": 100, "db_size_bytes": 65536, "api_logs_mean_ms": 11.3},
        {"blocks": 500, "db_size_bytes": 249856, "api_logs_mean_ms": 14.7},
        {"blocks": 1000, "db_size_bytes": 471040, "api_logs_mean_ms": 8.31},
        {"blocks": 2500, "db_size_bytes": 1155072, "api_logs_mean_ms": 15.46},
        {"blocks": 5000, "db_size_bytes": 2301952, "api_logs_mean_ms": 37.75},
    ],
}

OUT_DIR = Path("sentinelchain_plots")
RESULTS_PATH = Path("benchmarks/results.json")


def load_results() -> dict:
    if RESULTS_PATH.exists():
        print(f"Loaded results from {RESULTS_PATH}")
        return json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    print("Using embedded SentinelChain benchmark results.")
    return EMBEDDED_RESULTS


def finish_plot(fig: plt.Figure, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.show()
    plt.close(fig)


def plot_tamper_latency(results: dict, out_dir: Path) -> None:
    data = results["tamper_detection_latency"]
    trials = [t for t in data["trials"] if t.get("detected")]
    x = [t["trial"] for t in trials]
    y = [t["latency_ms"] for t in trials]
    mean_ms = data["summary"]["mean_ms"]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar(x, y, label="Measured latency")
    ax.axhline(mean_ms, linestyle="--", color="orange", label=f"Mean ({mean_ms:.1f} ms)")
    ax.axhline(500, linestyle=":", color="red", label="Poll interval (500 ms)")
    ax.set_title("Tamper Detection Latency (20 Trials, 100 Blocks)")
    ax.set_xlabel("Trial Number")
    ax.set_ylabel("Latency (ms)")
    ax.set_xticks(x)
    ax.set_ylim(0, 560)
    ax.grid(axis="y", linestyle="-", alpha=0.3)
    ax.legend()
    finish_plot(fig, out_dir / "tamper_latency.png")


def plot_throughput_concurrency(results: dict, out_dir: Path) -> None:
    tp = results["throughput_concurrency"]
    keys = ["seq_1w_200", "conc_2w_200", "conc_4w_200", "conc_8w_200"]
    labels = ["1 worker", "2 workers", "4 workers", "8 workers"]
    rps = [tp[k]["throughput_rps"] for k in keys]
    error_pct = [100.0 * tp[k]["errors"] / tp[k]["total_requests"] for k in keys]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.5, 4))

    ax1.bar(labels, rps)
    ax1.set_title("Successful Throughput")
    ax1.set_ylabel("Requests / second")
    ax1.grid(axis="y", linestyle="-", alpha=0.3)
    for i, val in enumerate(rps):
        ax1.text(i, val + 2, f"{val:.1f}", ha="center", va="bottom", fontsize=9)

    ax2.bar(labels, error_pct, color="tab:red")
    ax2.set_title("SQLITE_BUSY Error Rate")
    ax2.set_ylabel("Failed Requests (%)")
    ax2.set_ylim(0, 110)
    ax2.grid(axis="y", linestyle="-", alpha=0.3)
    for i, val in enumerate(error_pct):
        ax2.text(i, val + 2, f"{val:.1f}%", ha="center", va="bottom", fontsize=9)

    fig.suptitle("HTTP Ingestion Under Concurrency (200 Requests per Run)")
    finish_plot(fig, out_dir / "throughput_concurrency.png")


def plot_chain_scaling(results: dict, out_dir: Path) -> None:
    sc = results["scaling_and_storage"]
    blocks = [r["blocks"] for r in sc]
    db_kb = [r["db_size_bytes"] / 1024.0 for r in sc]
    api_ms = [r["api_logs_mean_ms"] for r in sc]

    fig, ax1 = plt.subplots(figsize=(8, 4.5))
    ax2 = ax1.twinx()

    l1 = ax1.plot(blocks, db_kb, marker="o", color="tab:blue", label="SQLite DB size (KB)")
    l2 = ax2.plot(blocks, api_ms, marker="s", color="tab:orange", label="GET /api/logs mean (ms)")

    ax1.set_title("Chain Scaling: Storage Size and Read Latency")
    ax1.set_xlabel("Total Blocks")
    ax1.set_ylabel("SQLite DB Size (KB)", color="tab:blue")
    ax2.set_ylabel("GET /api/logs Mean Latency (ms)", color="tab:orange")
    ax1.grid(True, linestyle="-", alpha=0.3)

    lines = l1 + l2
    labels = [line.get_label() for line in lines]
    ax1.legend(lines, labels, loc="upper left")
    finish_plot(fig, out_dir / "chain_scaling.png")


def plot_industry_detection_latency(results: dict, out_dir: Path) -> None:
    sc_mean_s = results["tamper_detection_latency"]["summary"]["mean_ms"] / 1000.0
    sc_max_s = results["tamper_detection_latency"]["summary"]["max_ms"] / 1000.0

    labels = [
        "SentinelChain (mean)",
        "SentinelChain (max)",
        "Ethereum L1 slot",
        "Bitcoin block target",
        "AWS CloudTrail digest",
        "Wazuh FIM default",
    ]
    values_s = [sc_mean_s, sc_max_s, 12.0, 600.0, 3600.0, 43200.0]

    fig, ax = plt.subplots(figsize=(8.5, 4.5))
    y_pos = list(range(len(labels)))
    ax.barh(y_pos, values_s)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_title("Integrity Check / Block Interval (Log Scale)")
    ax.set_xlabel("Seconds (log scale, lower is faster)")
    ax.grid(axis="x", linestyle="-", alpha=0.3)

    for i, v in enumerate(values_s):
        text = f"{v * 1000:.0f} ms" if v < 1 else f"{v:g} s"
        ax.text(v * 1.15, i, text, va="center", fontsize=9)

    ax.set_xlim(0.1, 200000)
    finish_plot(fig, out_dir / "industry_detection_latency.png")


def plot_industry_throughput(results: dict, out_dir: Path) -> None:
    tp = results["throughput_concurrency"]
    sc_1w = tp["seq_1w_200"]["throughput_rps"]
    sc_8w = tp["conc_8w_200"]["throughput_rps"]

    labels = [
        "Bitcoin L1 (avg live)",
        "SentinelChain (8 workers*)",
        "Ethereum L1 (avg live)",
        "SQLite FAQ (HDD, 1 tx/row)",
        "SentinelChain (1 worker)",
        "Hyperledger Fabric (typical)",
        "immudb (embedded, batched)",
    ]
    values = [7.0, sc_8w, 20.0, 60.0, sc_1w, 1250.0, 1500000.0]

    fig, ax = plt.subplots(figsize=(8.5, 4.8))
    y_pos = list(range(len(labels)))
    ax.barh(y_pos, values)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_title("Write Throughput Comparison (Log Scale, Published Reference Figures)")
    ax.set_xlabel("Writes / transactions per second (log scale)")
    ax.grid(axis="x", linestyle="-", alpha=0.3)

    text_labels = [
        "~3-8 tx/s",
        f"{sc_8w:.1f} req/s (98.5% err)",
        "~15-25 tx/s",
        "~60 tx/s",
        f"{sc_1w:.1f} req/s",
        "~1,000-1,500 TPS",
        "1.2-1.8M/s",
    ]
    for i, (v, txt) in enumerate(zip(values, text_labels)):
        ax.text(v * 1.18, i, txt, va="center", fontsize=8.5)

    ax.set_xlim(1, 20000000)
    finish_plot(fig, out_dir / "industry_throughput.png")


def main() -> None:
    results = load_results()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    plot_tamper_latency(results, OUT_DIR)
    plot_throughput_concurrency(results, OUT_DIR)
    plot_chain_scaling(results, OUT_DIR)
    plot_industry_detection_latency(results, OUT_DIR)
    plot_industry_throughput(results, OUT_DIR)

    print(f"Saved 5 PNG graphs to {OUT_DIR}/")

    # Automatically zip and download when running inside Google Colab
    if "google.colab" in sys.modules:
        from google.colab import files

        zip_path = shutil.make_archive("sentinelchain_plots", "zip", root_dir=OUT_DIR)
        files.download(zip_path)
        print(f"Triggered download: {zip_path}")


if __name__ == "__main__":
    main()
