# Comparison with Industry Standards

[← Back to README](../README.md) · [← Benchmarks](benchmarks.md)

> **Methodology note:** Industry figures below come from official documentation and published reference benchmarks (not re-run on the same machine). Hardware, consensus models, batching, and trust assumptions differ materially, so treat these comparisons as **order-of-magnitude architectural context** rather than direct head-to-head rankings.

---

## Integrity Verification / Block Interval (Log Scale)

![Integrity Verification Interval Comparison](../benchmarks/charts/industry_detection_latency.png)

## Write Throughput (Log Scale)

![Write Throughput Comparison](../benchmarks/charts/industry_throughput.png)

---

## Architecture & Capability Matrix

| System | Category | Integrity / Proof Model | Verification / Block Cadence | Published Throughput (Context) | Verification Complexity | Trust / Failure Model |
| --- | --- | --- | --- | --- | --- | --- |
| **SentinelChain** *(this repo)* | Lightweight private SIEM log chain | Linear SHA-256 hash chain in SQLite | **500 ms** poll (**271 ms** mean, **485 ms** max measured) | **85.6 req/s** seq (`1` HTTP req = `1` fsync; no batching) | **O(n)** full table scan every 500 ms | Single leader (optional RO replica); DB write access can rewrite chain from block 1 |
| **SQLite** *(plain, official FAQ)* | Embedded relational DB | None natively (ACID only) | N/A | **~60 tx/s** unbatched on HDD (`50k+`/s inside `BEGIN`/`COMMIT`) | N/A | No tamper evidence; mutable rows |
| **immudb** *(official docs/GitHub)* | Tamper-evident ledger DB | Merkle tree + cryptographic proofs + async B-Tree index | Per-transaction / on-read inclusion & consistency proofs | **1.2–1.8M entries/s** (embedded Go mode, `batch=1,000`, 20–100 workers) | **O(log n)** Merkle proof | Tamper-evident append-only ledger; supports client-held root verification |
| **AWS CloudTrail** *(official docs)* | Managed cloud audit log | SHA-256 log hashes + RSA-signed hourly digest chain | **1 hour** (digest delivery interval) | Managed cloud scale (varies by account/service) | Per-hour digest validation | Cloud-provider trust + immutable S3 Object Lock option |
| **Wazuh FIM (`syscheck`)** *(official docs)* | Open-source SIEM/XDR agent | Baseline file checksum comparison | **12 hours** default (`43,200 s`, configurable; optional real-time mode) | Agent-local file events | Per-file checksum | Host-agent monitoring (separate from log-ledger chaining) |
| **Hyperledger Fabric** *(Caliper community)* | Permissioned enterprise blockchain | Hash-chained blocks + Raft ordering + endorsement policies | Configurable `BatchTimeout` (typically sub-second to a few seconds) | **~1,000–1,500 TPS** typical tuned writes (2,000–3,000+ reads) | Merkle/block validation across orgs | Multi-organization consensus (no single trusted admin) |
| **Ethereum L1** *(official docs)* | Public PoS blockchain | Merkle Patricia Trie + PoS finalized checkpoints | **12 s** slot (**~13–15 min** finality, 2 epochs) | **~15–25 tx/s** base layer (L2 rollups scale higher) | Decentralized validator consensus | Permissionless BFT (33% stake slashable) |
| **Bitcoin L1** *(official docs)* | Public PoW blockchain | Merkle tree + PoW chain | **~10 min** block target (**~60 min** for 6 confirmations) | **~3–8 tx/s** (~7 tx/s cap) | Decentralized PoW verification | Permissionless longest-chain PoW |

> **Historical note:** **Amazon QLDB** reached end-of-life and was **shut down by AWS on July 31, 2025**. AWS recommends Aurora PostgreSQL (`pgAudit` + S3 export / Database Activity Streams) as the replacement for audit logging.

---

## Key Takeaways

- **Strength:** Sub-500 ms local tamper detection with a single Go binary and SQLite file — much tighter detection cadence than hourly CloudTrail digests or 12-hour default Wazuh `syscheck` scans.
- **Gaps vs. production systems:**
  1. **Merkle trees:** Production ledgers like immudb verify inclusion/consistency in `O(log n)` rather than scanning all rows every 500 ms.
  2. **Concurrency & batching:** Enabling SQLite WAL mode, `busy_timeout`, and write serialization eliminates `SQLITE_BUSY` failures and raises throughput dramatically.
  3. **External anchoring / consensus:** Without signed external root hashes or multi-party consensus, an attacker with write access to `blockchain.db` can delete the tail block or recompute the entire chain.

---

## Reference Sources

- AWS CloudTrail Log File Integrity Validation: [docs.aws.amazon.com](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-log-file-validation-intro.html)
- Wazuh FIM (`syscheck`) default `<frequency>` (`43,200 s`): [documentation.wazuh.com](https://documentation.wazuh.com/current/user-manual/reference/ossec-conf/syscheck.html)
- immudb official benchmark & architecture: [github.com/codenotary/immudb](https://github.com/codenotary/immudb)
- SQLite official FAQ (`INSERT` / `fsync` / transactions): [sqlite.org/faq.html](https://www.sqlite.org/faq.html)
- Hyperledger Caliper benchmarking framework: [hyperledger-caliper.github.io](https://hyperledger-caliper.github.io/caliper/)
- Ethereum Proof-of-Stake slots & finality: [ethereum.org](https://ethereum.org/en/developers/docs/consensus-mechanisms/pos/)
- Amazon QLDB end-of-life (July 31, 2025): AWS official deprecation notice
