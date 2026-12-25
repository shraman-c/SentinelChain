# Known Limitations & Engineering Notes

[← Back to README](../README.md)

These findings come directly from code review and benchmark runs:

1. **Concurrent writes trigger `SQLITE_BUSY`:** `pkg/storage/database.go` opens SQLite without WAL mode, `busy_timeout`, or `SetMaxOpenConns(1)`, and `LogHandler.mu` in `pkg/network/server.go` is never locked around `GetLastBlock()` + `InsertBlock()`. Under load this produced **37.0%–98.5%** write failures (2–8 workers).
2. **Competing `tamperChan` consumers:** Both the stdout logger (`cmd/main.go`) and `/ws/alerts` (`pkg/network/server.go`) read from the same un-broadcasted Go channel instead of a pub/sub broadcaster. Across 20 middle-block tamper trials (2 alerts per tick), **20 alerts went to WebSocket and 20 went to stdout** — so single-alert tampers can be missed by WebSocket clients.
3. **Dashboard UI vs. backend WebSocket:** `frontend/src/App.tsx` currently polls `GET /api/logs` every 2 seconds and does not connect to `/ws/alerts` or trigger the `.tamper-flash` CSS animation in `index.css`.
4. **Cloudflare Worker (`worker/index.ts`) uses a non-cryptographic demo hash:** Unlike the Go backend (`crypto/sha256`), the D1 Worker computes a 32-bit rolling hash expanded to 64 hex chars and omits `device_id`, `device_name`, integrity watching, and replication.
5. **Unbounded scans & API responses:** The integrity watcher calls `GetAllBlocks()` every 500 ms (`O(n)`), and `GET /api/logs` has no pagination (2.16 MB per response at 5,000 blocks).
6. **Integrity blind spots:** Deleting the *last* block (no successor referencing its hash) or mutating block 1 when it is the *only* block (`len(blocks) <= 1`) is not detected.
7. **Security hardening pending:** No authentication on HTTP endpoints, `CheckOrigin` returns `true` for all WebSocket origins, and no HTTP CORS headers are set on the Go server itself (dev relies on the Vite proxy).
8. **Conditional hash format:** `ComputeHash` in `pkg/storage/block.go` omits `device_id`/`device_name` when both are empty and includes them otherwise.
9. **Standalone `tamper_simulator` module:** `cmd/tamper_simulator/go.mod` pins `golang.org/x/sys v0.37.0`, whereas the root `go.mod` uses `v0.39.0`.
10. **No Go unit tests yet:** `go test ./...` passes with `[no test files]` across all packages.
