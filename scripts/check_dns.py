"""IPv4 直连探测。对每次重定向重新验证主机和目标地址，不修改系统 DNS。"""
import http.client
import ipaddress
import platform
import re
import socket
import ssl
import urllib.parse as url
from dataclasses import dataclass

TLS = ssl.create_default_context()
TIMEOUT = 7


class ProbeError(Exception):
    """仅包含本地定义的错误，日志中不记录第三方返回内容、URL 参数或凭据。"""


class HTTPStatusError(ProbeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"HTTP {status}")


@dataclass(frozen=True)
class Network:
    dns: str | None = None
    interface: str | None = None

    def __post_init__(self):
        if self.dns:
            ipaddress.IPv4Address(self.dns)
            try:
                import dns.message
            except ImportError as exc:
                raise ValueError("指定 DNS 时请安装 dnspython") from exc
        if self.interface:
            if platform.system() != "Darwin":
                raise ValueError("--interface 仅支持 macOS 的 IP_BOUND_IF")
            socket.if_nametoindex(self.interface)


def public_url(target):
    p = url.urlsplit(target)
    if (p.scheme != "https" or p.port not in (443, None) or p.username is not None
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}", p.hostname or "")
            or p.fragment or "\\" in target or any(ord(c) <= 32 for c in target)):
        raise ProbeError("仅检查无凭据、标准端口的 HTTPS 域名")
    return p


def query(host, network):
    """有虚拟网卡时，DNS 查询和 HTTPS 请求都用同一条物理链路。"""
    import dns.exception
    import dns.message

    question = dns.message.make_query(host, "A")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(3)
        if network.interface:
            sock.setsockopt(socket.IPPROTO_IP, 25, socket.if_nametoindex(network.interface))
        sock.connect((network.dns, 53))
        sock.send(question.to_wire())
        try:
            reply = dns.message.from_wire(sock.recv(65535))
            if not question.is_response(reply):
                raise ProbeError("DNS 响应不匹配")
            return [rr.address for rr in (reply.resolve_chaining().answer or [])]
        except dns.exception.DNSException as exc:
            raise ProbeError("DNS 响应异常") from exc


def resolve(host, network):
    try:
        if network.dns:
            answers = query(host, network)
        else:
            answers = [a[4][0] for a in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)]
    except OSError as exc:
        raise ProbeError("DNS 查询失败") from exc
    if not answers:
        raise ProbeError("DNS 未返回 IPv4 地址")
    ip = ipaddress.IPv4Address(answers[0])
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise ProbeError("DNS 返回非公网地址，请检查代理或路由器 DNS")
    return str(ip)


def fetch(target, network, *, piece=False):
    """固定本次 DNS 返回的公网 IP 建连，原域名用于 Host、SNI 和证书校验。"""
    limit = 16384 if piece else 3500000
    headers = {"User-Agent": "okhttp/4.12.0", "Accept-Encoding": "identity", "Connection": "close"}
    if piece:
        headers["Range"] = f"bytes=0-{limit - 1}"
    for _ in range(4):
        p = public_url(target)
        ip = resolve(p.hostname, network)
        path = url.quote(url.urlunsplit(("", "", p.path or "/", p.query, "")),
                         safe="/?%=&+@$;,~:!*'()-._")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream:
            stream.settimeout(TIMEOUT)
            if network.interface:
                stream.setsockopt(socket.IPPROTO_IP, 25, socket.if_nametoindex(network.interface))
            client = http.client.HTTPSConnection(p.hostname, timeout=TIMEOUT, context=TLS)
            stage = "TCP"
            try:
                stream.connect((ip, 443))
                stage = "TLS"
                client.sock = TLS.wrap_socket(stream, server_hostname=p.hostname)
                stage = "HTTP"
                client.request("GET", path, headers=headers)
                with client.getresponse() as resp:
                    if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                        target = url.urljoin(target, resp.getheader("Location"))
                        continue
                    if resp.status != 200 and not (piece and resp.status == 206):
                        raise HTTPStatusError(resp.status)
                    stage = "响应正文"
                    data = resp.read(limit if piece else limit + 1)
                    if len(data) > limit:
                        raise ProbeError("响应超过大小限制")
                    return data, target
            except (OSError, http.client.HTTPException) as exc:
                raise ProbeError(f"{stage} {type(exc).__name__}") from exc
            finally:
                client.close()
    raise ProbeError("重定向次数超限")
