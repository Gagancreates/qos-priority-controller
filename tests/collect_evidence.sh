#!/usr/bin/env bash
# =============================================================================
# collect_evidence.sh
# Dumps flow tables, port stats, and packet counts from all switches.
# Run this INSIDE the Mininet session or from a second terminal while
# the topology is running.
#
# Usage (from second terminal while topology is running):
#   bash tests/collect_evidence.sh
# =============================================================================

TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
OUTDIR="evidence_${TIMESTAMP}"
mkdir -p "$OUTDIR"

echo "Collecting SDN evidence → $OUTDIR/"

# ── Flow tables ──────────────────────────────────────────────────────────────
echo ""
echo "=== s1: OpenFlow flow table ==="
ovs-ofctl dump-flows s1 | tee "$OUTDIR/s1_flows.txt"

echo ""
echo "=== s2: OpenFlow flow table ==="
ovs-ofctl dump-flows s2 | tee "$OUTDIR/s2_flows.txt"

# ── Port statistics ──────────────────────────────────────────────────────────
echo ""
echo "=== s1: port statistics ==="
ovs-ofctl dump-ports s1 | tee "$OUTDIR/s1_ports.txt"

echo ""
echo "=== s2: port statistics ==="
ovs-ofctl dump-ports s2 | tee "$OUTDIR/s2_ports.txt"

# ── Aggregate counters ───────────────────────────────────────────────────────
echo ""
echo "=== s1: aggregate packet/byte counts ==="
ovs-ofctl aggregate-stats s1 | tee "$OUTDIR/s1_aggregate.txt"

echo ""
echo "=== s2: aggregate packet/byte counts ==="
ovs-ofctl aggregate-stats s2 | tee "$OUTDIR/s2_aggregate.txt"

# ── OVS switch features ──────────────────────────────────────────────────────
echo ""
echo "=== s1: switch description ==="
ovs-ofctl show s1 | tee "$OUTDIR/s1_show.txt"

echo ""
echo "Evidence saved to: $OUTDIR/"
echo ""
echo "Tip: take screenshots of this output and paste into your README."
