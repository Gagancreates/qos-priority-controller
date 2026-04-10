"""
Mininet Topology — QoS Priority Controller Demo
================================================
Creates a dumbbell topology with a bandwidth-limited bottleneck link
so that QoS priority differences are observable with real traffic.

Topology
--------
    h1 (10.0.0.1) ─┐                  ┌─ h3 (10.0.0.3)
                    ├─── s1 ══ s2 ─────┤
    h2 (10.0.0.2) ─┘   10Mbps        └─ h4 (10.0.0.4)
                       5 ms delay

    Host ↔ switch links : 100 Mbps, 1 ms
    s1 ↔ s2 bottleneck  :  10 Mbps, 5 ms  ← congestion point

Usage
-----
    # Interactive CLI (default):
    sudo python topology/qos_topology.py

    # Run both automated test scenarios, then exit:
    sudo python topology/qos_topology.py --auto

    # Run only scenario 1 or 2:
    sudo python topology/qos_topology.py --scenario 1
    sudo python topology/qos_topology.py --scenario 2

Prerequisites
-------------
    POX controller must already be running:
        cd ~/pox && python pox.py log.level --INFO controller.qos_controller
"""

import sys
import time
from mininet.net    import Mininet
from mininet.node   import RemoteController, OVSSwitch
from mininet.cli    import CLI
from mininet.link   import TCLink
from mininet.log    import setLogLevel, info, warn

# ---------------------------------------------------------------------------
# Topology builder
# ---------------------------------------------------------------------------

def build_network():
    """
    Build the dumbbell topology and return the Mininet object.
    Does NOT call net.start() — the caller does that.
    """
    net = Mininet(
        switch=OVSSwitch,
        controller=RemoteController,
        link=TCLink,
        autoSetMacs=True,
        autoStaticArp=False,
    )

    info("*** Adding remote controller (POX @ 127.0.0.1:6633)\n")
    net.addController(
        'c0',
        controller=RemoteController,
        ip='127.0.0.1',
        port=6633
    )

    info("*** Adding switches\n")
    s1 = net.addSwitch('s1', protocols='OpenFlow10')
    s2 = net.addSwitch('s2', protocols='OpenFlow10')

    info("*** Adding hosts\n")
    h1 = net.addHost('h1', ip='10.0.0.1/24')
    h2 = net.addHost('h2', ip='10.0.0.2/24')
    h3 = net.addHost('h3', ip='10.0.0.3/24')
    h4 = net.addHost('h4', ip='10.0.0.4/24')

    info("*** Wiring topology\n")
    # Left side — host links (fat, low latency)
    net.addLink(h1, s1, bw=100, delay='1ms', use_htb=True)
    net.addLink(h2, s1, bw=100, delay='1ms', use_htb=True)

    # Right side — host links
    net.addLink(h3, s2, bw=100, delay='1ms', use_htb=True)
    net.addLink(h4, s2, bw=100, delay='1ms', use_htb=True)

    # Bottleneck link between the two switches
    net.addLink(s1, s2, bw=10, delay='5ms', use_htb=True)

    return net


# ---------------------------------------------------------------------------
# Test Scenario 1 — Latency impact of background bulk traffic
# ---------------------------------------------------------------------------

def scenario1(net):
    """
    Scenario 1: Ping latency — baseline vs under iperf congestion.

    Demonstrates that ICMP (priority 300) flow rules are installed at a
    higher OF priority than iperf bulk traffic (priority 100).

    Steps
    -----
    1. Baseline ping (10 packets) — no background load.
    2. Start h2→h4 iperf to saturate the 10 Mbps bottleneck.
    3. Run ping again — shows latency increase under congestion.
    4. Stop iperf.  Show flow tables from both switches.
    """
    h1, h2, h3, h4 = net.get('h1', 'h2', 'h3', 'h4')
    s1, s2          = net.get('s1', 's2')

    sep = "─" * 62

    info("\n" + sep + "\n")
    info("SCENARIO 1: Ping latency — baseline vs under iperf load\n")
    info(sep + "\n\n")

    # ── Phase A: baseline ──────────────────────────────────────────
    info("Phase A: Baseline ping (no background traffic)\n")
    info("  h1 → h3  (10 ICMP packets)\n\n")
    out = h1.cmd('ping -c 10 -i 0.2 10.0.0.3')
    info(out + "\n")

    # ── Phase B: saturate the bottleneck ──────────────────────────
    info(sep + "\n")
    info("Phase B: Saturating bottleneck with iperf (h2 → h4, 12 s)\n")
    info("  [iperf priority = 100 / ICMP priority = 300]\n\n")

    # Start iperf server on h4
    h4.cmd('pkill iperf 2>/dev/null; iperf -s -p 5001 -D')
    time.sleep(0.5)

    # Start iperf client on h2 (runs for 12 seconds in background)
    h2.cmd('iperf -c 10.0.0.4 -p 5001 -t 12 -i 2 > /tmp/iperf_s1.txt 2>&1 &')
    time.sleep(2)   # let iperf ramp up before pinging

    info("Phase B: Ping h1 → h3 WHILE iperf is running (10 packets)\n\n")
    out = h1.cmd('ping -c 10 -i 0.2 10.0.0.3')
    info(out + "\n")

    # Wait for iperf to finish
    info("Waiting for iperf to complete …\n")
    time.sleep(10)

    info("\niperf throughput result (h2 → h4):\n")
    info(h2.cmd('cat /tmp/iperf_s1.txt') + "\n")

    # ── Phase C: flow tables ───────────────────────────────────────
    info(sep + "\n")
    info("Phase C: OpenFlow flow tables after traffic\n\n")
    info("  [s1 flow table]\n")
    info(s1.cmd('ovs-ofctl dump-flows s1') + "\n")
    info("  [s2 flow table]\n")
    info(s2.cmd('ovs-ofctl dump-flows s2') + "\n")

    # Cleanup
    h4.cmd('pkill iperf 2>/dev/null')

    info(sep + "\n")
    info("Scenario 1 complete.\n\n")


# ---------------------------------------------------------------------------
# Test Scenario 2 — Competing flows, flow-table priority verification
# ---------------------------------------------------------------------------

def scenario2(net):
    """
    Scenario 2: HTTP vs iperf — competing flows on the bottleneck.

    HTTP (port 80)  is installed at priority 200.
    iperf(port 5001) is installed at priority 100.

    Steps
    -----
    1. Start concurrent iperf streams on port 80 (HTTP tier) and
       port 5001 (bulk tier) across the 10 Mbps bottleneck.
    2. Compare per-flow throughput — HTTP tier should get a larger
       share when the link is saturated.
    3. Dump flow tables showing priority fields.
    """
    h1, h2, h3, h4 = net.get('h1', 'h2', 'h3', 'h4')
    s1, s2          = net.get('s1', 's2')

    sep = "─" * 62

    info("\n" + sep + "\n")
    info("SCENARIO 2: HTTP (p=200) vs iperf bulk (p=100) — competing\n")
    info(sep + "\n\n")

    # Clear any stale iperf processes
    for h in (h1, h2, h3, h4):
        h.cmd('pkill iperf 2>/dev/null')
    time.sleep(0.5)

    # Start iperf servers
    info("Starting iperf servers on h3 (port 80) and h4 (port 5001) …\n")
    h3.cmd('iperf -s -p 80   -D')
    h4.cmd('iperf -s -p 5001 -D')
    time.sleep(0.5)

    # Start concurrent clients
    info("Starting concurrent iperf clients (10 s each) …\n")
    info("  h1 → h3  TCP port  80  [HTTP   priority 200]\n")
    info("  h2 → h4  TCP port 5001 [iperf  priority 100]\n\n")

    h1.cmd('iperf -c 10.0.0.3 -p 80   -t 10 -i 2 > /tmp/http_s2.txt  2>&1 &')
    h2.cmd('iperf -c 10.0.0.4 -p 5001 -t 10 -i 2 > /tmp/bulk_s2.txt  2>&1 &')

    time.sleep(12)   # wait for both to finish

    info("─── HTTP flow throughput (h1→h3, port 80) ───\n")
    info(h1.cmd('cat /tmp/http_s2.txt') + "\n")

    info("─── Bulk flow throughput (h2→h4, port 5001) ───\n")
    info(h2.cmd('cat /tmp/bulk_s2.txt') + "\n")

    info(sep + "\n")
    info("Flow tables after concurrent traffic:\n\n")
    info("  [s1 flow table]\n")
    info(s1.cmd('ovs-ofctl dump-flows s1') + "\n")
    info("  [s2 flow table]\n")
    info(s2.cmd('ovs-ofctl dump-flows s2') + "\n")

    # Cleanup
    for h in (h1, h2, h3, h4):
        h.cmd('pkill iperf 2>/dev/null')

    info(sep + "\n")
    info("Scenario 2 complete.\n\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def print_usage():
    info("Usage:\n")
    info("  sudo python topology/qos_topology.py            # interactive CLI\n")
    info("  sudo python topology/qos_topology.py --auto     # run both scenarios\n")
    info("  sudo python topology/qos_topology.py --scenario 1\n")
    info("  sudo python topology/qos_topology.py --scenario 2\n\n")

    info("Useful Mininet CLI commands:\n")
    info("  pingall                          # connectivity check\n")
    info("  h4 iperf -s -p 5001 &            # start iperf server\n")
    info("  h2 iperf -c 10.0.0.4 -p 5001 &  # start iperf client\n")
    info("  h1 ping -c 5 10.0.0.3           # ping across bottleneck\n")
    info("  s1 ovs-ofctl dump-flows s1       # dump s1 flow table\n")
    info("  s2 ovs-ofctl dump-flows s2       # dump s2 flow table\n")


def main():
    setLogLevel('info')
    args = sys.argv[1:]

    info("\n*** QoS Priority Controller — Mininet Demo ***\n\n")

    net = build_network()

    info("*** Starting network\n")
    net.start()

    info("*** Giving the controller 5 s to connect …\n")
    time.sleep(5)

    if '--auto' in args:
        info("*** Running automated scenarios (1 then 2) …\n")
        scenario1(net)
        scenario2(net)
        info("*** Done. Stopping network.\n")
        net.stop()

    elif '--scenario' in args:
        idx = args.index('--scenario')
        if idx + 1 < len(args):
            s = args[idx + 1]
            if s == '1':
                scenario1(net)
            elif s == '2':
                scenario2(net)
            else:
                warn("Unknown scenario '%s' — valid choices are 1 or 2\n" % s)
        else:
            warn("--scenario requires a number (1 or 2)\n")
        info("*** Stopping network.\n")
        net.stop()

    else:
        print_usage()
        info("*** Network ready — entering Mininet CLI\n")
        CLI(net)
        net.stop()


if __name__ == '__main__':
    main()
