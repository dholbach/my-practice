"""Safety rail for every pen-test tool: refuse any target outside the lab subnet.

Import `check()` and call it on each host before connecting. The gateway (192.168.122.1) is
the laptop itself and is refused too. Do not loosen this "just to check something".
"""

import ipaddress
import socket

LAB_NET = ipaddress.ip_network("192.168.122.0/24")
LAPTOP = ipaddress.ip_address("192.168.122.1")


def check(host: str) -> str:
    """Return the resolved IP of ``host`` or raise SystemExit if it is not a lab VM."""
    ip = ipaddress.ip_address(socket.gethostbyname(host))
    if ip not in LAB_NET or ip == LAPTOP or ip == LAB_NET.broadcast_address:
        raise SystemExit(f"rail: refusing {host} ({ip}): not a lab VM in {LAB_NET}")
    return str(ip)
