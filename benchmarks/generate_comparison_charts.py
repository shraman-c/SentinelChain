#!/usr/bin/env python3
"""
Generate log-scale industry comparison SVG charts combining measured
SentinelChain results from benchmarks/results.json with cited published
parameters/benchmarks from official documentation.
"""

import json
import math
from pathlib import Path


def generate_detection_latency_chart(results: dict, out_path: Path) -> None:
    sc_mean_s = results["tamper_detection_latency"]["summary"]["mean_ms"] / 1000.0
    sc_max_s = results["tamper_detection_latency"]["summary"]["max_ms"] / 1000.0

    # (label, value_seconds, display_text, color, note)
    rows = [
        ("SentinelChain (measured mean)", sc_mean_s, f"{sc_mean_s*1000:.0f} ms", "#22d3ee", "500 ms local poll"),
        ("SentinelChain (measured max)", sc_max_s, f"{sc_max_s*1000:.0f} ms", "#06b6d4", "20/20 trials &lt; 500 ms"),
        ("Ethereum L1 Block Slot", 12.0, "12 s", "#a78bfa", "Finality: ~13-15 min"),
        ("Bitcoin Target Block Time", 600.0, "10 min (600 s)", "#f59e0b", "6-conf: ~60 min"),
        ("AWS CloudTrail Digest", 3600.0, "1 hr (3,600 s)", "#fb923c", "Hourly SHA-256 digest"),
        ("Wazuh FIM (syscheck default)", 43200.0, "12 hr (43,200 s)", "#f87171", "Default scheduled scan"),
    ]

    w, h = 800, 360
    pad_l, pad_r, pad_t, pad_b = 225, 160, 68, 52
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b

    min_exp, max_exp = -1, 5  # 0.1s to 100,000s

    def x_pos(sec: float) -> float:
        exp = max(min_exp, min(max_exp, math.log10(sec)))
        return pad_l + ((exp - min_exp) / (max_exp - min_exp)) * pw

    ticks = [
        (0.1, "0.1s"),
        (1, "1s"),
        (10, "10s"),
        (60, "1m"),
        (600, "10m"),
        (3600, "1h"),
        (43200, "12h"),
        (100000, "28h"),
    ]

    grid = []
    for val, lbl in ticks:
        x = x_pos(val)
        grid.append(f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{pad_t + ph}" stroke="#1f2937" stroke-width="1"/>')
        grid.append(f'<text x="{x:.1f}" y="{pad_t + ph + 18}" text-anchor="middle" fill="#9ca3af" font-size="10">{lbl}</text>')

    bars = []
    row_h = ph / len(rows)
    bh = row_h * 0.56
    for i, (label, val, disp, color, note) in enumerate(rows):
        cy = pad_t + i * row_h + row_h / 2
        y = cy - bh / 2
        x1 = x_pos(val)
        bw = max(4.0, x1 - pad_l)
        bars.append(f'<text x="{pad_l - 12}" y="{cy + 4:.1f}" text-anchor="end" fill="#e5e7eb" font-size="11.5" font-weight="500">{label}</text>')
        bars.append(f'<rect x="{pad_l}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="4" fill="{color}" opacity="0.9"/>')
        bars.append(f'<text x="{pad_l + bw + 8:.1f}" y="{cy + 1:.1f}" fill="#f9fafb" font-size="11" font-weight="600">{disp}</text>')
        bars.append(f'<text x="{pad_l + bw + 8:.1f}" y="{cy + 14:.1f}" fill="#9ca3af" font-size="9.5">{note}</text>')

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Inter, Segoe UI, Arial, sans-serif">
  <rect width="{w}" height="{h}" rx="10" fill="#0a0e17" stroke="#1f2937"/>
  <text x="24" y="30" fill="#f9fafb" font-size="15" font-weight="600">Integrity Verification / Block Interval vs. Industry Systems (Log Scale)</text>
  <text x="24" y="49" fill="#9ca3af" font-size="11">Lower is faster detection/check cadence. Systems differ in scope (single-node log chain vs. distributed consensus / cloud audit).</text>
  {"".join(grid)}
  {"".join(bars)}
  <text x="{pad_l + pw/2:.1f}" y="{h - 12}" text-anchor="middle" fill="#9ca3af" font-size="11">Time Interval (log10 scale, seconds)</text>
</svg>'''
    out_path.write_text(svg, encoding="utf-8")


def generate_throughput_comparison_chart(results: dict, out_path: Path) -> None:
    tp = results["throughput_concurrency"]
    sc_1w = tp["seq_1w_200"]["throughput_rps"]
    sc_8w = tp["conc_8w_200"]["throughput_rps"]

    # (label, value_tps, display_text, color, note)
    rows = [
        ("Bitcoin L1 (avg live)", 7.0, "~3-8 tx/s", "#f59e0b", "PoW, ~10 min blocks"),
        ("SentinelChain (8 workers*)", sc_8w, f"{sc_8w:.1f} req/s", "#f87171", "98.5% SQLITE_BUSY"),
        ("Ethereum L1 (avg live)", 20.0, "~15-25 tx/s", "#a78bfa", "PoS, 12 s blocks"),
        ("SQLite FAQ (1 tx/row, HDD)", 60.0, "~60 tx/s", "#94a3b8", "Implicit fsync/insert"),
        ("SentinelChain (1 worker)", sc_1w, f"{sc_1w:.1f} req/s", "#22d3ee", "0% errors, HTTP+fsync"),
        ("Hyperledger Fabric (Caliper)", 1250.0, "~1,000-1,500 TPS", "#34d399", "Tuned Raft, batched"),
        ("immudb (official embedded)", 1500000.0, "1.2-1.8M/s", "#10b981", "In-proc, batch=1,000"),
    ]

    w, h = 800, 390
    pad_l, pad_r, pad_t, pad_b = 215, 165, 68, 54
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b

    min_exp, max_exp = 0, 6.5  # 1 to ~3.16M tx/s

    def x_pos(val: float) -> float:
        exp = max(min_exp, min(max_exp, math.log10(val)))
        return pad_l + ((exp - min_exp) / (max_exp - min_exp)) * pw

    ticks = [
        (1, "1"),
        (10, "10"),
        (100, "100"),
        (1000, "1K"),
        (10000, "10K"),
        (100000, "100K"),
        (1000000, "1M"),
    ]

    grid = []
    for val, lbl in ticks:
        x = x_pos(val)
        grid.append(f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{pad_t + ph}" stroke="#1f2937" stroke-width="1"/>')
        grid.append(f'<text x="{x:.1f}" y="{pad_t + ph + 18}" text-anchor="middle" fill="#9ca3af" font-size="10">{lbl}/s</text>')

    bars = []
    row_h = ph / len(rows)
    bh = row_h * 0.56
    for i, (label, val, disp, color, note) in enumerate(rows):
        cy = pad_t + i * row_h + row_h / 2
        y = cy - bh / 2
        x1 = x_pos(val)
        bw = max(4.0, x1 - pad_l)
        bars.append(f'<text x="{pad_l - 12}" y="{cy + 4:.1f}" text-anchor="end" fill="#e5e7eb" font-size="11.5" font-weight="500">{label}</text>')
        bars.append(f'<rect x="{pad_l}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="4" fill="{color}" opacity="0.9"/>')
        bars.append(f'<text x="{pad_l + bw + 8:.1f}" y="{cy + 1:.1f}" fill="#f9fafb" font-size="11" font-weight="600">{disp}</text>')
        bars.append(f'<text x="{pad_l + bw + 8:.1f}" y="{cy + 14:.1f}" fill="#9ca3af" font-size="9.5">{note}</text>')

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Inter, Segoe UI, Arial, sans-serif">
  <rect width="{w}" height="{h}" rx="10" fill="#0a0e17" stroke="#1f2937"/>
  <text x="24" y="30" fill="#f9fafb" font-size="15" font-weight="600">Write Throughput: SentinelChain vs. Published Reference Figures (Log Scale)</text>
  <text x="24" y="49" fill="#9ca3af" font-size="11">Order-of-magnitude context only: hardware, batching, network, and consensus models differ. *Without WAL/write mutex.</text>
  {"".join(grid)}
  {"".join(bars)}
  <text x="{pad_l + pw/2:.1f}" y="{h - 12}" text-anchor="middle" fill="#9ca3af" font-size="11">Throughput (log10 scale, writes or transactions per second)</text>
</svg>'''
    out_path.write_text(svg, encoding="utf-8")


def main() -> int:
    results = json.loads(Path("benchmarks/results.json").read_text(encoding="utf-8"))
    charts_dir = Path("benchmarks/charts")
    charts_dir.mkdir(parents=True, exist_ok=True)

    generate_detection_latency_chart(results, charts_dir / "industry_detection_latency.svg")
    generate_throughput_comparison_chart(results, charts_dir / "industry_throughput.svg")
    print("Generated industry comparison SVG charts successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
