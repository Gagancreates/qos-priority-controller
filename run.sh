#!/usr/bin/env bash
# =============================================================================
# run.sh — Launch POX controller + Mininet topology for QoS demo
#
# Usage
# -----
#   bash run.sh                 # interactive Mininet CLI
#   bash run.sh --auto          # automated scenarios, then exit
#   bash run.sh --scenario 1    # run only scenario 1
#   bash run.sh --scenario 2    # run only scenario 2
#
# Prerequisites
# -------------
#   - POX installed at $POX_DIR (default: ~/pox)
#   - Mininet installed (sudo apt install mininet)
#   - Open vSwitch running (sudo service openvswitch-switch start)
# =============================================================================

set -e

# ── Configuration ─────────────────────────────────────────────────────────────
POX_DIR="${POX_DIR:-$HOME/pox}"
CONTROLLER="controller.qos_controller"
POX_LOG_LEVEL="INFO"
TOPOLOGY="topology/qos_topology.py"

# ── Preflight checks ──────────────────────────────────────────────────────────
if [ ! -d "$POX_DIR" ]; then
    echo "ERROR: POX not found at $POX_DIR"
    echo "       Set POX_DIR env var or install POX:"
    echo "       git clone https://github.com/noxrepo/pox ~/pox"
    exit 1
fi

if ! command -v mn &>/dev/null; then
    echo "ERROR: Mininet (mn) not found. Install with:"
    echo "       sudo apt install mininet"
    exit 1
fi

# ── Copy controller into POX's component path ─────────────────────────────────
CONTROLLER_SRC="$(pwd)/controller/qos_controller.py"
CONTROLLER_DST="$POX_DIR/controller/qos_controller.py"

if [ ! -f "$CONTROLLER_DST" ] || \
   ! diff -q "$CONTROLLER_SRC" "$CONTROLLER_DST" &>/dev/null; then
    echo ">>> Copying controller to POX: $CONTROLLER_DST"
    mkdir -p "$POX_DIR/controller"
    cp "$CONTROLLER_SRC" "$CONTROLLER_DST"
fi

# ── Clean up stale Mininet state ───────────────────────────────────────────────
echo ">>> Cleaning up any stale Mininet state …"
sudo mn -c &>/dev/null || true

# ── Launch POX controller in background ───────────────────────────────────────
echo ">>> Starting POX controller …"
cd "$POX_DIR"
python pox.py log.level --${POX_LOG_LEVEL} ${CONTROLLER} &
POX_PID=$!
cd - &>/dev/null

echo "    POX PID: $POX_PID"
echo "    Waiting 3 s for POX to initialise …"
sleep 3

# Verify POX started
if ! kill -0 "$POX_PID" 2>/dev/null; then
    echo "ERROR: POX controller failed to start. Check output above."
    exit 1
fi

# ── Launch Mininet topology ────────────────────────────────────────────────────
echo ">>> Starting Mininet topology …"
sudo python "$TOPOLOGY" "$@"

# ── Teardown ──────────────────────────────────────────────────────────────────
echo ">>> Stopping POX controller (PID $POX_PID) …"
kill "$POX_PID" 2>/dev/null || true
wait "$POX_PID" 2>/dev/null || true

echo ">>> Cleaning up Mininet …"
sudo mn -c &>/dev/null || true

echo "Done."
