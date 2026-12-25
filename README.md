# SentinelChain

A lightweight, private SHA-256 hash-chained ledger in Go for SIEM log storage and sub-second tamper detection, backed by pure-Go SQLite (`modernc.org/sqlite`), optional leader–replica replication, and a React + Vite dashboard.

![Go](https://img.shields.io/badge/Go-1.25%2B-00ADD8?style=flat&logo=go)
![React](https://img.shields.io/badge/React-19-61DAFB?style=flat&logo=react)
![SQLite](https://img.shields.io/badge/SQLite-modernc%20%28no%20CGO%29-003B57?style=flat&logo=sqlite)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)

---

## Key Features

- **Cryptographic Log Chaining** — Appends logs to SQLite linked by SHA-256 `prev_hash` / `hash` pointers (no CGO required).
- **Sub-Second Tamper Detection** — Background goroutine validates the chain every **500 ms** and emits alerts on mismatches.
- **Leader–Replica Mode** — Startup bootstrap sync (`--bootstrap-from`), `--read-only` enforcement, and live block replication (`--peers`).
- **SIEM Control Room UI** — React 19 + TypeScript + Tailwind CSS dashboard with a Login Attack Simulator and live ledger view.
- **Reproducible Benchmarks** — Python suite and plain `matplotlib` plotting script included under [`benchmarks/`](benchmarks/).

---

## Quick Start

```bash
git clone https://github.com/shraman-c/SentinelChain.git
cd SentinelChain

# 1. Build and start the Go backend
go build -o bin/sentinelchain ./cmd
./bin/sentinelchain --server http --port :8080

# 2. Start the React dashboard (second terminal)
cd frontend
npm install
npm run dev:lan
```

Open [http://localhost:3000](http://localhost:3000). On Windows PowerShell, use `bin/sentinelchain.exe`.

---

## Headline Results

Measured on Windows 11 (12 threads, Go 1.26.2, 500 ms poll interval). See full tables, graphs, and industry comparisons in [`docs/benchmarks.md`](docs/benchmarks.md) and [`docs/comparison.md`](docs/comparison.md).

| Metric | Result |
| --- | --- |
| Tamper detection latency (20 trials, 100 blocks) | **20/20 detected** — mean **271.38 ms**, max **484.84 ms** |
| Sequential HTTP ingestion (1 worker, 200 reqs) | **85.61 req/s**, **0% errors**, median **5.13 ms** |
| Storage footprint (5,000 blocks) | **2.20 MiB** (**460.4 bytes/block**) |
| Leader–Replica replication | **10/10** bootstrap match, **20/20** live replicated (**9.90 ms** median) |

---

## Documentation

| Page | Contents |
| --- | --- |
| [**Architecture, API & Setup**](docs/architecture.md) | System diagram, CLI flags, API endpoints, two-node replication, tamper simulator, project structure, tech stack |
| [**Benchmark Results**](docs/benchmarks.md) | Latency, concurrency/`SQLITE_BUSY`, chain scaling, attack coverage, graphs, reproduction steps |
| [**Industry Comparisons**](docs/comparison.md) | Log-scale comparison charts & matrix vs. SQLite, immudb, AWS CloudTrail, Wazuh FIM, Hyperledger Fabric, Ethereum, Bitcoin |
| [**Known Limitations**](docs/limitations.md) | Engineering notes, concurrency bottleneck, `tamperChan` contention, security hardening gaps |
| [**Raw Report (`RESULTS.md`)**](RESULTS.md) | Complete 20-trial raw benchmark log |
| [**Deployment Guides**](DEPLOY.md) | Railway, Render ([RENDER.md](RENDER.md)), Cloudflare ([CLOUDFLARE.md](CLOUDFLARE.md)), and Docker |

---

## License

MIT License — Copyright (c) 2026 Shraman Chaudhuri.
