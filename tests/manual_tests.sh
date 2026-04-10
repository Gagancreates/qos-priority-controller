#!/usr/bin/env bash
# =============================================================================
# manual_tests.sh — Reference card for manual testing inside Mininet CLI
#
# These are NOT run directly as a script.
# Copy-paste commands into the Mininet CLI prompt (mininet>).
# =============================================================================

# ─────────────────────────────────────────────────────────────────────────────
# 0. Sanity check — all hosts should reach each other
# ─────────────────────────────────────────────────────────────────────────────
# mininet> pingall


# ─────────────────────────────────────────────────────────────────────────────
# SCENARIO 1: Baseline ping vs ping under iperf congestion
# ─────────────────────────────────────────────────────────────────────────────

# Step 1a — Baseline: no background load
# mininet> h1 ping -c 10 -i 0.2 10.0.0.3

# Step 1b — Start iperf bulk transfer (saturates 10 Mbps bottleneck)
# mininet> h4 iperf -s -p 5001 &
# mininet> h2 iperf -c 10.0.0.4 -p 5001 -t 20 -i 2 &

# Step 1c — Ping h1 → h3 again while iperf is running
# mininet> h1 ping -c 10 -i 0.2 10.0.0.3

# Step 1d — Check flow tables (note priority column: prio=300 for ICMP)
# mininet> s1 ovs-ofctl dump-flows s1
# mininet> s2 ovs-ofctl dump-flows s2


# ─────────────────────────────────────────────────────────────────────────────
# SCENARIO 2: Concurrent HTTP vs bulk iperf flows across bottleneck
# ─────────────────────────────────────────────────────────────────────────────

# Step 2a — Start servers
# mininet> h3 iperf -s -p 80   &
# mininet> h4 iperf -s -p 5001 &

# Step 2b — Start both clients simultaneously
# mininet> h1 iperf -c 10.0.0.3 -p 80   -t 10 -i 2 &
# mininet> h2 iperf -c 10.0.0.4 -p 5001 -t 10 -i 2 &

# Step 2c — After 12 s, dump flow tables and inspect priority fields
# mininet> s1 ovs-ofctl dump-flows s1
# mininet> s2 ovs-ofctl dump-flows s2

# ─────────────────────────────────────────────────────────────────────────────
# Cleanup — kill background iperf processes on a host
# ─────────────────────────────────────────────────────────────────────────────
# mininet> h3 pkill iperf
# mininet> h4 pkill iperf
