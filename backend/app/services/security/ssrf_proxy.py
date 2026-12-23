"""
Local SSRF-Filtering HTTP/HTTPS Egress Proxy for Playwright Browser Agent (M2.3 / SPEC_04).

Security invariants:
- Binds strictly to `127.0.0.1:0` using `SO_EXCLUSIVEADDRUSE` on Windows.
- Validates EVERY HTTP request, HTTPS CONNECT tunnel, subresource, and 3xx redirect
  `Location` target:
  - Rejects non-HTTP(S) schemes (`file://`, `ftp://`, `gopher://`, `data:`, etc.).
  - Resolves DNS and blocks loopback (`127.0.0.0/8`, `::1`, `localhost`), RFC 1918
    private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local
    and cloud metadata (`169.254.0.0/16`, `169.254.169.254`, `fe80::/10`), CGNAT
    (`100.64.0.0/10`), multicast/unspecified (`0.0.0.0/8`, `::`, `224.0.0.0/4`,
    `ff00::/8`), unique-local IPv6 (`fc00::/7`), and explicit localhost backend/LLM
    ports (`8080`, `3001`, `11434`, `1234`).
  - Connects directly to the validated resolved IP (mitigating DNS rebinding).
- Provides Playwright launch args (`--proxy-server`, `--proxy-bypass-list="<-loopback>"`,
  `--isolated`, and isolated `<app_data_dir>/downloads_quarantine/`).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from pathlib import Path
from typing import Awaitable, Callable, Optional
from urllib.parse import urljoin, urlsplit

from app.core.config import settings

logger = logging.getLogger(__name__)

ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https"})

# Explicit localhost backend / LLM / router ports blocked unconditionally on loopback targets
BLOCKED_LOCALHOST_PORTS: frozenset[int] = frozenset({8080, 3001, 11434, 1234})

# Explicit blocked CIDRs (belt-and-suspenders alongside ipaddress properties)
_BLOCKED_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("0.0.0.0/8"),         # Unspecified / "this" network
    ipaddress.ip_network("10.0.0.0/8"),        # RFC 1918
    ipaddress.ip_network("100.64.0.0/10"),     # CGNAT (RFC 6598)
    ipaddress.ip_network("127.0.0.0/8"),       # Loopback
    ipaddress.ip_network("169.254.0.0/16"),    # Link-local / cloud metadata (169.254.169.254)
    ipaddress.ip_network("172.16.0.0/12"),     # RFC 1918
    ipaddress.ip_network("192.168.0.0/16"),    # RFC 1918
    ipaddress.ip_network("224.0.0.0/4"),       # Multicast
    ipaddress.ip_network("240.0.0.0/4"),       # Reserved
    ipaddress.ip_network("::/128"),            # Unspecified IPv6
    ipaddress.ip_network("::1/128"),           # Loopback IPv6
    ipaddress.ip_network("fc00::/7"),          # Unique-local IPv6
    ipaddress.ip_network("fe80::/10"),         # Link-local IPv6
    ipaddress.ip_network("ff00::/8"),          # Multicast IPv6
)

_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})

DnsResolver = Callable[[str, int], Awaitable[list[str]]]
UpstreamDialer = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


class SSRFPolicyError(ValueError):
    """Raised when a URL, host, port, or resolved IP violates SSRF egress policy."""


def is_ip_blocked(ip_str: str) -> tuple[bool, str]:
    """Return `(True, reason)` if an IP literal falls in any blocked range."""
    cleaned = (ip_str or "").strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return True, f"Invalid IP address '{ip_str}'."

    # Unwrap IPv4-mapped IPv6 addresses (e.g., ::ffff:127.0.0.1)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    for net in _BLOCKED_NETWORKS:
        if addr.version == net.version and addr in net:
            return True, f"Blocked non-public IP address '{addr}' (matched {net})."

    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return True, f"Blocked non-public IP address '{addr}'."

    return False, ""


async def _default_dns_resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(
        host,
        port,
        type=socket.SOCK_STREAM,
    )
    ips: list[str] = []
    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = str(sockaddr[0])
        if ip not in ips:
            ips.append(ip)
    return ips


async def validate_target_host_port(
    host: str,
    port: int,
    *,
    dns_resolver: Optional[DnsResolver] = None,
) -> str:
    """
    Validate a target `(host, port)`, resolve DNS, block any private/loopback/
    link-local/CGNAT/metadata/multicast IP, and return the first validated IP.
    """
    clean_host = (host or "").strip().strip("[]").rstrip(".").lower()
    if not clean_host:
        raise SSRFPolicyError("Missing target host.")

    if not (1 <= int(port) <= 65535):
        raise SSRFPolicyError(f"Invalid target port: {port}.")

    if clean_host == "localhost" or clean_host.endswith(".localhost"):
        if int(port) in BLOCKED_LOCALHOST_PORTS:
            raise SSRFPolicyError(
                f"Blocked localhost service port '{clean_host}:{port}'."
            )
        raise SSRFPolicyError(f"Blocked loopback hostname '{clean_host}'.")

    # Direct IP literal check before DNS
    try:
        ipaddress.ip_address(clean_host.split("%", 1)[0])
        is_literal = True
    except ValueError:
        is_literal = False

    if is_literal:
        blocked, reason = is_ip_blocked(clean_host)
        if blocked:
            if int(port) in BLOCKED_LOCALHOST_PORTS:
                raise SSRFPolicyError(
                    f"Blocked localhost/private target '{clean_host}:{port}': {reason}"
                )
            raise SSRFPolicyError(reason)
        return clean_host

    resolver = dns_resolver or _default_dns_resolve
    try:
        resolved_ips = await resolver(clean_host, int(port))
    except SSRFPolicyError:
        raise
    except Exception as exc:
        raise SSRFPolicyError(f"DNS resolution failed for '{clean_host}': {exc}") from exc

    if not resolved_ips:
        raise SSRFPolicyError(f"DNS resolution returned no addresses for '{clean_host}'.")

    # Every resolved IP must be public (fail closed if ANY A/AAAA record is private/loopback)
    for ip in resolved_ips:
        blocked, reason = is_ip_blocked(ip)
        if blocked:
            raise SSRFPolicyError(
                f"Host '{clean_host}' resolved to blocked address '{ip}': {reason}"
            )

    return resolved_ips[0]


async def validate_url_target(
    raw_url: str,
    *,
    dns_resolver: Optional[DnsResolver] = None,
) -> tuple[str, str, int, str]:
    """
    Validate an absolute URL for SSRF egress policy.
    Returns `(scheme, host, port, resolved_ip)`.
    """
    url_str = (raw_url or "").strip()
    if not url_str:
        raise SSRFPolicyError("Empty target URL.")

    parsed = urlsplit(url_str)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFPolicyError(f"Blocked disallowed URL scheme '{scheme or 'none'}://'.")

    host = parsed.hostname or ""
    if not host:
        raise SSRFPolicyError("URL is missing a hostname.")

    port = parsed.port or (443 if scheme == "https" else 80)
    resolved_ip = await validate_target_host_port(
        host,
        port,
        dns_resolver=dns_resolver,
    )
    return scheme, host, port, resolved_ip


def get_playwright_quarantine_dir() -> Path:
    """Return `<app_data_dir>/downloads_quarantine/` and ensure it exists."""
    qdir = (settings.app_data_path / "downloads_quarantine").resolve()
    qdir.mkdir(parents=True, exist_ok=True)
    return qdir


def build_playwright_proxy_args(
    proxy_port: int,
    quarantine_dir: Optional[Path] = None,
) -> list[str]:
    """
    Build Playwright MCP CLI hardening arguments routing all browser traffic
    through the local SSRF egress proxy, preventing loopback bypass, isolating
    browser state, and confining downloads to `<app_data_dir>/downloads_quarantine/`.
    """
    qdir = (quarantine_dir or get_playwright_quarantine_dir()).resolve()
    qdir.mkdir(parents=True, exist_ok=True)
    return [
        f"--proxy-server=http://127.0.0.1:{int(proxy_port)}",
        '--proxy-bypass-list=<-loopback>',
        "--isolated",
        f"--output-dir={qdir}",
    ]


def _bind_loopback_exclusive_socket(port: int = 0) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    sock.bind(("127.0.0.1", int(port)))
    sock.listen(128)
    sock.setblocking(False)
    return sock


async def _send_http_error(
    writer: asyncio.StreamWriter,
    status_code: int,
    reason_phrase: str,
    body_text: str,
) -> None:
    body = body_text.encode("utf-8", errors="replace")
    headers = (
        f"HTTP/1.1 {status_code} {reason_phrase}\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"X-OpenSolen-SSRF-Blocked: 1\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii")
    try:
        writer.write(headers + body)
        await writer.drain()
    except Exception:
        pass


async def _pipe_stream(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (asyncio.CancelledError, ConnectionError, OSError):
        pass
    finally:
        try:
            if writer.can_write_eof():
                writer.write_eof()
        except Exception:
            pass


class SSRFEgressProxy:
    """
    Lightweight async loopback HTTP / CONNECT proxy enforcing SSRF rules on
    every request, redirect hop, and subresource.
    """

    def __init__(
        self,
        *,
        dns_resolver: Optional[DnsResolver] = None,
        upstream_dialer: Optional[UpstreamDialer] = None,
        connect_timeout: float = 15.0,
    ) -> None:
        self._dns_resolver = dns_resolver
        self._upstream_dialer = upstream_dialer
        self._connect_timeout = float(connect_timeout)
        self._server: Optional[asyncio.AbstractServer] = None
        self._port: Optional[int] = None

    @property
    def port(self) -> Optional[int]:
        return self._port

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._port is not None

    @property
    def proxy_url(self) -> Optional[str]:
        if self._port is None:
            return None
        return f"http://127.0.0.1:{self._port}"

    async def start(self) -> int:
        if self._server is not None and self._port is not None:
            return self._port
        sock = _bind_loopback_exclusive_socket(0)
        self._port = int(sock.getsockname()[1])
        self._server = await asyncio.start_server(
            self._handle_client,
            sock=sock,
        )
        logger.info("Started SSRF egress proxy on 127.0.0.1:%d", self._port)
        return self._port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None
        self._port = None

    async def _dial_upstream(
        self,
        resolved_ip: str,
        port: int,
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if self._upstream_dialer is not None:
            return await asyncio.wait_for(
                self._upstream_dialer(resolved_ip, port),
                timeout=self._connect_timeout,
            )
        return await asyncio.wait_for(
            asyncio.open_connection(resolved_ip, port),
            timeout=self._connect_timeout,
        )

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            request_line_bytes = await asyncio.wait_for(reader.readline(), timeout=15.0)
            if not request_line_bytes:
                return
            request_line = request_line_bytes.decode("latin-1", errors="replace").strip()
            parts = request_line.split()
            if len(parts) < 3:
                await _send_http_error(writer, 400, "Bad Request", "Malformed proxy request.")
                return

            method, target, version = parts[0].upper(), parts[1], parts[2]

            # Read request headers
            header_lines: list[bytes] = []
            content_length = 0
            host_header = ""
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=15.0)
                if not line or line in (b"\r\n", b"\n"):
                    break
                header_lines.append(line)
                decoded = line.decode("latin-1", errors="replace")
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    kl = k.strip().lower()
                    if kl == "content-length":
                        try:
                            content_length = max(0, int(v.strip()))
                        except ValueError:
                            content_length = 0
                    elif kl == "host":
                        host_header = v.strip()

            if method == "CONNECT":
                await self._handle_connect(target, reader, writer)
                return

            await self._handle_http_forward(
                method=method,
                target=target,
                version=version,
                header_lines=header_lines,
                content_length=content_length,
                host_header=host_header,
                client_reader=reader,
                client_writer=writer,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("SSRF proxy client error: %s", exc)
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _handle_connect(
        self,
        target: str,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        # Target is host:port (or [ipv6]:port)
        raw = target.strip()
        if "://" in raw:
            await _send_http_error(
                client_writer, 403, "Forbidden", "SSRF blocked: scheme not permitted in CONNECT."
            )
            return

        if raw.startswith("[") and "]:" in raw:
            host_part, port_part = raw[1:].split("]:", 1)
        elif ":" in raw:
            host_part, port_part = raw.rsplit(":", 1)
        else:
            host_part, port_part = raw, "443"

        try:
            port = int(port_part)
            resolved_ip = await validate_target_host_port(
                host_part,
                port,
                dns_resolver=self._dns_resolver,
            )
        except (ValueError, SSRFPolicyError) as exc:
            await _send_http_error(client_writer, 403, "Forbidden", f"SSRF blocked: {exc}")
            return

        try:
            up_reader, up_writer = await self._dial_upstream(resolved_ip, port)
        except Exception as exc:
            await _send_http_error(client_writer, 502, "Bad Gateway", f"Upstream error: {exc}")
            return

        try:
            client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await client_writer.drain()
            t1 = asyncio.create_task(_pipe_stream(client_reader, up_writer))
            t2 = asyncio.create_task(_pipe_stream(up_reader, client_writer))
            await asyncio.gather(t1, t2, return_exceptions=True)
        finally:
            try:
                up_writer.close()
                await up_writer.wait_closed()
            except Exception:
                pass

    async def _handle_http_forward(
        self,
        *,
        method: str,
        target: str,
        version: str,
        header_lines: list[bytes],
        content_length: int,
        host_header: str,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        # Reconstruct absolute URL if origin-form was sent
        if "://" in target or target.lower().startswith(("file:", "data:", "javascript:", "gopher:", "ftp:")):
            full_url = target
        elif host_header:
            full_url = f"http://{host_header}{target if target.startswith('/') else '/' + target}"
        else:
            await _send_http_error(client_writer, 400, "Bad Request", "Missing Host header.")
            return

        try:
            scheme, host, port, resolved_ip = await validate_url_target(
                full_url,
                dns_resolver=self._dns_resolver,
            )
        except SSRFPolicyError as exc:
            await _send_http_error(client_writer, 403, "Forbidden", f"SSRF blocked: {exc}")
            return

        if scheme != "http":
            await _send_http_error(
                client_writer,
                403,
                "Forbidden",
                "SSRF blocked: plain HTTP proxy only forwards http:// (use CONNECT for https://).",
            )
            return

        parsed = urlsplit(full_url)
        origin_path = parsed.path or "/"
        if parsed.query:
            origin_path = f"{origin_path}?{parsed.query}"

        body_bytes = b""
        if content_length > 0:
            body_bytes = await asyncio.wait_for(
                client_reader.readexactly(min(content_length, 10 * 1024 * 1024)),
                timeout=30.0,
            )

        # Strip hop-by-hop proxy headers and force Connection: close for clean framing
        fwd_headers: list[bytes] = []
        has_host = False
        for raw_line in header_lines:
            decoded = raw_line.decode("latin-1", errors="replace")
            if ":" not in decoded:
                continue
            k, _v = decoded.split(":", 1)
            kl = k.strip().lower()
            if kl in ("proxy-connection", "proxy-authorization", "connection", "keep-alive"):
                continue
            if kl == "host":
                has_host = True
            fwd_headers.append(raw_line)
        if not has_host:
            host_val = f"{host}:{port}" if port != 80 else host
            fwd_headers.append(f"Host: {host_val}\r\n".encode("latin-1"))
        fwd_headers.append(b"Connection: close\r\n")

        try:
            up_reader, up_writer = await self._dial_upstream(resolved_ip, port)
        except Exception as exc:
            await _send_http_error(client_writer, 502, "Bad Gateway", f"Upstream error: {exc}")
            return

        try:
            req_head = f"{method} {origin_path} HTTP/1.1\r\n".encode("latin-1")
            up_writer.write(req_head + b"".join(fwd_headers) + b"\r\n" + body_bytes)
            await up_writer.drain()

            # Read upstream status line & headers first to inspect 3xx Location redirects!
            status_line = await asyncio.wait_for(up_reader.readline(), timeout=30.0)
            if not status_line:
                await _send_http_error(client_writer, 502, "Bad Gateway", "Empty upstream response.")
                return

            resp_headers: list[bytes] = []
            status_code = 0
            status_parts = status_line.decode("latin-1", errors="replace").split()
            if len(status_parts) >= 2:
                try:
                    status_code = int(status_parts[1])
                except ValueError:
                    status_code = 0

            location_header: Optional[str] = None
            while True:
                hline = await asyncio.wait_for(up_reader.readline(), timeout=30.0)
                if not hline or hline in (b"\r\n", b"\n"):
                    break
                resp_headers.append(hline)
                decoded = hline.decode("latin-1", errors="replace")
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    if k.strip().lower() == "location":
                        location_header = v.strip()

            # Validate 3xx redirect hop immediately before returning it to the browser!
            if status_code in _REDIRECT_STATUSES and location_header:
                redirect_target = urljoin(full_url, location_header)
                try:
                    await validate_url_target(
                        redirect_target,
                        dns_resolver=self._dns_resolver,
                    )
                except SSRFPolicyError as exc:
                    logger.warning(
                        "SSRF proxy blocked redirect hop %s -> %s: %s",
                        full_url,
                        redirect_target,
                        exc,
                    )
                    await _send_http_error(
                        client_writer,
                        403,
                        "Forbidden",
                        f"SSRF blocked redirect to '{redirect_target}': {exc}",
                    )
                    return

            # Safe response: forward status, headers, and stream body
            client_writer.write(status_line + b"".join(resp_headers) + b"\r\n")
            await client_writer.drain()
            await _pipe_stream(up_reader, client_writer)
        finally:
            try:
                up_writer.close()
                await up_writer.wait_closed()
            except Exception:
                pass


ssrf_proxy = SSRFEgressProxy()
