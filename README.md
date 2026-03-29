# AI-Driven Bandwidth Optimization System (Router/Sidecar)

This package provides a production-oriented reference implementation and architecture for low-cost residential + SME routers (TP-Link, Tenda, MikroTik, OpenWrt sidecars), focused on **latency reduction and bufferbloat control** rather than raw throughput.

## 1) System Goals

- Eliminate bufferbloat with CAKE + adaptive `tc` controls.
- Move from static QoS to **contextual, dynamic prioritization**.
- Detect and prioritize classes:
  - Real-time communication (Zoom, Teams, WhatsApp calls)
  - Gaming
  - Productivity/SaaS
  - Streaming video/audio
  - Social media
  - Background updates/backup
- Zero-touch onboarding (no manual per-device policy tuning).
- Edge-safe ML (Random Forest) with metadata-only features.
- Signed model/policy updates + TLS 1.3 telemetry.
- Rule-based fallback when ML inference is unavailable.

## 2) High-Level Architecture

```text
                           +--------------------------------+
                           | Optional ISP / Cloud Control   |
                           |--------------------------------|
                           | Fleet mgmt, model registry,    |
                           | policy orchestration, analytics|
                           +---------------+----------------+
                                           ^
                                           | TLS 1.3 mTLS
                                           v
+--------------------------------------------------------------------+
| Router Native / Sidecar Edge Agent                                 |
|--------------------------------------------------------------------|
| 1. Packet metadata capture (tc/eBPF/nftables conntrack)            |
| 2. Flow feature extractor                                           |
| 3. Local ML inference (Random Forest, quantized)                   |
| 4. Policy engine (time-of-day + congestion + app class)            |
| 5. Traffic shaper controller (CAKE + tc classes/marks)             |
| 6. Local observability + self-healing                              |
+--------------------------------------------------------------------+
```

### Data Path and Control Path

- **Data path:** packets are classified with metadata only, tagged via DSCP/fwmark, queued through CAKE.
- **Control path:** policy updates, model rollouts, telemetry uploads, drift alerts.

## 3) Edge Agent Components

### 3.1 Packet Capture (Metadata-Only)

Preferred order by capability:
1. `tc` + eBPF clsact hooks (best granularity, low overhead)
2. conntrack + nftables counters
3. netfilter sampling fallback

No payload inspection. Features include:
- 5-tuple hash, protocol, direction
- packet size percentiles
- packets/s, bytes/s, burstiness
- inter-arrival stats (mean, p95, variance)
- retransmission hints, TCP flags ratios
- flow duration, active/idle windows
- RTT proxy from TCP handshake/ACK timing

### 3.2 Inference

- Random Forest model (`joblib`) optimized for CPU-constrained devices.
- Inference budget: p99 < 2 ms for active-flow batches.
- Stale model guardrails + health checks.

### 3.3 Policy Engine

Policy score combines:
- predicted app class
- current queue delay and link saturation
- time policy (e.g., Work-from-Home shield 08:00–17:00)
- device role confidence (optional)

Example priority mapping under congestion:
- realtime-call: highest
- gaming: high
- productivity: medium-high
- streaming: medium
- social: medium-low
- background-update: low

### 3.4 Traffic Shaping

- Root qdisc: `cake` (`diffserv4`/`diffserv8`, `nat`, `dual-srchost`, `ack-filter` where valid).
- Uplink and downlink independently shaped to measured bottleneck.
- Dynamic target tuning from queue latency/jitter feedback.
- Fallback HTB + fq_codel if CAKE unavailable.

## 4) ML Pipeline (Lightweight + Fleet-Scale)

1. **Ingest** anonymized edge telemetry (feature vectors + weak labels).
2. **Feature engineering** with robust stats over sliding windows.
3. **Train/validate** Random Forest baseline; optional GBM for larger routers.
4. **Export** quantized model + schema + signature.
5. **Canary rollout** to small cohort.
6. **Monitor** accuracy, latency, and regressions.
7. **Promote/rollback** automatically.

### Labeling Strategy

- Ground truth from known app endpoints (public CIDR catalogs + DNS SNI metadata where available, no payload).
- Active learning on uncertain flows.
- Per-region adaptation (e.g., Kenyan ISP traffic patterns, intermittent backhaul).

## 5) Security and Privacy

- TLS 1.3 with mutual auth for cloud sync.
- Signed artifacts (Ed25519): model, policy, binary package.
- Strict schema validation + replay protection.
- Metadata-only inspection, no DPI payload extraction.
- On-device data retention limits; aggregate-first telemetry.

## 6) Observability

### Metrics

- `network_latency_ms_p50/p95/p99`
- `queue_delay_ms`
- `jitter_ms`
- `throughput_mbps`
- `classify_inference_ms`
- `classification_confidence`
- `policy_decision_latency_ms`
- `fallback_mode_active`
- `bufferbloat_events`

### Logging

Structured JSON logs with flow/class/policy IDs.

### Tracing

Local spans across capture -> feature extraction -> inference -> mark -> enqueue.

## 7) Resilience + Self-Healing

- Watchdog restarts subcomponents on deadlock/crash.
- Circuit breaker to rule-based QoS if model errors exceed threshold.
- Last-known-good policy and model persisted atomically.
- Offline-first mode for intermittent connectivity (e.g., rural/edge ISPs).

## 8) Deployment Patterns

### A) Router-Native

- Install as package on OpenWrt-like systems.
- Integrate with procd/systemd service manager.

### B) Vendor-Agnostic Sidecar

- Run on Raspberry Pi/mini x86 appliance.
- Inline bridge or gateway mode to existing router.

### Rollout Strategy

1. Bootstrap baseline CAKE config.
2. Observe traffic for 24-72h (cold start learning).
3. Enable adaptive policy in shadow mode.
4. Progressive enforcement by confidence threshold.
5. Fleet rollout via staged channels: alpha -> beta -> stable.

## 9) Kenyan ISP / Intermittent Connectivity Optimizations

- Delay-tolerant telemetry batching and opportunistic sync.
- Backoff-aware model fetch with resume support.
- WAN-loss-aware policy preserving VoIP + school/work apps.
- Conservative control-loop step sizes to avoid oscillation on unstable links.

## 10) Files in this Package

- `edge_agent.py`: edge runtime dataplane MVP (conntrack collection, inference, shaping controller, health gating).
- `model_pipeline.py`: lightweight training/export pipeline for Random Forest.
- `policy.yaml`: default policy with Work-from-Home shield and fallback rules.

## 11) Production Readiness Checklist

- [x] Low-latency, metadata-only classification path
- [x] Hybrid CAKE + adaptive QoS control loop
- [x] Rule-based fallback and health-driven failover
- [x] Signed update and mTLS telemetry model
- [x] Canary model rollout with health-gated promotion/rollback
- [x] Fleet-aware architecture (single home to multi-tenant ISP)
- [x] Observability for latency, jitter, throughput, model quality

## 12) Secure Artifact Update Flow (Reference)

`update_manager.py` adds a reference secure-update path for model/policy artifacts:

1. Validate SHA-256 digest against signed manifest.
2. Validate Ed25519 signature (asymmetric trust root; optionally backed by KMS/HSM).
3. Promote artifacts atomically to avoid partial/corrupted updates.

This supports last-known-good rollback behavior during flaky WAN or failed rollouts.

## 13) Quickstart (Dev Dry-Run)

```bash
python3 ai-bandwidth-optimizer/edge_agent.py
PYTHONPATH=ai-bandwidth-optimizer python3 -m unittest ai-bandwidth-optimizer/tests/test_agent_components.py
python3 ai-bandwidth-optimizer/edge_agent.py --policy ai-bandwidth-optimizer/policy.yaml --loops 3
```


## 14) Runtime Flags

- `--model <path>`: Active model artifact used for enforcement.
- `--canary-model <path>`: Shadow model evaluated in parallel; promoted or rolled back by health gates.
- `--telemetry-endpoint <url>`: HTTPS endpoint for mTLS-capable telemetry posting.
- `--no-dry-run`: Execute `tc` commands instead of printing dry-run output.
