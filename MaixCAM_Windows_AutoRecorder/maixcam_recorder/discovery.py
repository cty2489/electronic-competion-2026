from __future__ import annotations

import base64
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from .platform_utils import subprocess_options


StatusCallback = Callable[[str], None]


@dataclass(frozen=True)
class NetworkInterface:
    name: str
    index: int
    address: str
    prefix_length: int
    gateway: str = ""
    score: int = 0

    @property
    def network(self) -> ipaddress.IPv4Network:
        return ipaddress.ip_network(
            f"{self.address}/{self.prefix_length}", strict=False
        )


@dataclass(frozen=True)
class DiscoveryResult:
    address: str
    interface: NetworkInterface
    stream_url: str


_VIRTUAL_WORDS = (
    "loopback",
    "vethernet",
    "hyper-v",
    "wsl",
    "vmware",
    "virtualbox",
    "tailscale",
    "zerotier",
    "vpn",
    "tap",
    "tunnel",
)
_WIRELESS_WORDS = ("wi-fi", "wifi", "wlan", "wireless", "无线")


def _interface_score(name: str, address: ipaddress.IPv4Address, gateway: str) -> int:
    lowered = name.lower()
    score = 0
    if gateway:
        score += 100
    if any(word in lowered for word in _WIRELESS_WORDS):
        score += 60
    if address.is_private:
        score += 20
    if address.is_link_local:
        score -= 500
    if any(word in lowered for word in _VIRTUAL_WORDS):
        score -= 200
    return score


def _powershell_executable() -> Optional[str]:
    for candidate in ("powershell.exe", "pwsh.exe", "powershell", "pwsh"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _run_powershell_json(script: str, timeout: float = 8.0) -> object:
    executable = _powershell_executable()
    if not executable:
        raise RuntimeError("PowerShell not found")
    wrapped = (
        "[Console]::OutputEncoding = "
        "[System.Text.UTF8Encoding]::new($false);\n" + script
    )
    encoded = base64.b64encode(wrapped.encode("utf-16le")).decode("ascii")
    completed = subprocess.run(
        [
            executable,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
        **subprocess_options(),
    )
    if completed.returncode != 0:
        error = completed.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(error or f"PowerShell exited {completed.returncode}")
    text = completed.stdout.decode("utf-8-sig", errors="replace").strip()
    if not text:
        return []
    return json.loads(text)


def _as_records(value: object) -> list[dict[str, object]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _windows_interfaces() -> list[NetworkInterface]:
    records = _as_records(
        _run_powershell_json(
            r"""
$items = @()
Get-NetIPConfiguration | ForEach-Object {
    $cfg = $_
    if ($null -ne $cfg.NetAdapter -and $cfg.NetAdapter.Status -eq 'Up') {
        foreach ($addr in @($cfg.IPv4Address)) {
            if ($null -ne $addr) {
                $gateway = ''
                if ($null -ne $cfg.IPv4DefaultGateway) {
                    $gateway = @($cfg.IPv4DefaultGateway)[0].NextHop
                }
                $items += [PSCustomObject]@{
                    Name = [string]$cfg.InterfaceAlias
                    Index = [int]$cfg.InterfaceIndex
                    Address = [string]$addr.IPAddress
                    PrefixLength = [int]$addr.PrefixLength
                    Gateway = [string]$gateway
                }
            }
        }
    }
}
@($items) | ConvertTo-Json -Depth 3 -Compress
"""
        )
    )
    interfaces: list[NetworkInterface] = []
    for record in records:
        try:
            address = ipaddress.IPv4Address(str(record.get("Address", "")))
            if address.is_loopback or address.is_unspecified or address.is_link_local:
                continue
            name = str(record.get("Name", "网络接口"))
            gateway = str(record.get("Gateway", "") or "")
            prefix = int(record.get("PrefixLength", 24))
            if not 1 <= prefix <= 32:
                prefix = 24
            interfaces.append(
                NetworkInterface(
                    name=name,
                    index=int(record.get("Index", 0)),
                    address=str(address),
                    prefix_length=prefix,
                    gateway=gateway,
                    score=_interface_score(name, address, gateway),
                )
            )
        except (TypeError, ValueError, ipaddress.AddressValueError):
            continue
    return interfaces


def _fallback_interfaces() -> list[NetworkInterface]:
    addresses: set[str] = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 53))
            addresses.add(str(sock.getsockname()[0]))
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(str(info[4][0]))
    except OSError:
        pass

    interfaces: list[NetworkInterface] = []
    for index, text in enumerate(sorted(addresses), start=1):
        try:
            address = ipaddress.IPv4Address(text)
        except ipaddress.AddressValueError:
            continue
        if address.is_loopback or address.is_unspecified or address.is_link_local:
            continue
        name = "自动检测网络"
        interfaces.append(
            NetworkInterface(
                name=name,
                index=index,
                address=str(address),
                prefix_length=24,
                score=_interface_score(name, address, ""),
            )
        )
    return interfaces


def list_network_interfaces() -> list[NetworkInterface]:
    interfaces: list[NetworkInterface] = []
    if os.name == "nt":
        try:
            interfaces = _windows_interfaces()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            interfaces = []
    if not interfaces:
        interfaces = _fallback_interfaces()

    unique: dict[tuple[str, str], NetworkInterface] = {}
    for interface in interfaces:
        key = (interface.name, interface.address)
        current = unique.get(key)
        if current is None or interface.score > current.score:
            unique[key] = interface
    return sorted(unique.values(), key=lambda item: item.score, reverse=True)


def list_neighbors(interface: NetworkInterface) -> list[str]:
    if os.name != "nt":
        return []
    try:
        raw = _run_powershell_json(
            rf"""
$items = @(Get-NetNeighbor -InterfaceIndex {int(interface.index)} -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object {{ $_.State -ne 'Unreachable' -and $_.State -ne 'Incomplete' }} |
    ForEach-Object {{ [string]$_.IPAddress }})
$items | ConvertTo-Json -Compress
"""
        )
        if isinstance(raw, str):
            return [raw]
        if isinstance(raw, list):
            return [str(item) for item in raw]
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return []
    return []


def _connect_socket(
    host: str,
    port: int,
    timeout: float,
    source_address: str = "",
) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        if source_address:
            sock.bind((source_address, 0))
        sock.connect((host, port))
        return sock
    except Exception:
        sock.close()
        raise


def tcp_port_open(
    host: str,
    port: int,
    timeout: float,
    source_address: str = "",
) -> bool:
    try:
        with _connect_socket(host, port, timeout, source_address):
            return True
    except OSError:
        return False


def verify_stream(
    host: str,
    port: int,
    path: str,
    timeout: float,
    source_address: str = "",
) -> bool:
    """Verify HTTP 200 plus a JPEG start marker from the live endpoint."""
    request = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "User-Agent: MaixCAM-AutoRecorder/1.0\r\n"
        "Accept: multipart/x-mixed-replace,image/jpeg,*/*\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii", errors="strict")
    deadline = time.monotonic() + timeout
    try:
        with _connect_socket(host, port, timeout, source_address) as sock:
            sock.sendall(request)
            data = bytearray()
            header_end = -1
            content_type = ""
            while time.monotonic() < deadline and len(data) < 256 * 1024:
                remaining = max(0.1, deadline - time.monotonic())
                sock.settimeout(min(0.5, remaining))
                try:
                    chunk = sock.recv(8192)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                data.extend(chunk)
                if header_end < 0:
                    header_end = data.find(b"\r\n\r\n")
                    if header_end >= 0:
                        header = bytes(data[:header_end]).decode(
                            "iso-8859-1", errors="replace"
                        )
                        lines = header.split("\r\n")
                        if not lines or " 200 " not in f" {lines[0]} ":
                            return False
                        for line in lines[1:]:
                            if line.lower().startswith("content-type:"):
                                content_type = line.split(":", 1)[1].strip().lower()
                                break
                        if not (
                            "multipart" in content_type
                            or "jpeg" in content_type
                            or "jpg" in content_type
                        ):
                            return False
                if header_end >= 0:
                    body = data[header_end + 4 :]
                    if b"\xff\xd8" in body:
                        return True
    except OSError:
        return False
    return False


def _matching_interface(
    address: str, interfaces: list[NetworkInterface]
) -> NetworkInterface:
    target = ipaddress.IPv4Address(address)
    for interface in interfaces:
        if target in interface.network:
            return interface
    return interfaces[0]


def scan_candidates(
    interface: NetworkInterface,
    neighbors: Iterable[str],
    max_hosts: int,
) -> list[str]:
    network = interface.network
    if network.num_addresses - 2 > max_hosts:
        # Phone hotspots are normally /24. Limit unexpectedly broad adapters
        # to the /24 containing this host rather than scanning thousands.
        network = ipaddress.ip_network(f"{interface.address}/24", strict=False)

    result: list[str] = []
    seen: set[str] = {interface.address}
    for value in neighbors:
        try:
            address = ipaddress.IPv4Address(value)
        except ipaddress.AddressValueError:
            continue
        text = str(address)
        if address in network and text not in seen:
            seen.add(text)
            result.append(text)

    for address in network.hosts():
        text = str(address)
        if text not in seen:
            seen.add(text)
            result.append(text)
        if len(result) >= max_hosts:
            break
    return result


class DeviceDiscovery:
    def __init__(
        self,
        *,
        port: int,
        path: str,
        connect_timeout: float,
        probe_timeout: float,
        workers: int,
        max_hosts: int,
    ) -> None:
        self.port = port
        self.path = path
        self.connect_timeout = connect_timeout
        self.probe_timeout = probe_timeout
        self.workers = workers
        self.max_hosts = max_hosts

    def _result(
        self, address: str, interface: NetworkInterface
    ) -> DiscoveryResult:
        return DiscoveryResult(
            address=address,
            interface=interface,
            stream_url=f"http://{address}:{self.port}{self.path}",
        )

    def _try_direct(
        self,
        address: str,
        interfaces: list[NetworkInterface],
    ) -> Optional[DiscoveryResult]:
        if not address:
            return None
        try:
            ipaddress.IPv4Address(address)
        except ipaddress.AddressValueError:
            return None
        interface = _matching_interface(address, interfaces)
        source = interface.address if ipaddress.IPv4Address(address) in interface.network else ""
        if verify_stream(
            address,
            self.port,
            self.path,
            self.probe_timeout,
            source,
        ):
            return self._result(address, interface)
        return None

    def discover(
        self,
        interfaces: list[NetworkInterface],
        *,
        manual_ip: str = "",
        last_ip: str = "",
        stop_event: Optional[threading.Event] = None,
        status_callback: Optional[StatusCallback] = None,
    ) -> Optional[DiscoveryResult]:
        if not interfaces:
            return None
        stop_event = stop_event or threading.Event()
        status_callback = status_callback or (lambda _: None)

        tried: set[str] = set()
        for label, address in (("手动地址", manual_ip), ("上次地址", last_ip)):
            if stop_event.is_set() or not address or address in tried:
                continue
            tried.add(address)
            status_callback(f"正在检查{label} {address}")
            result = self._try_direct(address, interfaces)
            if result:
                return result

        for interface in interfaces:
            if stop_event.is_set():
                return None
            status_callback(
                f"正在扫描 {interface.name}（{interface.address}）"
            )
            candidates = [
                address
                for address in scan_candidates(
                    interface, list_neighbors(interface), self.max_hosts
                )
                if address not in tried
            ]
            if not candidates:
                continue

            open_hosts: list[str] = []
            worker_count = max(1, min(self.workers, len(candidates)))
            with ThreadPoolExecutor(
                max_workers=worker_count, thread_name_prefix="port-scan"
            ) as executor:
                futures = {
                    executor.submit(
                        tcp_port_open,
                        address,
                        self.port,
                        self.connect_timeout,
                        interface.address,
                    ): address
                    for address in candidates
                }
                for future in as_completed(futures):
                    if stop_event.is_set():
                        for pending in futures:
                            pending.cancel()
                        return None
                    address = futures[future]
                    try:
                        if future.result():
                            open_hosts.append(address)
                    except OSError:
                        continue

            for address in open_hosts:
                if stop_event.is_set():
                    return None
                tried.add(address)
                if verify_stream(
                    address,
                    self.port,
                    self.path,
                    self.probe_timeout,
                    interface.address,
                ):
                    return self._result(address, interface)
        return None
