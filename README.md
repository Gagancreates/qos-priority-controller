# QoS Priority Controller — SDN Mininet Project

**Course assignment — SDN Mininet Simulation (Orange Problem)**  
**Controller:** POX | **Dataplane:** Open vSwitch / OpenFlow 1.0  

---

## Problem Statement

Standard IP networks treat all traffic equally (best-effort).  
This is fine at low load, but under congestion latency-sensitive flows  
(ICMP, interactive traffic) suffer the same queuing delay as bulk transfers.

**Goal:** Implement an SDN controller that installs OpenFlow flow rules  
with differentiated priorities so that the switch processes high-priority  
flows (ICMP, HTTP) before low-priority bulk flows (iperf), demonstrating  
measurable latency and throughput differences across traffic classes.

---

## Architecture

```
 ┌──────────────────────────────────────────────────────────────┐
 │                    POX Controller                            │
 │               (controller/qos_controller.py)                 │
 │                                                              │
 │  packet_in → classify → install OF rule with priority → fwd  │
 │                                                              │
 │  Priority table:                                             │
 │    ARP      → 400   (network control)                        │
 │    ICMP     → 300   HIGH  — ping, latency-sensitive          │
 │    HTTP     → 200   MED   — TCP port 80                      │
 │    iperf    → 100   LOW   — TCP port 5001                    │
 │    Default  →   1   LOWEST                                   │
 └───────────────────────────┬──────────────────────────────────┘
                  OpenFlow / TCP 6633
 ┌─────────────────────────────────────────────────────────────┐
 │                  Mininet Dumbbell Topology                   │
 │                                                             │
 │  h1 (10.0.0.1) ─┐                   ┌─ h3 (10.0.0.3)       │
 │                  ├── s1 ════ s2 ─────┤                      │
 │  h2 (10.0.0.2) ─┘  10Mbps 5ms      └─ h4 (10.0.0.4)       │
 │                    bottleneck                               │
 │  Host links: 100 Mbps, 1 ms                                 │
 └─────────────────────────────────────────────────────────────┘
```

The 10 Mbps, 5 ms bottleneck between s1 and s2 creates observable  
congestion when iperf saturates it, making priority differences measurable.

---

## Prerequisites

```bash
# Ubuntu / Debian
sudo apt update
sudo apt install -y mininet openvswitch-switch python3

# POX controller
git clone https://github.com/noxrepo/pox ~/pox
```

Verify:
```bash
mn --version          # should print mininet version
ovs-vsctl --version   # should print OVS version
python ~/pox/pox.py --version
```

---

## Project Structure

```
qos-priority-controller/
├── controller/
│   └── qos_controller.py      # POX component — all SDN logic lives here
├── topology/
│   └── qos_topology.py        # Mininet topology + automated test scenarios
├── tests/
│   ├── collect_evidence.sh    # Dump flow tables & stats to files
│   └── manual_tests.sh        # Reference card for manual CLI testing
├── run.sh                     # One-command launcher
└── README.md
```

---

## Setup & Execution

### Option A — Automated (recommended for demo)

```bash
git clone <your-repo-url>
cd qos-priority-controller
bash run.sh --auto
```

`run.sh` will:
1. Copy the controller into POX's component directory.
2. Start POX in the background.
3. Launch Mininet, run both scenarios, print results, exit.

### Option B — Interactive

```bash
# Terminal 1 — start POX
cd ~/pox
python pox.py log.level --INFO controller.qos_controller

# Terminal 2 — start Mininet (interactive CLI)
cd qos-priority-controller
sudo python topology/qos_topology.py
```

### Option C — Single scenario

```bash
bash run.sh --scenario 1    # latency impact
bash run.sh --scenario 2    # competing flows
```

---

## SDN Logic — How It Works

### Controller lifecycle

```
switch connects
    └─ QoSSwitch.__init__()
           └─ install table-miss rule (priority 0 → send to controller)

first packet of every new flow:
    packet_in event
        └─ _classify_packet()        determine traffic type
        └─ mac_to_port learning      remember src MAC → ingress port
        └─ _install_flow()           ofp_flow_mod with typed priority
        └─ _packet_out()             forward this packet immediately
```

### Flow rule installation (match–action)

| Traffic type | Match fields | Action | OF Priority |
|---|---|---|---|
| ARP | EtherType = 0x0806 | Output(dst port) | **400** |
| ICMP | IP proto = 1 | Output(dst port) | **300** |
| HTTP | IP proto = 6, TCP dst/src = 80 | Output(dst port) | **200** |
| iperf | IP proto = 6, TCP dst/src = 5001 | Output(dst port) | **100** |
| Default | src MAC + dst MAC | Output(dst port) | **1** |

**Key insight:** When two flow rules could both match a packet, OpenFlow  
selects the one with the **higher priority** value. ICMP rules (300) will  
always win over a default rule (1) for the same packet.

---

## Test Scenarios & Expected Output

### Scenario 1 — Ping latency: baseline vs under congestion

**What it does:**
1. Measures baseline round-trip time (no load).
2. Starts a 12-second iperf stream to saturate the 10 Mbps bottleneck.
3. Measures ping RTT again while iperf runs.

**Expected output:**

```
Phase A: Baseline ping (no background traffic)
  h1 → h3  (10 ICMP packets)

--- 10.0.0.3 ping statistics ---
10 packets transmitted, 10 received, 0% packet loss
rtt min/avg/max/mdev = 12.4/13.1/14.2/0.5 ms   ← ~12–14 ms (2 × 5ms + overhead)

Phase B: Ping WHILE iperf saturates bottleneck

--- 10.0.0.3 ping statistics ---
10 packets transmitted, 10 received, 0% packet loss
rtt min/avg/max/mdev = 13.2/18.7/45.1/9.3 ms   ← latency spikes under congestion
```

The flow table shows ICMP rules at `priority=300` and iperf rules at `priority=100`.

### Scenario 2 — Competing flows: HTTP (p=200) vs iperf (p=100)

**What it does:**  
Runs simultaneous iperf streams on port 80 (HTTP tier) and port 5001  
(bulk tier) across the bottleneck, then compares throughput.

**Expected output:**

```
─── HTTP flow throughput (h1→h3, port 80) ───
[  5] 0.0-10.0 sec   6.20 MBytes  5.20 Mbits/sec   ← higher share

─── Bulk flow throughput (h2→h4, port 5001) ───
[  5] 0.0-10.0 sec   4.75 MBytes  3.99 Mbits/sec   ← lower share
```

The flow table entry for HTTP shows `priority=200`; iperf shows `priority=100`.

---

## Proof of Execution — Where to Find Evidence

| Evidence | How to collect |
|---|---|
| Flow table with priorities | `s1 ovs-ofctl dump-flows s1` inside Mininet CLI |
| Port packet/byte counts | `s1 ovs-ofctl dump-ports s1` |
| Ping latency logs | Printed to terminal by both scenarios |
| iperf throughput | Printed to terminal by scenarios; saved to `/tmp/*.txt` |
| POX controller logs | Printed to POX terminal — shows every flow installed |
| Automated collection | `bash tests/collect_evidence.sh` (saves to `evidence_*/`) |

Use **Wireshark** on the `s1-eth1` interface (`sudo wireshark &` then select  
the interface) to capture traffic and inspect IP/TCP headers visually.

---

## Validation / Regression

| Check | Pass condition |
|---|---|
| `pingall` after startup | All 4 hosts reach each other |
| Flow table after first ping | ICMP rule present with `priority=300` |
| Flow table after iperf | iperf rule present with `priority=100` |
| No packet loss during ping | `0% packet loss` in both phases |
| Throughput ratio scenario 2 | HTTP flow ≥ iperf flow throughput |

---

## Troubleshooting

**"Connection refused" — controller not reachable**
```bash
# Make sure POX is running and listening
netstat -tlnp | grep 6633
```

**Mininet won't start — stale state from previous run**
```bash
sudo mn -c
```

**OVS not running**
```bash
sudo service openvswitch-switch start
```

**"Permission denied" running run.sh**
```bash
chmod +x run.sh
```

---

## References

1. OpenFlow 1.0 Specification — https://opennetworking.org/wp-content/uploads/2013/04/openflow-spec-v1.0.0.pdf
2. POX Wiki — https://noxrepo.github.io/pox-doc/html/
3. Mininet Walkthrough — https://mininet.org/walkthrough/
4. Open vSwitch Documentation — https://docs.openvswitch.org/
5. Lantz, B., Heller, B., McKeown, N. (2010). "A Network in a Laptop: Rapid Prototyping for Software-Defined Networks." *HotNets-IX*.
6. McKeown, N. et al. (2008). "OpenFlow: Enabling Innovation in Campus Networks." *ACM SIGCOMM CCR*.
