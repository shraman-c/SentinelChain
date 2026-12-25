#!/usr/bin/env python3
"""
SentinelChain reproducible benchmark & verification suite.

Uses only the Python standard library and runs every server instance inside
isolated temporary directories so the repository's blockchain.db is untouched.
"""

import argparse
import base64
import hashlib
import http.client
import json
import os
import platform
import random
import shutil
import socket
import sqlite3
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse


GENESIS_PREV_HASH = "0" * 64


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def compute_expected_hash(
    timestamp: int,
    device_id: str,
    device_name: str,
    source_ip: str,
    event_type: str,
    severity: str,
    message: str,
    prev_hash: str,
) -> str:
    """Matches pkg/storage/block.go ComputeHash exactly."""
    if device_id or device_name:
        data = f"{timestamp}{device_id}{device_name}{source_ip}{event_type}{severity}{message}{prev_hash}"
    else:
        data = f"{timestamp}{source_ip}{event_type}{severity}{message}{prev_hash}"
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def verify_sqlite_chain(db_path: Path) -> Dict[str, Any]:
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        rows = conn.execute(
            """
            SELECT id, log_timestamp, device_id, device_name, source_ip,
                   event_type, severity, message, prev_hash, hash
            FROM blocks ORDER BY id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    prev_hash_mismatches = []
    self_hash_mismatches = []
    for i, row in enumerate(rows):
        bid, ts, dev_id, dev_name, ip, ev, sev, msg, prev_h, stored_h = row
        expected_self = compute_expected_hash(ts, dev_id, dev_name, ip, ev, sev, msg, prev_h)
        if expected_self != stored_h:
            self_hash_mismatches.append(bid)
        if i == 0:
            if prev_h != GENESIS_PREV_HASH:
                prev_hash_mismatches.append(bid)
        else:
            prev_row = rows[i - 1]
            expected_prev = prev_row[9]
            if prev_h != expected_prev:
                prev_hash_mismatches.append(bid)

    return {
        "total_blocks": len(rows),
        "valid": len(prev_hash_mismatches) == 0 and len(self_hash_mismatches) == 0,
        "prev_hash_mismatches": prev_hash_mismatches,
        "self_hash_mismatches": self_hash_mismatches,
    }


def http_json(
    method: str,
    host: str,
    port: int,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    timeout: float = 10.0,
) -> Tuple[int, Any, float]:
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    t0 = time.perf_counter()
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = raw
        return resp.status, data, elapsed_ms
    finally:
        conn.close()


def wait_for_server(port: int, timeout_s: float = 10.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            code, _, _ = http_json("GET", "127.0.0.1", port, "/api/health", timeout=1.0)
            if code == 200:
                return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError(f"Server on port {port} did not become ready within {timeout_s}s")


def wait_for_tcp_port(port: int, timeout_s: float = 10.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"TCP port {port} did not open within {timeout_s}s")


class ServerProcess:
    def __init__(self, binary: Path, cwd: Path, args: List[str]):
        self.binary = binary
        self.cwd = cwd
        self.args = args
        self.proc: Optional[subprocess.Popen] = None
        self.stdout_lines: List[str] = []
        self.stderr_lines: List[str] = []
        self._lock = threading.Lock()
        self._alert_events: List[Dict[str, Any]] = []
        self._pending_alert: Dict[str, Any] = {}
        self._readers: List[threading.Thread] = []

    def start(self) -> None:
        self.proc = subprocess.Popen(
            [str(self.binary)] + self.args,
            cwd=str(self.cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        t_out = threading.Thread(target=self._read_stream, args=(self.proc.stdout, self.stdout_lines, True), daemon=True)
        t_err = threading.Thread(target=self._read_stream, args=(self.proc.stderr, self.stderr_lines, False), daemon=True)
        t_out.start()
        t_err.start()
        self._readers = [t_out, t_err]

    def _read_stream(self, stream: Any, target: List[str], parse_alerts: bool) -> None:
        for line in iter(stream.readline, ""):
            line = line.rstrip("\r\n")
            with self._lock:
                target.append(line)
                if parse_alerts:
                    if "Detected At:" in line:
                        try:
                            val = line.split("Detected At:", 1)[1].strip().split()[0]
                            self._pending_alert = {"detected_at": int(val), "source": "stdout"}
                        except ValueError:
                            pass
                    elif "Block ID:" in line and self._pending_alert:
                        try:
                            val = line.split("Block ID:", 1)[1].strip().split()[0]
                            self._pending_alert["tampered_block_id"] = int(val)
                        except ValueError:
                            pass
                    elif "Details:" in line and self._pending_alert:
                        self._pending_alert["details"] = line.split("Details:", 1)[1].strip()
                        self._alert_events.append(self._pending_alert)
                        self._pending_alert = {}
                else:
                    # stderr log from integrityWatcher: "TAMPER DETECTED! Block ID: X, Detected At: Y"
                    if "TAMPER DETECTED!" in line and "Block ID:" in line and "Detected At:" in line:
                        try:
                            part_id = line.split("Block ID:", 1)[1].split(",", 1)[0].strip()
                            part_ts = line.split("Detected At:", 1)[1].strip()
                            self._alert_events.append(
                                {
                                    "detected_at": int(part_ts),
                                    "tampered_block_id": int(part_id),
                                    "source": "stderr_log",
                                }
                            )
                        except ValueError:
                            pass

    def get_alerts_since(self, index: int) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._alert_events[index:])

    def alert_count(self) -> int:
        with self._lock:
            return len(self._alert_events)

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=3)
        for t in self._readers:
            t.join(timeout=1.0)


class SimpleWSClient:
    """Minimal stdlib RFC 6455 WebSocket text client for ws://127.0.0.1."""

    def __init__(self, host: str, port: int, path: str):
        self.host = host
        self.port = port
        self.path = path
        self.sock: Optional[socket.socket] = None
        self.messages: List[Dict[str, Any]] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=5.0)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake failed")
            buf += chunk
        header = buf.split(b"\r\n\r\n", 1)[0].decode("ascii", errors="replace")
        if "101" not in header.splitlines()[0]:
            raise RuntimeError(f"Unexpected WebSocket handshake response: {header}")
        sock.settimeout(0.25)
        self.sock = sock
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _recv_exact(self, n: int) -> bytes:
        assert self.sock is not None
        out = b""
        while len(out) < n:
            if self._stop.is_set():
                raise EOFError("stopped")
            try:
                chunk = self.sock.recv(n - len(out))
            except socket.timeout:
                continue
            if not chunk:
                raise EOFError("closed")
            out += chunk
        return out

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                b0, b1 = self._recv_exact(2)
                opcode = b0 & 0x0F
                masked = (b1 & 0x80) != 0
                length = b1 & 0x7F
                if length == 126:
                    length = struct.unpack("!H", self._recv_exact(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", self._recv_exact(8))[0]
                mask = self._recv_exact(4) if masked else b""
                payload = self._recv_exact(length)
                if masked:
                    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
                if opcode == 8:
                    break
                if opcode == 1:
                    msg = json.loads(payload.decode("utf-8"))
                    with self._lock:
                        self.messages.append(msg)
            except (EOFError, OSError, json.JSONDecodeError):
                break

    def get_messages_since(self, index: int) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.messages[index:])

    def message_count(self) -> int:
        with self._lock:
            return len(self.messages)

    def close(self) -> None:
        self._stop.set()
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=1.0)


def seed_logs_http(port: int, count: int) -> List[float]:
    devices = [
        ("soc-ws-01", "SOC-Workstation-01", "192.168.1.10"),
        ("soc-ws-02", "SOC-Workstation-02", "192.168.1.11"),
        ("finance-laptop", "Finance-Laptop", "192.168.1.20"),
        ("eng-desktop", "Engineering-Desktop", "192.168.1.30"),
        ("remote-tablet", "Remote-Tablet", "192.168.1.40"),
    ]
    events = [
        ("AUTH_FAILURE", "WARNING"),
        ("LOGIN_SUCCESS", "INFO"),
        ("BRUTE_FORCE_ATTEMPT", "CRITICAL"),
        ("PORT_SCAN", "ERROR"),
    ]
    latencies = []
    for i in range(count):
        dev_id, dev_name, ip = devices[i % len(devices)]
        ev, sev = events[i % len(events)]
        payload = {
            "timestamp": time.time_ns(),
            "device_id": dev_id,
            "device_name": dev_name,
            "source_ip": ip,
            "event_type": ev,
            "severity": sev,
            "message": f"Benchmark event {i+1} from {dev_name}",
        }
        code, _, ms = http_json("POST", "127.0.0.1", port, "/api/log", payload)
        if code != 200:
            raise RuntimeError(f"Failed seeding log {i+1}: HTTP {code}")
        latencies.append(ms)
    return latencies


def seed_logs_sqlite_direct(db_path: Path, count: int) -> None:
    """Appends valid hash-chained blocks directly to SQLite for fast large-chain setup."""
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        row = conn.execute("SELECT hash FROM blocks ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = row[0] if row else GENESIS_PREV_HASH
        devices = [
            ("soc-ws-01", "SOC-Workstation-01", "192.168.1.10"),
            ("finance-laptop", "Finance-Laptop", "192.168.1.20"),
            ("eng-desktop", "Engineering-Desktop", "192.168.1.30"),
        ]
        events = [("AUTH_FAILURE", "WARNING"), ("LOGIN_SUCCESS", "INFO"), ("BRUTE_FORCE_ATTEMPT", "CRITICAL")]
        batch = []
        base_ts = time.time_ns()
        for i in range(count):
            dev_id, dev_name, ip = devices[i % len(devices)]
            ev, sev = events[i % len(events)]
            ts = base_ts + i * 1000
            msg = f"Scaling benchmark log #{i+1} from {dev_name}"
            h = compute_expected_hash(ts, dev_id, dev_name, ip, ev, sev, msg, prev_hash)
            batch.append((ts, dev_id, dev_name, ip, ev, sev, msg, prev_hash, h, ts))
            prev_hash = h
        conn.executemany(
            """
            INSERT INTO blocks (log_timestamp, device_id, device_name, source_ip, event_type, severity, message, prev_hash, hash, inserted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
        conn.commit()
    finally:
        conn.close()


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return s[f]
    return s[f] + (s[c] - s[f]) * (k - f)


def summarize_ms(values: List[float]) -> Dict[str, float]:
    return {
        "count": len(values),
        "min_ms": round(min(values), 2),
        "max_ms": round(max(values), 2),
        "mean_ms": round(statistics.mean(values), 2),
        "median_ms": round(statistics.median(values), 2),
        "p95_ms": round(percentile(values, 95), 2),
        "p99_ms": round(percentile(values, 99), 2),
        "stddev_ms": round(statistics.stdev(values), 2) if len(values) > 1 else 0.0,
    }


def wait_for_alert_for_block(
    srv: ServerProcess,
    ws: SimpleWSClient,
    srv_idx: int,
    ws_idx: int,
    block_id: int,
    timeout_s: float = 2.0,
) -> Optional[Dict[str, Any]]:
    """Waits for the first alert matching block_id from stderr_log (guaranteed emitted on every detection)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        # Check stderr log first because it is logged unconditionally before tamperChan fan-out.
        for ev in srv.get_alerts_since(srv_idx):
            if ev.get("source") == "stderr_log" and ev.get("tampered_block_id") == block_id:
                return ev
        for ev in ws.get_messages_since(ws_idx):
            if ev.get("tampered_block_id") == block_id:
                return {"detected_at": ev["detected_at"], "tampered_block_id": ev["tampered_block_id"], "source": "ws"}
        time.sleep(0.005)
    return None


def test_tamper_detection_latency(binary: Path, work_dir: Path, trials: int = 20) -> Dict[str, Any]:
    print(f"[1/6] Running tamper detection latency ({trials} trials, 100 blocks)...")
    run_dir = work_dir / "tamper_latency"
    run_dir.mkdir(parents=True, exist_ok=True)
    port = find_free_port()
    srv = ServerProcess(binary, run_dir, ["--server", "http", "--port", f":{port}"])
    srv.start()
    ws = SimpleWSClient("127.0.0.1", port, "/ws/alerts")
    try:
        wait_for_server(port)
        seed_logs_http(port, 99)  # 1 genesis + 99 = 100 blocks
        ws.connect()
        time.sleep(0.1)

        db_path = run_dir / "blockchain.db"
        rng = random.Random(42)
        latencies_ms: List[float] = []
        raw_trials: List[Dict[str, Any]] = []
        ws_received_total = 0
        stdout_received_total = 0

        for t in range(trials):
            # Random delay across the 500ms polling window to avoid phase lock.
            time.sleep(rng.uniform(0.05, 0.55))
            block_id = 2 + (t * 4) % 95

            conn = sqlite3.connect(str(db_path), timeout=5.0)
            orig_msg, orig_ev = conn.execute(
                "SELECT message, event_type FROM blocks WHERE id = ?", (block_id,)
            ).fetchone()
            conn.close()

            srv_idx = srv.alert_count()
            ws_idx = ws.message_count()

            # Mutate directly in SQLite (same mechanism as cmd/tamper_simulator).
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            alt_ns = time.time_ns()
            conn.execute(
                "UPDATE blocks SET message = ?, event_type = ? WHERE id = ?",
                (orig_msg + "_TAMPERED", "ATTACK", block_id),
            )
            conn.commit()
            conn.close()

            ev = wait_for_alert_for_block(srv, ws, srv_idx, ws_idx, block_id, timeout_s=2.0)

            # Restore immediately so the chain returns clean before the next trial.
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            conn.execute(
                "UPDATE blocks SET message = ?, event_type = ? WHERE id = ?",
                (orig_msg, orig_ev, block_id),
            )
            conn.commit()
            conn.close()

            # Give the watcher a brief window to finish emitting the current tick's alerts.
            time.sleep(0.55)

            ws_msgs = [m for m in ws.get_messages_since(ws_idx) if m.get("tampered_block_id") in (block_id, block_id + 1)]
            out_msgs = [
                m for m in srv.get_alerts_since(srv_idx)
                if m.get("source") == "stdout" and m.get("tampered_block_id") in (block_id, block_id + 1)
            ]
            ws_received_total += len(ws_msgs)
            stdout_received_total += len(out_msgs)

            if ev is None:
                raw_trials.append({"trial": t + 1, "block_id": block_id, "detected": False})
                continue

            lat_ms = (ev["detected_at"] - alt_ns) / 1e6
            latencies_ms.append(lat_ms)
            raw_trials.append(
                {
                    "trial": t + 1,
                    "block_id": block_id,
                    "detected": True,
                    "alteration_ns": alt_ns,
                    "detection_ns": ev["detected_at"],
                    "latency_ms": round(lat_ms, 2),
                    "ws_alerts_this_trial": len(ws_msgs),
                    "stdout_alerts_this_trial": len(out_msgs),
                }
            )

        summary = summarize_ms(latencies_ms) if latencies_ms else {}
        return {
            "chain_blocks": 100,
            "polling_interval_ms": 500,
            "trials_requested": trials,
            "trials_detected": len(latencies_ms),
            "summary": summary,
            "channel_contention": {
                "ws_alerts_delivered": ws_received_total,
                "stdout_alerts_delivered": stdout_received_total,
                "note": "cmd/main.go console printer and /ws/alerts share one un-broadcasted tamperChan, splitting alerts between consumers.",
            },
            "trials": raw_trials,
        }
    finally:
        ws.close()
        srv.stop()


def test_tamper_coverage(binary: Path, work_dir: Path) -> List[Dict[str, Any]]:
    print("[2/6] Running tamper detection coverage (8 attack vectors)...")
    cases = [
        ("message_and_event_mutation", 10, "UPDATE blocks SET message = message || '_TAMPERED', event_type = 'ATTACK' WHERE id = 5", True),
        ("timestamp_mutation", 10, "UPDATE blocks SET log_timestamp = log_timestamp + 1 WHERE id = 5", True),
        ("prev_hash_mutation", 10, "UPDATE blocks SET prev_hash = 'deadbeef' || substr(prev_hash, 9) WHERE id = 5", True),
        ("stored_hash_mutation", 10, "UPDATE blocks SET hash = 'badc0de0' || substr(hash, 9) WHERE id = 5", True),
        ("genesis_block_mutation_multi", 10, "UPDATE blocks SET message = 'ALTERED_GENESIS' WHERE id = 1", True),
        ("middle_block_deletion", 10, "DELETE FROM blocks WHERE id = 5", True),
        ("tail_block_deletion", 10, "DELETE FROM blocks WHERE id = 10", False),
        ("genesis_mutation_single_block", 1, "UPDATE blocks SET message = 'ALTERED_SOLO_GENESIS' WHERE id = 1", False),
    ]
    results = []
    for name, block_count, sql, expected_detected in cases:
        case_dir = work_dir / f"coverage_{name}"
        case_dir.mkdir(parents=True, exist_ok=True)
        port = find_free_port()
        srv = ServerProcess(binary, case_dir, ["--server", "http", "--port", f":{port}"])
        srv.start()
        try:
            wait_for_server(port)
            if block_count > 1:
                seed_logs_http(port, block_count - 1)
            time.sleep(0.6)
            srv_idx = srv.alert_count()
            db_path = case_dir / "blockchain.db"
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            alt_ns = time.time_ns()
            conn.execute(sql)
            conn.commit()
            conn.close()

            deadline = time.time() + 1.5
            matched = []
            while time.time() < deadline:
                evs = [e for e in srv.get_alerts_since(srv_idx) if e.get("source") == "stderr_log"]
                if evs:
                    matched = evs
                    break
                time.sleep(0.02)

            detected = len(matched) > 0
            reported_ids = sorted(set(e["tampered_block_id"] for e in matched)) if detected else []
            first_lat = round((matched[0]["detected_at"] - alt_ns) / 1e6, 2) if detected else None
            results.append(
                {
                    "vector": name,
                    "chain_size": block_count,
                    "detected": detected,
                    "expected_detected": expected_detected,
                    "reported_block_ids": reported_ids,
                    "latency_ms": first_lat,
                }
            )
        finally:
            srv.stop()
    return results


def test_throughput_and_concurrency(binary: Path, work_dir: Path) -> Dict[str, Any]:
    print("[3/6] Running HTTP ingestion throughput & concurrency benchmarks...")
    configs = [
        ("seq_1w_200", 1, 200),
        ("conc_2w_200", 2, 200),
        ("conc_4w_200", 4, 200),
        ("conc_8w_200", 8, 200),
    ]
    out: Dict[str, Any] = {}
    for label, workers, total_reqs in configs:
        run_dir = work_dir / f"tp_{label}"
        run_dir.mkdir(parents=True, exist_ok=True)
        port = find_free_port()
        srv = ServerProcess(binary, run_dir, ["--server", "http", "--port", f":{port}"])
        srv.start()
        try:
            wait_for_server(port)
            latencies: List[float] = []
            errors = 0
            error_samples: List[str] = []
            lock = threading.Lock()

            def send_one(idx: int) -> None:
                nonlocal errors
                payload = {
                    "timestamp": time.time_ns(),
                    "device_id": f"bench-dev-{idx % 5}",
                    "device_name": f"Bench-Node-{idx % 5}",
                    "source_ip": f"10.0.0.{(idx % 250) + 1}",
                    "event_type": "AUTH_FAILURE" if idx % 2 else "LOGIN_SUCCESS",
                    "severity": "WARNING" if idx % 2 else "INFO",
                    "message": f"Throughput test log #{idx}",
                }
                try:
                    code, data, ms = http_json("POST", "127.0.0.1", port, "/api/log", payload, timeout=15.0)
                    with lock:
                        if code == 200:
                            latencies.append(ms)
                        else:
                            errors += 1
                            if len(error_samples) < 3:
                                error_samples.append(f"HTTP {code}: {str(data)[:120]}")
                except Exception as exc:
                    with lock:
                        errors += 1
                        if len(error_samples) < 3:
                            error_samples.append(str(exc)[:120])

            t0 = time.perf_counter()
            if workers == 1:
                for i in range(total_reqs):
                    send_one(i)
            else:
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = [ex.submit(send_one, i) for i in range(total_reqs)]
                    for f in as_completed(futs):
                        f.result()
            total_s = time.perf_counter() - t0
            integrity = verify_sqlite_chain(run_dir / "blockchain.db")

            out[label] = {
                "workers": workers,
                "total_requests": total_reqs,
                "succeeded": len(latencies),
                "errors": errors,
                "error_samples": error_samples,
                "duration_s": round(total_s, 3),
                "throughput_rps": round(len(latencies) / total_s, 2) if total_s > 0 else 0.0,
                "latency": summarize_ms(latencies) if latencies else {},
                "chain_integrity_after": integrity,
            }
        finally:
            srv.stop()
    return out


def test_scaling_and_storage(binary: Path, work_dir: Path) -> List[Dict[str, Any]]:
    print("[4/6] Running chain scaling & storage footprint benchmarks...")
    sizes = [100, 500, 1000, 2500, 5000]
    results = []
    for target_size in sizes:
        run_dir = work_dir / f"scale_{target_size}"
        run_dir.mkdir(parents=True, exist_ok=True)
        port = find_free_port()
        srv = ServerProcess(binary, run_dir, ["--server", "http", "--port", f":{port}"])
        srv.start()
        try:
            wait_for_server(port)
            db_path = run_dir / "blockchain.db"
            # 1 genesis block already created by server
            seed_logs_sqlite_direct(db_path, target_size - 1)
            time.sleep(0.7)  # allow at least one integrity scan cycle

            db_bytes = db_path.stat().st_size

            # Measure GET /api/logs over 5 requests
            api_ms = []
            payload_bytes = 0
            for _ in range(5):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15.0)
                t0 = time.perf_counter()
                conn.request("GET", "/api/logs")
                resp = conn.getresponse()
                raw = resp.read()
                api_ms.append((time.perf_counter() - t0) * 1000.0)
                payload_bytes = len(raw)
                conn.close()
                if resp.status != 200:
                    raise RuntimeError(f"GET /api/logs failed at {target_size}: HTTP {resp.status}")

            # Measure 1 tamper detection latency at this chain size (block near middle)
            target_id = target_size // 2
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            orig_msg = conn.execute("SELECT message FROM blocks WHERE id = ?", (target_id,)).fetchone()[0]
            srv_idx = srv.alert_count()
            alt_ns = time.time_ns()
            conn.execute("UPDATE blocks SET message = ? WHERE id = ?", (orig_msg + "_X", target_id))
            conn.commit()
            conn.close()

            deadline = time.time() + 3.0
            det_ms = None
            while time.time() < deadline:
                evs = [
                    e for e in srv.get_alerts_since(srv_idx)
                    if e.get("source") == "stderr_log" and e.get("tampered_block_id") == target_id
                ]
                if evs:
                    det_ms = round((evs[0]["detected_at"] - alt_ns) / 1e6, 2)
                    break
                time.sleep(0.01)

            results.append(
                {
                    "blocks": target_size,
                    "db_size_bytes": db_bytes,
                    "db_bytes_per_block": round(db_bytes / target_size, 1),
                    "api_logs_payload_bytes": payload_bytes,
                    "api_logs_mean_ms": round(statistics.mean(api_ms), 2),
                    "api_logs_min_ms": round(min(api_ms), 2),
                    "api_logs_max_ms": round(max(api_ms), 2),
                    "sample_tamper_detection_ms": det_ms,
                }
            )
        finally:
            srv.stop()
    return results


def test_replication(binary: Path, work_dir: Path) -> Dict[str, Any]:
    print("[5/6] Running leader-replica replication verification...")
    leader_dir = work_dir / "repl_leader"
    replica_dir = work_dir / "repl_replica"
    leader_dir.mkdir(parents=True, exist_ok=True)
    replica_dir.mkdir(parents=True, exist_ok=True)

    leader_port = find_free_port()
    replica_port = find_free_port()

    leader = ServerProcess(
        binary,
        leader_dir,
        ["--server", "http", "--port", f":{leader_port}", "--peers", f"http://127.0.0.1:{replica_port}"],
    )
    replica = None
    try:
        leader.start()
        wait_for_server(leader_port)

        # Seed 9 blocks before replica starts so we test bootstrap sync (10 blocks total with genesis).
        seed_logs_http(leader_port, 9)

        replica = ServerProcess(
            binary,
            replica_dir,
            [
                "--server", "http",
                "--port", f":{replica_port}",
                "--read-only",
                "--bootstrap-from", f"http://127.0.0.1:{leader_port}",
            ],
        )
        replica.start()
        wait_for_server(replica_port)

        _, leader_health, _ = http_json("GET", "127.0.0.1", leader_port, "/api/health")
        _, replica_health, _ = http_json("GET", "127.0.0.1", replica_port, "/api/health")
        _, peer_status, _ = http_json("GET", "127.0.0.1", leader_port, "/api/peer-status")

        _, leader_logs_pre, _ = http_json("GET", "127.0.0.1", leader_port, "/api/logs")
        _, replica_logs_pre, _ = http_json("GET", "127.0.0.1", replica_port, "/api/logs")
        bootstrap_match = [b["hash"] for b in leader_logs_pre] == [b["hash"] for b in replica_logs_pre]

        # Attempt direct write to read-only replica -> expect 403.
        ro_status, _, _ = http_json(
            "POST", "127.0.0.1", replica_port, "/api/log",
            {"timestamp": time.time_ns(), "source_ip": "10.0.0.9", "event_type": "TEST", "severity": "INFO", "message": "should fail"},
        )

        # Submit 20 live logs to leader and measure replicated write latency.
        repl_write_ms = seed_logs_http(leader_port, 20)
        _, leader_logs_post, _ = http_json("GET", "127.0.0.1", leader_port, "/api/logs")
        _, replica_logs_post, _ = http_json("GET", "127.0.0.1", replica_port, "/api/logs")
        live_match = [b["hash"] for b in leader_logs_post] == [b["hash"] for b in replica_logs_post]

        # Idempotent replay of the latest block -> expect 200 "already exists".
        last = leader_logs_post[-1]
        dup_status, dup_body, _ = http_json("POST", "127.0.0.1", replica_port, "/api/replica/log", last)

        # Bad hash injection -> expect 400.
        bad_hash = dict(last)
        bad_hash["hash"] = "0" * 64
        bad_hash["prev_hash"] = last["hash"]
        bad_hash["message"] = "forged"
        bad_hash_status, _, _ = http_json("POST", "127.0.0.1", replica_port, "/api/replica/log", bad_hash)

        # Diverged prev_hash -> expect 400.
        div_block = {
            "timestamp": time.time_ns(),
            "device_id": "rogue",
            "device_name": "Rogue",
            "source_ip": "10.9.9.9",
            "event_type": "TEST",
            "severity": "INFO",
            "message": "diverged",
            "prev_hash": "f" * 64,
        }
        div_block["hash"] = compute_expected_hash(
            div_block["timestamp"], div_block["device_id"], div_block["device_name"],
            div_block["source_ip"], div_block["event_type"], div_block["severity"],
            div_block["message"], div_block["prev_hash"],
        )
        div_status, _, _ = http_json("POST", "127.0.0.1", replica_port, "/api/replica/log", div_block)

        return {
            "leader_health": leader_health,
            "replica_health": replica_health,
            "peer_status": peer_status,
            "bootstrap_block_count": len(replica_logs_pre),
            "bootstrap_hashes_match": bootstrap_match,
            "read_only_reject_status": ro_status,
            "live_replicated_blocks": 20,
            "total_blocks_post": len(replica_logs_post),
            "live_hashes_match": live_match,
            "leader_write_with_replication_latency": summarize_ms(repl_write_ms),
            "idempotent_replay_status": dup_status,
            "idempotent_replay_message": dup_body.get("message") if isinstance(dup_body, dict) else str(dup_body),
            "bad_hash_reject_status": bad_hash_status,
            "diverged_prev_hash_reject_status": div_status,
            "replica_chain_valid": verify_sqlite_chain(replica_dir / "blockchain.db")["valid"],
        }
    finally:
        if replica:
            replica.stop()
        leader.stop()


def test_tcp_server(binary: Path, work_dir: Path) -> Dict[str, Any]:
    print("[6/6] Running TCP server smoke test...")
    run_dir = work_dir / "tcp_test"
    run_dir.mkdir(parents=True, exist_ok=True)
    port = find_free_port()
    srv = ServerProcess(binary, run_dir, ["--server", "tcp", "--port", f":{port}"])
    srv.start()
    try:
        wait_for_tcp_port(port)
        payload = {
            "timestamp": time.time_ns(),
            "device_id": "tcp-node-01",
            "device_name": "TCP-Sensor-01",
            "source_ip": "10.1.2.3",
            "event_type": "FIREWALL_DROP",
            "severity": "WARNING",
            "message": "Dropped suspicious SYN packet",
        }
        t0 = time.perf_counter()
        with socket.create_connection(("127.0.0.1", port), timeout=5.0) as s:
            s.sendall(json.dumps(payload).encode("utf-8"))
            resp_raw = s.recv(4096).decode("utf-8", errors="replace")
        ms = (time.perf_counter() - t0) * 1000.0
        resp = json.loads(resp_raw)
        integrity = verify_sqlite_chain(run_dir / "blockchain.db")
        return {
            "response": resp,
            "latency_ms": round(ms, 2),
            "chain_integrity": integrity,
        }
    finally:
        srv.stop()


def generate_svgs(results: Dict[str, Any], charts_dir: Path) -> None:
    charts_dir.mkdir(parents=True, exist_ok=True)

    # 1. Tamper detection latency bar chart
    lat_data = results["tamper_detection_latency"]
    trials = [t for t in lat_data["trials"] if t.get("detected")]
    if trials:
        w, h = 760, 340
        pad_l, pad_r, pad_t, pad_b = 64, 30, 50, 52
        pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
        max_y = max(550.0, max(t["latency_ms"] for t in trials) * 1.1)
        mean_ms = lat_data["summary"]["mean_ms"]

        bars = []
        bw = pw / len(trials) * 0.72
        step = pw / len(trials)
        for i, t in enumerate(trials):
            bh = (t["latency_ms"] / max_y) * ph
            x = pad_l + i * step + (step - bw) / 2
            y = pad_t + ph - bh
            color = "#22d3ee" if t["latency_ms"] <= 500 else "#f87171"
            bars.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{color}" opacity="0.88">'
                f'<title>Trial {t["trial"]} (Block {t["block_id"]}): {t["latency_ms"]} ms</title></rect>'
            )
            bars.append(
                f'<text x="{x + bw/2:.1f}" y="{pad_t + ph + 16}" text-anchor="middle" fill="#9ca3af" font-size="10">{t["trial"]}</text>'
            )

        y_grid = []
        for val in [0, 100, 200, 300, 400, 500]:
            if val <= max_y:
                yg = pad_t + ph - (val / max_y) * ph
                y_grid.append(f'<line x1="{pad_l}" y1="{yg:.1f}" x2="{w - pad_r}" y2="{yg:.1f}" stroke="#1f2937" stroke-width="1"/>')
                y_grid.append(f'<text x="{pad_l - 8}" y="{yg + 4:.1f}" text-anchor="end" fill="#9ca3af" font-size="11">{val}ms</text>')

        y_500 = pad_t + ph - (500.0 / max_y) * ph
        y_mean = pad_t + ph - (mean_ms / max_y) * ph

        svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Inter, Segoe UI, Arial, sans-serif">
  <rect width="{w}" height="{h}" rx="10" fill="#0a0e17" stroke="#1f2937"/>
  <text x="{pad_l}" y="28" fill="#f9fafb" font-size="15" font-weight="600">Tamper Detection Latency ({len(trials)} Trials, 100-Block Chain)</text>
  {"".join(y_grid)}
  {"".join(bars)}
  <line x1="{pad_l}" y1="{y_mean:.1f}" x2="{w - pad_r}" y2="{y_mean:.1f}" stroke="#facc15" stroke-width="2" stroke-dasharray="6,4"/>
  <text x="{w - pad_r - 4}" y="{y_mean - 6:.1f}" text-anchor="end" fill="#facc15" font-size="11">Mean: {mean_ms} ms</text>
  <line x1="{pad_l}" y1="{y_500:.1f}" x2="{w - pad_r}" y2="{y_500:.1f}" stroke="#ef4444" stroke-width="1.5" stroke-dasharray="4,4"/>
  <text x="{w - pad_r - 4}" y="{y_500 - 6:.1f}" text-anchor="end" fill="#ef4444" font-size="11">500 ms poll interval</text>
  <text x="{pad_l + pw/2:.1f}" y="{h - 12}" text-anchor="middle" fill="#9ca3af" font-size="11">Trial Number</text>
</svg>'''
        (charts_dir / "tamper_latency.svg").write_text(svg, encoding="utf-8")

    # 2. Throughput vs Concurrency SVG
    tp = results["throughput_concurrency"]
    keys = ["seq_1w_200", "conc_2w_200", "conc_4w_200", "conc_8w_200"]
    labels = ["1 worker", "2 workers", "4 workers", "8 workers"]
    w, h = 760, 320
    pad_l, pad_r, pad_t, pad_b = 70, 30, 50, 62
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    max_rps = max(tp[k]["throughput_rps"] for k in keys) * 1.25 or 10.0

    parts = []
    step = pw / len(keys)
    bw = step * 0.48
    for i, (k, lbl) in enumerate(zip(keys, labels)):
        d = tp[k]
        rps = d["throughput_rps"]
        errs = d["errors"]
        bh = (rps / max_rps) * ph
        x = pad_l + i * step + (step - bw) / 2
        y = pad_t + ph - bh
        color = "#10b981" if errs == 0 else "#f59e0b"
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="4" fill="{color}" opacity="0.9"/>')
        parts.append(f'<text x="{x + bw/2:.1f}" y="{y - 8:.1f}" text-anchor="middle" fill="#f9fafb" font-size="11" font-weight="600">{rps:.1f} req/s</text>')
        parts.append(f'<text x="{x + bw/2:.1f}" y="{pad_t + ph + 18}" text-anchor="middle" fill="#d1d5db" font-size="11">{lbl}</text>')
        err_lbl = f'{errs} errors' if errs else '0 errors'
        valid_lbl = 'chain OK' if d["chain_integrity_after"]["valid"] else 'CHAIN FORK'
        sub_color = "#10b981" if errs == 0 and d["chain_integrity_after"]["valid"] else "#f87171"
        parts.append(f'<text x="{x + bw/2:.1f}" y="{pad_t + ph + 34}" text-anchor="middle" fill="{sub_color}" font-size="10">{err_lbl} | {valid_lbl}</text>')

    grid = []
    for i in range(5):
        val = (max_rps / 4) * i
        yg = pad_t + ph - (val / max_rps) * ph
        grid.append(f'<line x1="{pad_l}" y1="{yg:.1f}" x2="{w - pad_r}" y2="{yg:.1f}" stroke="#1f2937" stroke-width="1"/>')
        grid.append(f'<text x="{pad_l - 8}" y="{yg + 4:.1f}" text-anchor="end" fill="#9ca3af" font-size="11">{val:.0f}</text>')

    svg_tp = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Inter, Segoe UI, Arial, sans-serif">
  <rect width="{w}" height="{h}" rx="10" fill="#0a0e17" stroke="#1f2937"/>
  <text x="{pad_l}" y="28" fill="#f9fafb" font-size="15" font-weight="600">HTTP Log Ingestion Throughput &amp; Concurrency Safety (200 Requests)</text>
  {"".join(grid)}
  {"".join(parts)}
  <text x="18" y="{pad_t + ph/2:.1f}" text-anchor="middle" fill="#9ca3af" font-size="11" transform="rotate(-90 18 {pad_t + ph/2:.1f})">Successful req/s</text>
</svg>'''
    (charts_dir / "throughput_concurrency.svg").write_text(svg_tp, encoding="utf-8")

    # 3. Chain scaling chart (DB size KB & GET /api/logs ms)
    sc = results["scaling_and_storage"]
    w, h = 760, 320
    pad_l, pad_r, pad_t, pad_b = 70, 74, 50, 52
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    max_x = max(r["blocks"] for r in sc)
    max_kb = max(r["db_size_bytes"] / 1024.0 for r in sc) * 1.15
    max_ms = max(r["api_logs_mean_ms"] for r in sc) * 1.25 or 1.0

    def px(blocks: int) -> float:
        return pad_l + (blocks / max_x) * pw

    def py_kb(kb: float) -> float:
        return pad_t + ph - (kb / max_kb) * ph

    def py_ms(ms: float) -> float:
        return pad_t + ph - (ms / max_ms) * ph

    kb_pts = " ".join(f'{px(r["blocks"]):.1f},{py_kb(r["db_size_bytes"]/1024.0):.1f}' for r in sc)
    ms_pts = " ".join(f'{px(r["blocks"]):.1f},{py_ms(r["api_logs_mean_ms"]):.1f}' for r in sc)

    dots = []
    for r in sc:
        x = px(r["blocks"])
        yk = py_kb(r["db_size_bytes"] / 1024.0)
        ym = py_ms(r["api_logs_mean_ms"])
        dots.append(f'<circle cx="{x:.1f}" cy="{yk:.1f}" r="4.5" fill="#22d3ee"/>')
        dots.append(f'<circle cx="{x:.1f}" cy="{ym:.1f}" r="4.5" fill="#a78bfa"/>')
        dots.append(f'<text x="{x:.1f}" y="{pad_t + ph + 18}" text-anchor="middle" fill="#9ca3af" font-size="11">{r["blocks"]}</text>')

    ygrid = []
    for i in range(5):
        yg = pad_t + ph - (i / 4.0) * ph
        ygrid.append(f'<line x1="{pad_l}" y1="{yg:.1f}" x2="{w - pad_r}" y2="{yg:.1f}" stroke="#1f2937" stroke-width="1"/>')
        ygrid.append(f'<text x="{pad_l - 8}" y="{yg + 4:.1f}" text-anchor="end" fill="#22d3ee" font-size="10">{(max_kb*i/4):.0f} KB</text>')
        ygrid.append(f'<text x="{w - pad_r + 8}" y="{yg + 4:.1f}" text-anchor="start" fill="#a78bfa" font-size="10">{(max_ms*i/4):.1f} ms</text>')

    svg_sc = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Inter, Segoe UI, Arial, sans-serif">
  <rect width="{w}" height="{h}" rx="10" fill="#0a0e17" stroke="#1f2937"/>
  <text x="{pad_l}" y="28" fill="#f9fafb" font-size="15" font-weight="600">Chain Scaling: SQLite Size vs. GET /api/logs Response Time</text>
  {"".join(ygrid)}
  <polyline fill="none" stroke="#22d3ee" stroke-width="2.5" points="{kb_pts}"/>
  <polyline fill="none" stroke="#a78bfa" stroke-width="2.5" points="{ms_pts}"/>
  {"".join(dots)}
  <rect x="{pad_l}" y="{pad_t - 10}" width="12" height="3" fill="#22d3ee"/>
  <text x="{pad_l + 18}" y="{pad_t - 5}" fill="#d1d5db" font-size="11">SQLite DB Size (KB)</text>
  <rect x="{pad_l + 150}" y="{pad_t - 10}" width="12" height="3" fill="#a78bfa"/>
  <text x="{pad_l + 168}" y="{pad_t - 5}" fill="#d1d5db" font-size="11">GET /api/logs Mean Latency (ms)</text>
  <text x="{pad_l + pw/2:.1f}" y="{h - 12}" text-anchor="middle" fill="#9ca3af" font-size="11">Total Blocks in Chain</text>
</svg>'''
    (charts_dir / "chain_scaling.svg").write_text(svg_sc, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SentinelChain benchmark suite.")
    parser.add_argument("--binary", type=Path, default=None, help="Path to compiled sentinelchain binary")
    parser.add_argument("--output", type=Path, default=Path("benchmarks/results.json"), help="Output JSON path")
    parser.add_argument("--charts-dir", type=Path, default=Path("benchmarks/charts"), help="Output SVG charts directory")
    parser.add_argument("--trials", type=int, default=20, help="Number of tamper latency trials")
    args = parser.parse_args()

    binary = args.binary
    temp_root = Path(tempfile.mkdtemp(prefix="sentinelchain_bench_"))
    try:
        if binary is None:
            exe_name = "sentinelchain.exe" if os.name == "nt" else "sentinelchain"
            candidate = Path("bin") / exe_name
            if candidate.exists():
                binary = candidate.resolve()
            else:
                binary = temp_root / exe_name
                print(f"Building sentinelchain binary to {binary}...")
                subprocess.check_call(["go", "build", "-o", str(binary), "./cmd"])
        else:
            binary = binary.resolve()

        go_ver = subprocess.check_output(["go", "version"], text=True).strip()
        results: Dict[str, Any] = {
            "metadata": {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "os": platform.platform(),
                "python": platform.python_version(),
                "go": go_ver,
                "cpu_count": os.cpu_count(),
                "binary": str(binary),
            },
            "tamper_detection_latency": test_tamper_detection_latency(binary, temp_root, trials=args.trials),
            "tamper_coverage": test_tamper_coverage(binary, temp_root),
            "throughput_concurrency": test_throughput_and_concurrency(binary, temp_root),
            "scaling_and_storage": test_scaling_and_storage(binary, temp_root),
            "replication": test_replication(binary, temp_root),
            "tcp_smoke_test": test_tcp_server(binary, temp_root),
        }

        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
        generate_svgs(results, args.charts_dir)

        print(f"\nSaved raw results to: {args.output}")
        print(f"Saved SVG charts to:  {args.charts_dir}")
        return 0
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
