# Architecture, API & Setup

[← Back to README](../README.md)

## System Diagram

```text
┌───────────────────────────┐        HTTP POST /api/log        ┌────────────────────────────┐
│  React Dashboard          │ ───────────────────────────────► │  SentinelChain Go Server   │
│  (frontend/src/App.tsx)   │ ◄─────────────────────────────── │  (cmd/main.go)             │
│  - Login Attack Simulator │     GET /api/logs (2s poll)      │  - pkg/network/server.go   │
│  - Blockchain Ledger      │                                  │  - pkg/storage/*           │
└───────────────────────────┘                                  └────────────┬───────────────┘
                                                                            │
        ┌────────────────────────────────┬──────────────────────────────────┴───────────────┐
        ▼                                ▼                                                  ▼
┌───────────────────┐          ┌────────────────────────┐                        ┌──────────────────────┐
│ SQLite Ledger     │          │ Integrity Watcher      │                        │ Peer Replica(s)      │
│ (blockchain.db)   │ ◄─────── │ (500 ms poll ticker)   │                        │ (--read-only)        │
│                   │  reads   │ -> stderr log          │   POST /api/replica/log│ <- --bootstrap-from  │
│ Direct SQL tamper │          │ -> tamperChan          │ ─────────────────────► │ <- live block push   │
│ (tamper_simulator)│          │    ├─ stdout printer   │                        └──────────────────────┘
└───────────────────┘          │    └─ WS /ws/alerts    │
                               └────────────────────────┘
```

> `proto/schema.proto` defines gRPC services from the original design, but the runtime server implements **HTTP/JSON**, **WebSocket**, and **raw TCP JSON** (`--server grpc` falls through to `Unknown server type`).

---

## CLI Flags

| Flag | Default | Description |
| --- | --- | --- |
| `--server` | `http` | Server mode: `http` or `tcp` (`grpc` is not implemented) |
| `--port` | `:8080` | Bind address / port |
| `--peers` | `""` | Comma-separated peer base URLs to replicate newly inserted blocks to |
| `--bootstrap-from` | `""` | Comma-separated peer base URLs to sync existing blocks from at startup |
| `--read-only` | `false` | Reject direct writes to `POST /api/log` with HTTP `403`; accept replicated blocks on `/api/replica/log` |

---

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `POST` | `/api/log` | Append a new log block and synchronously replicate to configured `--peers` |
| `GET` | `/api/logs` | Return all blocks in ascending `id` order |
| `POST` | `/api/replica/log` | Accept a replicated block (idempotent; validates `hash` and `prev_hash` chain tip) |
| `GET` | `/api/health` | Node status, `read_only` flag, and configured `peer_count` |
| `GET` | `/api/peer-status` | Probe each configured peer's `/api/health` (fallback `/api/logs`) and report latency |
| `WS` | `/ws/alerts` | Stream `TamperAlert` JSON messages as the integrity monitor detects mismatches |

### Example Requests

```bash
# Submit a log entry
curl -X POST http://localhost:8080/api/log \
  -H "Content-Type: application/json" \
  -d '{
    "timestamp": 1777879982894207882,
    "device_id": "soc-ws-01",
    "device_name": "SOC-Workstation-01",
    "source_ip": "192.168.1.10",
    "event_type": "AUTH_FAILURE",
    "severity": "WARNING",
    "message": "Failed login attempt for user admin"
  }'

# Read the full ledger
curl http://localhost:8080/api/logs

# Node health and peer connectivity
curl http://localhost:8080/api/health
curl http://localhost:8080/api/peer-status
```

---

## Two-Node Replication Setup

Start the **leader** pointing to the replica:

```bash
./bin/sentinelchain --server http --port :8080 --peers http://REPLICA_IP:8080
```

Start the **replica** in read-only mode and bootstrap from the leader:

```bash
./bin/sentinelchain --server http --port :8080 --read-only --bootstrap-from http://LEADER_IP:8080
```

Verify both nodes:

```bash
# Leader: expects "connected_peers": 1, "reachable": true
curl http://LEADER_IP:8080/api/peer-status

# Replica: expects "status": "ok", "read_only": true
curl http://REPLICA_IP:8080/api/health
```

---

## Testing Tamper Detection

With the server running and at least 2 blocks in `blockchain.db`:

```bash
cd cmd/tamper_simulator
go build -o ../../bin/tamper_simulator .
cd ../..
./bin/tamper_simulator
```

The simulator modifies a random row (`id >= 2`) directly in SQLite, bypassing the API. Watch the server terminal (and `/ws/alerts`) report the mismatch within 500 ms.

> `cmd/tamper_simulator/go.mod` is a standalone module pinning `golang.org/x/sys v0.37.0` (the root `go.mod` resolves `v0.39.0`), so building it requires network access or matching module cache.

---

## Project Structure

```text
SentinelChain/
├── cmd/
│   ├── main.go                        # CLI flags, SQLite init, bootstrap, HTTP/TCP launch
│   ├── client/main.go                 # Sample HTTP log submission client
│   └── tamper_simulator/              # Direct SQLite tamper script (standalone go.mod)
├── pkg/
│   ├── network/server.go              # HTTP API, WebSocket, TCP server, 500 ms IntegrityWatcher, replication
│   ├── pb/types.go                    # Go JSON structs (LogRequest, LogResponse, TamperAlert)
│   └── storage/                       # SQLite connection, schema migration, SHA-256 block hashing
├── frontend/                          # React 19 + TypeScript + Vite 8 + Tailwind CSS 4 dashboard
├── worker/                            # Optional Cloudflare Worker + D1 demo backend
├── docs/                              # Multi-page documentation (architecture, benchmarks, comparison, limitations)
├── benchmarks/
│   ├── benchmark.py                   # Stdlib reproducible benchmark suite
│   ├── plot_graphs.py                 # Plain matplotlib PNG graph generator
│   ├── generate_comparison_charts.py  # Stdlib SVG comparison chart generator
│   ├── results.json                   # Raw measured benchmark output
│   └── charts/                        # Generated SVG charts
├── proto/schema.proto                 # Original gRPC/Protobuf spec (not wired at runtime)
├── Dockerfile
├── railway.json
└── DEPLOY.md                          # See also RENDER.md and CLOUDFLARE.md
```

## Tech Stack

- **Backend:** Go 1.25+ (tested on 1.26.2), `modernc.org/sqlite v1.46.1`, `github.com/gorilla/websocket v1.5.3`, stdlib `crypto/sha256`
- **Frontend:** React 19, TypeScript 5.9, Vite 8, Tailwind CSS 4
- **Edge Demo (Optional):** Cloudflare Workers + D1 (`worker/index.ts`)
- **Benchmarks & Plots:** Python 3 stdlib (`benchmarks/benchmark.py`) + plain `matplotlib` (`benchmarks/plot_graphs.py`)
