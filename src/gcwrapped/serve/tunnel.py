"""Tailscale Funnel (D154), through the `tailscale` CLI. Its output is read, never printed: it
names the machine and the tailnet.

Funnel publishes https://<host>.ts.net on the public internet and proxies it to one local port. TLS
ends on this machine. A background funnel survives restarts, so `down` is how it is turned off.
"""

import json
import re
import shutil
import subprocess
from typing import Any

TIMEOUT_SECONDS = 60
HTTPS = "--https=443"
_HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.ts\.net")


class TunnelError(Exception):
    """Base. `reason` is a fixed sentence, safe to print."""

    reason = "tailscale did not answer as expected"


class CliMissing(TunnelError):
    reason = "tailscale CLI not found"


class NotLoggedIn(TunnelError):
    reason = "tailscale is not running or not logged in"


class FunnelNotUp(TunnelError):
    reason = "Funnel did not come up (is Funnel enabled for this tailnet and this user?)"


class FunnelStillUp(TunnelError):
    reason = "Funnel could not be turned off (run: tailscale funnel reset)"


def _run(*arguments: str) -> "subprocess.CompletedProcess[str]":
    binary = shutil.which("tailscale")
    if binary is None:
        raise CliMissing
    try:
        return subprocess.run(
            [binary, *arguments], capture_output=True, text=True, timeout=TIMEOUT_SECONDS
        )
    except (OSError, subprocess.SubprocessError):
        raise TunnelError from None


def _json(*arguments: str) -> dict[str, Any]:
    done = _run(*arguments)
    try:
        parsed = json.loads(done.stdout)
    except ValueError:
        raise TunnelError from None
    if done.returncode != 0 or not isinstance(parsed, dict):
        raise TunnelError
    return parsed


def require_cli() -> None:
    if shutil.which("tailscale") is None:
        raise CliMissing


def host() -> str:
    """This machine's public name, from `tailscale status --json`."""
    status = _json("status", "--json")
    if status.get("BackendState") != "Running":
        raise NotLoggedIn
    name = str((status.get("Self") or {}).get("DNSName", "")).rstrip(".")
    if _HOST.fullmatch(name) is None:
        raise NotLoggedIn
    return name


def _published() -> dict[str, list[str]]:
    """host:port -> the local addresses it proxies to, for every address open to the internet."""
    config = _json("funnel", "status", "--json")
    try:
        return {
            address: [str(h.get("Proxy", "")) for h in config["Web"][address]["Handlers"].values()]
            for address, funnel in config.get("AllowFunnel", {}).items()
            if funnel
        }
    except (KeyError, TypeError, AttributeError):
        raise TunnelError from None


def is_up(port: int) -> bool:
    """Whether Funnel publishes this port."""
    return any(
        proxy.rstrip("/").endswith(f":{port}")
        for proxies in _published().values()
        for proxy in proxies
    )


def up(port: int) -> None:
    """Publish the port, and check that it is. Anything unconfirmed is turned off again."""
    require_cli()
    host()  # a clearer refusal than the funnel command's when logged out
    try:
        # With Funnel not enabled the command prints a link and waits: the timeout ends that.
        if _run("funnel", "--bg", HTTPS, str(port)).returncode == 0 and is_up(port):
            return
    except TunnelError:
        pass
    down()  # FunnelStillUp, the more urgent reason, if something is left published
    raise FunnelNotUp


def down() -> None:
    """Turn the public address off. Success means nothing is published, whatever `off` said."""
    done = _run("funnel", HTTPS, "off")
    try:
        published = _published()
    except TunnelError:
        if done.returncode == 0:
            return
        raise FunnelStillUp from None
    if any(address.endswith(":443") for address in published):
        raise FunnelStillUp
