"""The player's own address behind the production proxy (#3591, #5679).

Every web request and game websocket reaches us through Caddy, which is itself behind
Cloudflare. Caddy sets ``X-Real-IP`` from Cloudflare's ``CF-Connecting-IP`` on both
(``infra/ansible/roles/caddy/templates/Caddyfile.j2``), replacing whatever a client sent.
Its ``X-Forwarded-For`` names the Cloudflare edge that called it, not the player.
"""

import ipaddress


def proxied_client_address(real_ip_header: str | None) -> str | None:
    """The address in ``X-Real-IP``, or None when the header is absent or no address."""
    try:
        return str(ipaddress.ip_address((real_ip_header or "").strip()))
    except ValueError:
        return None
