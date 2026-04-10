"""
QoS Priority Controller — POX Component
=========================================
Implements per-traffic-type OpenFlow flow rules with differentiated
priority levels so that latency-sensitive traffic (ICMP) is always
matched and forwarded before bulk transfers (iperf).

Traffic priority hierarchy
--------------------------
  ARP      → 400  (network control — must always work)
  ICMP     → 300  (ping / control plane — latency-sensitive)
  HTTP     → 200  (TCP port 80 — interactive web traffic)
  IPERF    → 100  (TCP port 5001 — bulk / background transfer)
  DEFAULT  →   1  (everything else)

How it works
------------
1. Every packet_in goes through _classify_packet() to determine type.
2. A precise OpenFlow match is built from the packet (src/dst MAC,
   IP addresses, protocol, TCP ports as appropriate).
3. An ofp_flow_mod is installed at the corresponding priority so the
   switch handles future matching packets without controller overhead.
4. The current packet is immediately forwarded (packet-out).
5. MAC-address learning ensures unicast forwarding once both ends are
   seen; unknown destinations are flooded.

Run with POX:
    cd ~/pox
    python pox.py log.level --DEBUG controller.qos_controller
"""

from pox.core import core
import pox.openflow.libopenflow_01 as of
from pox.lib.util import dpidToStr
from pox.lib.packet.ethernet import ethernet, ETHER_BROADCAST
from pox.lib.packet.ipv4 import ipv4
import time

log = core.getLogger()

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# OpenFlow priority values — higher number wins during conflict resolution.
PRIORITY = {
    'ARP':     400,
    'ICMP':    300,
    'HTTP':    200,
    'IPERF':   100,
    'DEFAULT':   1,
}

TRAFFIC_LABELS = {
    'ARP':     'ARP  (network control)',
    'ICMP':    'ICMP (ping/control)    *** HIGH PRIORITY ***',
    'HTTP':    'HTTP (TCP/80)              medium priority',
    'IPERF':   'iperf(TCP/5001)             low priority',
    'DEFAULT': 'Default                   lowest priority',
}

FLOW_IDLE_TIMEOUT = 30    # seconds — remove flow if no matching packets
FLOW_HARD_TIMEOUT = 120   # seconds — absolute maximum lifetime


# ---------------------------------------------------------------------------
# Per-switch controller instance
# ---------------------------------------------------------------------------

class QoSSwitch(object):
    """
    Handles OpenFlow events for a single connected switch.
    One QoSSwitch object is created per switch connection.
    """

    def __init__(self, connection):
        self.connection = connection
        self.dpid       = connection.dpid
        self.dpid_str   = dpidToStr(connection.dpid)

        # MAC learning table: { mac_str → port_number }
        self.mac_to_port = {}

        # Running totals of installed flow rules per traffic type
        self.flow_counts = {k: 0 for k in PRIORITY}

        # Register for this connection's events
        connection.addListeners(self)

        log.info("=== QoS controller connected to switch %s ===", self.dpid_str)
        self._install_table_miss()

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _install_table_miss(self):
        """
        Install a catch-all (priority 0) rule that sends unmatched
        packets to the controller.  This is required so that the
        first packet of every new flow triggers a packet_in event.
        """
        msg = of.ofp_flow_mod()
        msg.priority = 0
        msg.match    = of.ofp_match()        # match everything
        msg.actions.append(of.ofp_action_output(port=of.OFPP_CONTROLLER))
        self.connection.send(msg)
        log.info("[%s] Table-miss rule installed (priority 0 → controller)",
                 self.dpid_str)

    # ------------------------------------------------------------------
    # Traffic classification
    # ------------------------------------------------------------------

    def _classify(self, pkt):
        """
        Return one of 'ARP' | 'ICMP' | 'HTTP' | 'IPERF' | 'DEFAULT'.

        Matching order (most specific first):
          1. ARP EtherType
          2. IP/ICMP protocol
          3. TCP destination or source port 80  → HTTP
          4. TCP destination or source port 5001 → IPERF (iperf default)
          5. Everything else
        """
        if pkt.type == ethernet.ARP_TYPE:
            return 'ARP'

        if pkt.type == ethernet.IP_TYPE:
            ip = pkt.payload
            if ip.protocol == ipv4.ICMP_PROTOCOL:
                return 'ICMP'
            if ip.protocol == ipv4.TCP_PROTOCOL:
                tcp = ip.payload
                if tcp.dstport == 80 or tcp.srcport == 80:
                    return 'HTTP'
                if tcp.dstport == 5001 or tcp.srcport == 5001:
                    return 'IPERF'

        return 'DEFAULT'

    # ------------------------------------------------------------------
    # Flow rule helpers
    # ------------------------------------------------------------------

    def _install_flow(self, traffic_type, match, out_port):
        """
        Send an ofp_flow_mod to the switch to install a rule.

        Parameters
        ----------
        traffic_type : str   — key into PRIORITY dict
        match        : of.ofp_match
        out_port     : int   — egress port number
        """
        priority = PRIORITY[traffic_type]

        msg               = of.ofp_flow_mod()
        msg.match         = match
        msg.priority      = priority
        msg.idle_timeout  = FLOW_IDLE_TIMEOUT
        msg.hard_timeout  = FLOW_HARD_TIMEOUT
        msg.actions.append(of.ofp_action_output(port=out_port))
        self.connection.send(msg)

        self.flow_counts[traffic_type] += 1
        log.info(
            "[%s] FLOW INSTALLED  type=%-8s  priority=%3d  out_port=%s",
            self.dpid_str, traffic_type, priority, out_port
        )
        log.debug("[%s] match: %s", self.dpid_str, match)

    def _packet_out(self, event, out_port):
        """Forward the buffered packet to out_port (immediate, no flow rule)."""
        msg          = of.ofp_packet_out()
        msg.data     = event.ofp
        msg.in_port  = event.port
        msg.actions.append(of.ofp_action_output(port=out_port))
        self.connection.send(msg)

    def _flood(self, event):
        """Flood the packet out all ports except the ingress port."""
        self._packet_out(event, of.OFPP_FLOOD)

    # ------------------------------------------------------------------
    # OpenFlow event handlers
    # ------------------------------------------------------------------

    def _handle_PacketIn(self, event):
        """
        Core packet_in handler.

        Steps:
          1. Parse and validate the packet.
          2. Learn source MAC → in_port.
          3. Classify the packet to determine priority tier.
          4. If destination MAC is known:
               a. Build a fine-grained match.
               b. Install a priority flow rule.
               c. Forward this packet immediately.
          5. If destination MAC is unknown → flood.
        """
        pkt     = event.parsed
        in_port = event.port

        if not pkt.parsed:
            log.warning("[%s] Ignoring malformed/incomplete packet", self.dpid_str)
            return

        src_mac = str(pkt.src)
        dst_mac = str(pkt.dst)

        # --- Step 1: MAC learning ---
        if self.mac_to_port.get(src_mac) != in_port:
            self.mac_to_port[src_mac] = in_port
            log.debug("[%s] Learned  MAC %s → port %d", self.dpid_str, src_mac, in_port)

        # --- Step 2: Classify ---
        ttype = self._classify(pkt)
        log.info(
            "[%s] PKT_IN  port=%-2d  src=%-17s  dst=%-17s  | %s",
            self.dpid_str, in_port, src_mac, dst_mac, TRAFFIC_LABELS[ttype]
        )

        # --- Step 3: Determine output port ---
        is_broadcast = (dst_mac == str(ETHER_BROADCAST) or
                        pkt.dst.is_multicast)

        if is_broadcast or dst_mac not in self.mac_to_port:
            log.info("[%s] Destination unknown — flooding", self.dpid_str)
            self._flood(event)
            return

        out_port = self.mac_to_port[dst_mac]

        if out_port == in_port:
            log.warning("[%s] Loop guard: in_port == out_port (%d) — dropping",
                        self.dpid_str, in_port)
            return

        # --- Step 4: Build match ---
        # Use a full packet-derived match for typed traffic so rules are
        # specific (less chance of over-matching unrelated flows).
        # For the DEFAULT catch-all, use only MAC addresses to keep the
        # flow table lean.
        if ttype == 'DEFAULT':
            match          = of.ofp_match()
            match.in_port  = in_port
            match.dl_src   = pkt.src
            match.dl_dst   = pkt.dst
        else:
            match = of.ofp_match.from_packet(pkt, in_port)

        # --- Step 5: Install flow rule + forward packet ---
        self._install_flow(ttype, match, out_port)
        self._packet_out(event, out_port)

        # Periodic stats log
        log.info(
            "[%s] Flow counts — ARP:%d  ICMP:%d  HTTP:%d  iperf:%d  Default:%d",
            self.dpid_str,
            self.flow_counts['ARP'],   self.flow_counts['ICMP'],
            self.flow_counts['HTTP'],  self.flow_counts['IPERF'],
            self.flow_counts['DEFAULT']
        )

    def _handle_ConnectionDown(self, event):
        log.info("=== Switch %s disconnected ===", self.dpid_str)


# ---------------------------------------------------------------------------
# Application entry point
# ---------------------------------------------------------------------------

class QoSControllerApp(object):
    """
    POX application component.
    Spawns a QoSSwitch handler whenever a new switch connects.
    """

    def __init__(self):
        core.openflow.addListeners(self)
        log.info("")
        log.info("  ┌─────────────────────────────────────────┐")
        log.info("  │       QoS Priority Controller           │")
        log.info("  │  Traffic type       OF priority         │")
        log.info("  │  ARP  (control)  →    400               │")
        log.info("  │  ICMP (ping)     →    300  HIGH         │")
        log.info("  │  HTTP (TCP/80)   →    200  MEDIUM       │")
        log.info("  │  iperf(TCP/5001) →    100  LOW          │")
        log.info("  │  Default         →      1  LOWEST       │")
        log.info("  └─────────────────────────────────────────┘")
        log.info("  Waiting for switch connections on port 6633 …")
        log.info("")

    def _handle_ConnectionUp(self, event):
        log.info("Switch connected: %s", dpidToStr(event.dpid))
        QoSSwitch(event.connection)


def launch():
    """
    POX launch entry point.
    Invoked by:  python pox.py controller.qos_controller
    """
    core.registerNew(QoSControllerApp)
