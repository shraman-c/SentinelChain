# Benchmark Results

[← Back to README](../README.md) · [Industry Comparison →](comparison.md)

Measured by [`benchmarks/benchmark.py`](../benchmarks/benchmark.py) against a freshly compiled `sentinelchain.exe` in isolated temporary directories (**Windows 11, 12 CPU threads, Go 1.26.2, Python 3.13.9, 500 ms integrity poll interval**). The repository's `blockchain.db` was not modified.

- Raw data: [`benchmarks/results.json`](../benchmarks/results.json)
- Extended trial-by-trial log: [`RESULTS.md`](../RESULTS.md)

---

## Summary

| Benchmark | Measured Result |
| --- | --- |
| **Tamper detection latency** (20 trials, 100 blocks) | **20/20 detected** — min **49.11 ms**, mean **271.38 ms**, median **285.04 ms**, p95 **460.72 ms**, max **484.84 ms** |
| **Tamper coverage** (8 attack vectors) | **6/6** detectable mutations & middle deletions caught (157–324 ms); **2** expected blind spots confirmed |
| **Sequential HTTP ingestion** (1 worker, 200 reqs) | **85.61 req/s**, **0% errors**, median **5.13 ms**, mean **11.55 ms**, p95 **29.91 ms**, chain valid |
| **Concurrent HTTP ingestion** (2 / 4 / 8 workers) | **74 / 166 / 197** `SQLITE_BUSY` errors out of 200 (**37.0% / 83.0% / 98.5%**) |
| **Storage footprint** (5,000 blocks) | **2.20 MiB** (**460.4 bytes/block**), `GET /api/logs` payload **2.16 MB** (**37.75 ms** mean) |
| **Leader–Replica replication** | **10/10** bootstrap match, **20/20** live replicated (**9.90 ms** median write+repl), RO reject **403**, bad-hash/fork reject **400** |
| **TCP ingestion smoke test** | **5.25 ms** round-trip, valid SHA-256 chain persisted |

---

## 1. Tamper Detection Latency

20 randomized direct SQLite `UPDATE` mutations (`message` + `event_type`) on a 100-block chain.

![Tamper Detection Latency](../benchmarks/charts/tamper_latency.png)

| Metric | Min | Mean | Median | p95 | p99 | Max | Std Dev |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Detection latency | 49.11 ms | 271.38 ms | 285.04 ms | 460.72 ms | 480.02 ms | 484.84 ms | 136.76 ms |

---

## 2. HTTP Ingestion Throughput & Concurrency

200 fresh `POST /api/log` requests per run across 1, 2, 4, and 8 workers.

![HTTP Ingestion Throughput and Concurrency](../benchmarks/charts/throughput_concurrency.png)

| Workers | Succeeded | `SQLITE_BUSY` Errors | Error Rate | Successful req/s | Median (ms) | p95 (ms) | Chain Valid |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| 1 (seq) | 200 / 200 | 0 | 0.0% | 85.61 | 5.13 | 29.91 | Yes |
| 2 | 126 / 200 | 74 | 37.0% | 140.55 | 5.60 | 26.77 | Yes |
| 4 | 34 / 200 | 166 | 83.0% | 90.81 | 6.20 | 29.33 | Yes |
| 8 | 3 / 200 | 197 | 98.5% | 11.93 | 10.67 | 13.65 | Yes |

---

## 3. Chain Scaling & Storage Footprint

![Chain Scaling](../benchmarks/charts/chain_scaling.png)

| Blocks | SQLite Size | Bytes/Block | `GET /api/logs` Payload | `GET /api/logs` Mean | Spot Tamper Detection |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 64.0 KiB | 655.4 | 41.7 KiB | 11.30 ms | 154.81 ms |
| 500 | 244.0 KiB | 499.7 | 209.8 KiB | 14.70 ms | 166.61 ms |
| 1,000 | 460.0 KiB | 471.0 | 420.0 KiB | 8.31 ms | 199.87 ms |
| 2,500 | 1.10 MiB | 462.0 | 1.03 MiB | 15.46 ms | 206.12 ms |
| 5,000 | 2.20 MiB | 460.4 | 2.11 MiB | 37.75 ms | 54.10 ms |

---

## 4. Tamper Coverage & Replication

- **Attack vectors detected (6/6):** `message`/`event_type` mutation, `log_timestamp` mutation, `prev_hash` mutation, stored `hash` mutation, genesis mutation (multi-block chain), and middle block deletion.
- **Confirmed blind spots (2/2):** tail block deletion and genesis mutation in a single-block chain (`len(blocks) <= 1`).
- **Leader–Replica checks:** 10/10 bootstrap hashes matched, direct `POST /api/log` to replica rejected with `403`, 20/20 live blocks replicated (median write+replication latency `9.90 ms`), duplicate replay returned `200`, forged hash and diverged `prev_hash` rejected with `400`.

---

## Reproducing Benchmarks & Plain Graphs

```bash
# Re-run the benchmark suite (Python stdlib only)
python benchmarks/benchmark.py --output benchmarks/results.json --charts-dir benchmarks/charts --trials 20

# Generate plain matplotlib PNG graphs locally (or paste the script into Google Colab)
pip install matplotlib
python benchmarks/plot_graphs.py
```

`benchmarks/plot_graphs.py` is self-contained for **Google Colab** (embeds the measured results, renders inline with `plt.show()`, saves 5 plain PNGs to `sentinelchain_plots/`, and auto-downloads a ZIP in Colab).
