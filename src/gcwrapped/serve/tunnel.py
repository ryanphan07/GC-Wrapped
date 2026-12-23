"""Tailscale Funnel (D154), through the `tailscale` CLI. Its output is read, never printed: it
names the machine and the tailnet.

Funnel publishes https://<host>.ts.net on the public internet and proxies it to one local port. TLS
ends on this machine. A background funnel survives restarts, so `down` is how it is turned off.

It is state of the whole machine, shared by every env file. So `up` and `down` first read what the
HTTPS address serves, and change nothing if that is anything but this port or cannot be read (D160).

`funnel status --json` is the whole serve config: the background one at the top level, and one per
`tailscale funnel` or `serve` running in a terminal under `Foreground`. Both are read. A serve open
to the tailnet only is not published, but it holds the address all the same. `off` edits the top
level alone, and a foreground one belongs to its terminal, so it is reported, not stopped. Tailscale
Services are ignored: this project makes none.
"""

import json
import re
import shutil
import subprocess
from typing import Any, NamedTuple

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
    reason = (
        "Funnel could not be turned off (stop any tailscale funnel running in a "
        "terminal, or run: tailscale funnel reset)"
    )


class OtherPort(TunnelError):
    reason = "the public HTTPS address already serves something else"


class StatusUnreadable(TunnelError):
    reason = "the Funnel status could not be read"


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


class _Served(NamedTuple):
    address: str  # ends ":<port>"
    proxies: list[str]  # the local addresses it proxies to; none for anything else
    public: bool  # open to the internet (Funnel), not to the tailnet only


def _served() -> list[_Served]:
    """Everything the config serves, the background config and the foreground ones alike."""
    top = _json("funnel", "status", "--json")
    served: list[_Served] = []
    try:
        for config in (top, *top.get("Foreground", {}).values()):
            web = config.get("Web", {})
            funnel = config.get("AllowFunnel", {})
            for address, entry in web.items():
                proxies = [str(h.get("Proxy", "")) for h in entry["Handlers"].values()]
                served.append(_Served(address, proxies, bool(funnel.get(address))))
            forwarded = {p for p, h in config.get("TCP", {}).items() if h.get("TCPForward")}
            served += [_Served(f":{p}", [], False) for p in forwarded]
            for address, on in funnel.items():
                if on and address not in web:
                    if address.rpartition(":")[2] not in forwarded:
                        raise TunnelError  # published, and nothing says what is behind it
                    served.append(_Served(address, [], True))
    except (KeyError, TypeError, AttributeError):
        raise TunnelError from None
    return served


def _proxies_to(proxy: str, port: int) -> bool:
    return proxy.rstrip("/").endswith(f":{port}")


def is_up(port: int) -> bool:
    """Whether Funnel publishes this port."""
    return any(s.public and any(_proxies_to(p, port) for p in s.proxies) for s in _served())


def points_elsewhere(port: int) -> bool:
    """Whether the HTTPS address serves anything but this port, to the internet or to the tailnet
    only; False when it serves nothing (D160). One handler for something else, or none that can be
    seen, is enough to leave it alone."""
    try:
        served = _served()
    except CliMissing:
        raise
    except TunnelError:
        raise StatusUnreadable from None
    return any(
        not s.proxies or not all(_proxies_to(p, port) for p in s.proxies)
        for s in served
        if s.address.endswith(":443")
    )


def require_off_or_own(port: int) -> None:
    if points_elsewhere(port):
        raise OtherPort


def up(port: int) -> None:
    """Publish the port, and check that it is. Anything unconfirmed is turned off again, unless
    it is now another port's."""
    require_cli()
    host()  # a clearer refusal than the funnel command's when logged out
    require_off_or_own(port)
    try:
        # With Funnel not enabled the command prints a link and waits: the timeout ends that.
        if _run("funnel", "--bg", HTTPS, str(port)).returncode == 0 and is_up(port):
            return
    except TunnelError:
        pass
    try:
        elsewhere = points_elsewhere(port)
    except StatusUnreadable:
        elsewhere = False  # it was off or this port's just now, so what is there is this run's
    if not elsewhere:
        _off()  # FunnelStillUp, the more urgent reason, if something is left published
    raise FunnelNotUp


def down(port: int) -> bool:
    """Turn the public address off if it is this port's. False: it serves something else and was
    left as it is."""
    if points_elsewhere(port):
        return False
    _off()
    return True


def _off() -> None:
    """Success means nothing is published, whatever `off` said."""
    done = _run("funnel", HTTPS, "off")
    try:
        served = _served()
    except TunnelError:
        if done.returncode == 0:
            return
        raise FunnelStillUp from None
    if any(s.public and s.address.endswith(":443") for s in served):
        raise FunnelStillUp
