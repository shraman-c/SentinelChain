# SentinelChain — Empirical Results & Benchmark Report

> Generated on **2026-12-25** by [`benchmarks/benchmark.py`](benchmarks/benchmark.py) against a freshly compiled `sentinelchain.exe` running in isolated temporary directories (`blockchain.db` in the repository root was not modified).
>
> Raw structured data: [`benchmarks/results.json`](benchmarks/results.json)

## Test Environment

| Property | Value |
| --- | --- |
| OS | Windows-11-10.0.26300-SP0 |
| CPU Threads | 12 |
| Go Toolchain | `go version go1.26.2 windows/amd64` |
| Python | `3.13.9` (stdlib only — no third-party packages) |
| Storage Driver | `modernc.org/sqlite v1.46.1` (pure Go, no CGO) |
| Integrity Poll Interval | 500 ms |

---

## Executive Summary

| Evaluation Area | Key Result |
| --- | --- |
| Tamper detection latency (20 trials, 100 blocks) | **20/20 detected** — min **49.11 ms**, mean **271.38 ms**, median **285.04 ms**, p95 **460.72 ms**, max **484.84 ms** |
| Tamper coverage (8 attack vectors) | **6/6** detectable mutations/deletions caught; **2** expected blind spots confirmed (tail deletion, solo-genesis mutation) |
| Sequential HTTP ingestion (1 worker, 200 reqs) | **85.61 req/s**, **0% errors**, median **5.13 ms**, mean **11.55 ms**, p95 **29.91 ms**, chain valid |
| Concurrent HTTP ingestion (2 / 4 / 8 workers) | **37% / 83% / 98.5% `SQLITE_BUSY` errors** (no WAL mode, no `busy_timeout`, unused `LogHandler.mu`) |
| Storage footprint (5,000 blocks) | **2.20 MiB** (**460.4 bytes/block**), `GET /api/logs` payload **2.16 MB** (**37.75 ms** mean) |
| Leader-Replica replication | Bootstrap **10/10** matched, live **20/20** replicated (**9.9 ms** median write+repl), RO reject **403**, bad-hash/fork reject **400** |
| TCP ingestion smoke test | **5.25 ms** round-trip, valid SHA-256 chain persisted |

---

## 1. Tamper Detection Latency

Twenty direct SQLite `UPDATE` mutations (`message = message || '_TAMPERED'`, `event_type = 'ATTACK'`) were executed across a 100-block chain with randomized jitter across the 500 ms ticker window. Each block was restored after detection before the next trial.

![Tamper Detection Latency](benchmarks/charts/tamper_latency.svg)

### Summary Statistics

| Metric | Value |
| --- | --- |
| Trials Detected | 20 / 20 (100%) |
| Minimum | 49.11 ms |
| Mean | 271.38 ms |
| Median | 285.04 ms |
| p95 | 460.72 ms |
| p99 | 480.02 ms |
| Maximum | 484.84 ms |
| Std Dev | 136.76 ms |
| Theoretical Uniform Mean (500 ms poll) | ~250.00 ms |

### Observed Alert Channel Contention

During every trial, mutating a middle block caused `validateChain()` to emit **two** alerts per tick (self-hash mismatch on block `i`, plus `prev_hash` mismatch on block `i+1`). Across all 20 trials:

- **WebSocket (`/ws/alerts`) received:** 20 alerts (1 per trial)
- **Console logger (`cmd/main.go`) received:** 20 alerts (1 per trial)

Because both goroutines consume from the same un-broadcasted `tamperChan`, Go delivers each alert to **only one** reader. Single-alert events (such as corrupting only a block's stored `hash` column) can therefore be printed to stdout and missed by a connected WebSocket client (or split across multiple WebSocket clients).

### Raw Trial Data

| Trial | Block ID | Alteration (ns) | Detection (ns) | Latency (ms) | WS Alerts | Stdout Alerts |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | `1798178985988326600` | `1798178986331114700` | 342.79 | 1 | 1 |
| 2 | 6 | `1798178986974010300` | `1798178987330837000` | 356.83 | 1 | 1 |
| 3 | 10 | `1798178988098460600` | `1798178988331128000` | 232.67 | 1 | 1 |
| 4 | 14 | `1798178989100682300` | `1798178989330988700` | 230.31 | 1 | 1 |
| 5 | 18 | `1798178990371903800` | `1798178990831353100` | 459.45 | 1 | 1 |
| 6 | 22 | `1798178991782759900` | `1798178991831872700` | 49.11 | 1 | 1 |
| 7 | 26 | `1798178992889311500` | `1798178993331799900` | 442.49 | 1 | 1 |
| 8 | 30 | `1798178994007644200` | `1798178994331367300` | 323.72 | 1 | 1 |
| 9 | 34 | `1798178995157196900` | `1798178995331572900` | 174.38 | 1 | 1 |
| 10 | 38 | `1798178995959072600` | `1798178996331575500` | 372.50 | 1 | 1 |
| 11 | 42 | `1798178997050949100` | `1798178997331547500` | 280.60 | 1 | 1 |
| 12 | 46 | `1798178998218555500` | `1798178998331791000` | 113.24 | 1 | 1 |
| 13 | 50 | `1798178998958071700` | `1798178999331974000` | 373.90 | 1 | 1 |
| 14 | 54 | `1798179000042367400` | `1798179000331850100` | 289.48 | 1 | 1 |
| 15 | 58 | `1798179001267710600` | `1798179001331169300` | 63.46 | 1 | 1 |
| 16 | 62 | `1798179002216606800` | `1798179002331351100` | 114.74 | 1 | 1 |
| 17 | 66 | `1798179003052020500` | `1798179003330867600` | 278.85 | 1 | 1 |
| 18 | 70 | `1798179004266425200` | `1798179004331756200` | 65.33 | 1 | 1 |
| 19 | 74 | `1798179005346188700` | `1798179005831027900` | 484.84 | 1 | 1 |
| 20 | 78 | `1798179006452551200` | `1798179006831501900` | 378.95 | 1 | 1 |

---

## 2. Tamper Detection Coverage

Eight direct SQLite attack vectors were tested against isolated chains:

| Attack Vector | Chain Size | Detected | Reported Block ID(s) | Latency (ms) | Notes |
| --- | ---: | :---: | :---: | ---: | --- |
| `message` + `event_type` mutation | 10 | Yes | 5, 6 | 157.45 | Self-hash + successor `prev_hash` mismatch |
| `log_timestamp` mutation | 10 | Yes | 5, 6 | 288.99 | Self-hash + successor `prev_hash` mismatch |
| `prev_hash` mutation | 10 | Yes | 5, 6 | 300.55 | Chain-link + self-hash mismatch |
| Stored `hash` mutation | 10 | Yes | 5 | 313.32 | Self-hash mismatch only (single alert) |
| Genesis block mutation (multi-block) | 10 | Yes | 2 | 252.53 | Caught indirectly via block 2 `prev_hash` check |
| Middle block deletion (ID 5) | 10 | Yes | 6 | 323.88 | Caught via block 6 `prev_hash` mismatch |
| Tail block deletion (ID 10) | 10 | **No** | — | — | Blind spot: no successor block or external anchor |
| Genesis mutation (single-block chain) | 1 | **No** | — | — | Blind spot: `validateChain()` returns early when `len <= 1` |

---

## 3. HTTP Log Ingestion Throughput & Concurrency

Each configuration sent 200 fresh HTTP `POST /api/log` requests (no keep-alive, matching `cmd/client`) against a clean instance. After each run, every block's SHA-256 hash and `prev_hash` link were verified directly in SQLite.

![HTTP Throughput and Concurrency](benchmarks/charts/throughput_concurrency.svg)

| Concurrency | Succeeded | Errors (`SQLITE_BUSY`) | Error Rate | Duration (s) | Successful req/s | Median (ms) | Mean (ms) | p95 (ms) | Chain Valid |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| 1 worker (seq) | 200 / 200 | 0 | 0.0% | 2.336 | 85.61 | 5.13 | 11.55 | 29.91 | Yes |
| 2 workers | 126 / 200 | 74 | 37.0% | 0.896 | 140.55 | 5.60 | 10.10 | 26.77 | Yes |
| 4 workers | 34 / 200 | 166 | 83.0% | 0.374 | 90.81 | 6.20 | 9.11 | 29.33 | Yes |
| 8 workers | 3 / 200 | 197 | 98.5% | 0.251 | 11.93 | 10.67 | 11.35 | 13.65 | Yes |

**Root cause:** `pkg/storage/database.go` opens SQLite with default connection pooling and no `WAL` mode or `busy_timeout`, and `LogHandler.mu` in `pkg/network/server.go` is never locked around `GetLastBlock()` + `InsertBlock()`. Because SQLite rejects conflicting writers with `database is locked (5) (SQLITE_BUSY)`, surviving rows stay hash-valid, but concurrent clients suffer severe write failures.

---

## 4. Chain Scaling & Storage Footprint

Valid hash-chained blocks were seeded up to 5,000 rows and measured for on-disk SQLite size, `GET /api/logs` payload/latency (mean of 5 requests), and a single spot-check tamper detection latency on the middle block.

![Chain Scaling](benchmarks/charts/chain_scaling.svg)

| Blocks | SQLite DB Size | Bytes / Block | `GET /api/logs` Payload | `GET /api/logs` Mean (ms) | Min–Max (ms) | Spot Tamper Detection (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 64.0 KiB | 655.4 | 41.7 KiB | 11.30 | 1.85–20.17 | 154.81 |
| 500 | 244.0 KiB | 499.7 | 209.8 KiB | 14.70 | 4.45–22.06 | 166.61 |
| 1,000 | 460.0 KiB | 471.0 | 420.0 KiB | 8.31 | 5.25–17.68 | 199.87 |
| 2,500 | 1.10 MiB | 462.0 | 1.03 MiB | 15.46 | 10.60–29.68 | 206.12 |
| 5,000 | 2.20 MiB | 460.4 | 2.11 MiB | 37.75 | 32.26–42.98 | 54.10 |

**Note:** Because `/api/logs` has no pagination and the React dashboard polls it every 2 seconds, a single open dashboard tab at 5,000 blocks transfers ~2.16 MB every 2 seconds (~1.08 MB/s).

---

## 5. Leader-Replica Replication Verification

A leader node (`--peers`) with 10 initial blocks and a read-only replica (`--read-only --bootstrap-from`) were run on separate localhost ports in isolated directories.

| Check | Result |
| --- | --- |
| Leader `GET /api/health` | `{"status": "ok", "read_only": false, "peer_count": 1}` |
| Replica `GET /api/health` | `{"status": "ok", "read_only": true, "peer_count": 0}` |
| Leader `GET /api/peer-status` | `connected_peers: 1`, `reachable: true`, `latency_ms: 1` |
| Bootstrap sync (10 blocks) | **10 / 10** hashes matched identically |
| Direct write to replica (`POST /api/log`) | Rejected with **HTTP 403** |
| Live replication (20 new blocks) | **20 / 20** replicated; **30 / 30** hashes matched |
| Leader write + sync replication latency | Min **8.92 ms**, median **9.90 ms**, mean **17.20 ms**, p95 **32.63 ms**, max **42.48 ms** |
| Idempotent replay (`POST /api/replica/log`) | **HTTP 200** — `"Replica block already exists"` |
| Forged hash injection (`POST /api/replica/log`) | Rejected with **HTTP 400** |
| Diverged `prev_hash` (`POST /api/replica/log`) | Rejected with **HTTP 400** |
| Replica SQLite chain verification | **Valid** (30 blocks) |

---

## 6. TCP Ingestion Smoke Test

- Command: `sentinelchain --server tcp --port :<port>`
- Round-trip latency: **5.25 ms**
- Response: `{"success": true, "hash": "b269d09cdf9ea4944bbad61814fe2b62c568863a7765dedcf114182bb4d66784", "message": "Log submitted successfully"}`
- SQLite verification: **Valid** (2 blocks including genesis)

---

## Reproducing These Results

```bash
python benchmarks/benchmark.py --output benchmarks/results.json --charts-dir benchmarks/charts --trials 20
```

Options:
- `--binary <path>`: use an already-built `sentinelchain` binary (otherwise uses `bin/sentinelchain[.exe]` or builds `./cmd` to a temp directory)
- `--trials <n>`: number of tamper-detection latency trials (default: `20`)
- `--output <path>`: output JSON path (default: `benchmarks/results.json`)
- `--charts-dir <path>`: output directory for generated SVG charts (default: `benchmarks/charts`)
