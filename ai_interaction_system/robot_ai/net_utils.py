"""局域网安全 HTTP 工具：对 localhost 与内网 IP 自动绕过系统 HTTP_PROXY，彻底避免代理劫持报 HTTP 400/502."""

from __future__ import annotations

import ipaddress
import urllib.parse
import urllib.request
from typing import Any


_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def is_local_or_lan_url(url: str) -> bool:
    """判断 URL 主机是否为本机回环或局域网私有 IP."""
    try:
        host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
    except ValueError:
        return False
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def urlopen_smart(req: urllib.request.Request | str, timeout: float = 8.0) -> Any:
    """局域网/本机直连（绕过 Clash 等系统代理），公网请求遵循系统网络配置."""
    url = req.full_url if isinstance(req, urllib.request.Request) else req
    if is_local_or_lan_url(url):
        return _DIRECT_OPENER.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)
