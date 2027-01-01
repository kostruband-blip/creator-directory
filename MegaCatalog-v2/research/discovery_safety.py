"""Public-internet-only, DNS-pinned transport policy for shared Fetch.

No environment proxies. Every redirect is revalidated before connection; HTTPS
still verifies the original hostname. No URL/error bodies are logged here.
"""
import http.client
import ipaddress
import re
import socket
import urllib.request
from urllib.parse import urlsplit, urlunsplit, parse_qsl, quote, unquote_plus


class UnsafeURL(ValueError):
    pass


_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def safe_target(value):
    """Цель для диагностики: scheme://hostname[:port]/path без userinfo, query и fragment.

    Управляющие символы удаляются. Не разбираемый ввод даёт пустую строку.
    """
    try:
        text = str(value)
        p = urlsplit(text)
        host = p.hostname or ""
        port = p.port
    except (ValueError, TypeError):
        return ""
    if not host:
        return ""
    netloc = host + (":" + str(port) if port is not None else "")
    result = (p.scheme.lower() + "://" if p.scheme else "") + netloc + (p.path or "")
    return _CONTROL_RE.sub("", result)


def unsafe_error_detail(error):
    """Санитизированный текст UnsafeURL для архива (None для остальных исключений).

    Каждый http(s)-URL внутри текста заменяется на scheme://host[:port]/path
    (без userinfo, query и fragment), управляющие символы удаляются.
    """
    if not isinstance(error, UnsafeURL):
        return None
    text = _CONTROL_RE.sub("", str(error))
    text = re.sub(r"https?://[^\s]+", lambda m: safe_target(m.group(0)) or "<url>", text)
    return text or None


_SECRET_KEY_RE = re.compile(
    r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie|x-api-key|api[_-]?key|access_token|"
    r"refresh_token|token|password|passwd|secret|session|jwt|signature)\b\s*[:=]\s*[^\s,;&]+")
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def safe_error_message(error, limit=200):
    """Короткое безопасное сообщение исключения для строки диагностики (fetch_results).

    Берётся только первая строка (тела ответов и многострочные дампы не попадают), управляющие
    символы удаляются, каждый http(s)-URL заменяется на scheme://host/path (без query и fragment),
    значения ключей с токенами/паролями/cookie и заголовки авторизации маскируются, e-mail
    заменяется. Пустой результат — пустая строка: сообщение не выдумывается.
    """
    try:
        text = str(error)
    except Exception:  # noqa: BLE001 - сообщение недоступно: диагностика остаётся пустой
        return ""
    text = text.split("\n", 1)[0].split("\r", 1)[0]
    text = _CONTROL_RE.sub(" ", text)
    text = re.sub(r"https?://[^\s]+", lambda m: safe_target(m.group(0)) or "<url>", text)
    text = _BEARER_RE.sub(lambda m: m.group(1) + " <redacted>", text)
    text = _SECRET_KEY_RE.sub(lambda m: m.group(1) + "=<redacted>", text)
    text = _EMAIL_RE.sub("<email>", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[: limit - 3] + "..." if len(text) > limit else text


def _unsafe(code, value=None):
    """UnsafeURL с подкодом отказа и санитизированной целью (политика не меняется)."""
    target = safe_target(value) if value is not None else ""
    return UnsafeURL(f"{code}: {target}" if target else code)


def public_ip(value):
    ip = ipaddress.ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return False
    embedded = [getattr(ip, "ipv4_mapped", None), getattr(ip, "sixtofour", None)]
    embedded += list(getattr(ip, "teredo", None) or [])
    return all(public_ip(address) for address in embedded if address is not None)


def normalize_url(value):
    if not isinstance(value, str) or len(value) > 4096 or re.search(r"[\x00-\x20\x7f\\]", value):
        raise _unsafe("invalid_url", value)
    try:
        p = urlsplit(value)
        host = (p.hostname or "").encode("idna").decode().lower().rstrip(".")
        port = p.port
    except (ValueError, UnicodeError):
        raise _unsafe("invalid_authority", value) from None
    if p.scheme.lower() not in {"http", "https"} or not host or "%" in host or p.username is not None or p.password is not None:
        raise _unsafe("invalid_authority", value)
    if port not in {None, 80, 443}:
        raise _unsafe("port_not_allowed", value)
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home", ".lan")) or "." not in host and ":" not in host:
        raise _unsafe("internal_hostname", value)
    try:
        ip = ipaddress.ip_address(host)
        if not public_ip(ip):
            raise _unsafe("non_public_ip", value)
    except ValueError as exc:
        if isinstance(exc, UnsafeURL):
            raise
    # Never retain credential-bearing URLs in registry/logs.
    sensitive = re.compile(r"^(?:token|access_token|refresh_token|api[_-]?key|x-api-key|password|secret|signature|auth|authorization|session|jwt|x-amz-signature|x-goog-credential)$", re.I)
    if any(sensitive.fullmatch(key) for key, _ in parse_qsl(p.query, keep_blank_values=True)):
        raise _unsafe("credential_query", value)
    def percent(match):
        char = chr(int(match[1], 16))
        return char if char.isascii() and (char.isalnum() or char in "-._~") else "%" + match[1].upper()
    if re.search(r"%(?![0-9a-fA-F]{2})", p.path + p.query):
        raise _unsafe("invalid_escape", value)
    authority = "[" + host + "]" if ":" in host else host
    if port is not None and port != (443 if p.scheme.lower() == "https" else 80):
        authority += ":" + str(port)
    # Encode Unicode without decoding reserved escapes. Remove RFC dot segments,
    # but preserve significant repeated/trailing slashes and query order/values.
    path = re.sub(r"%([0-9a-fA-F]{2})", percent, p.path or "/")
    segments = []
    for segment in path.split("/"):
        if segment == "..":
            if len(segments)>1:
                segments.pop()
        elif segment != ".":
            segments.append(segment)
    normalized_path = "/".join(segments) or "/"
    if path.endswith(("/.", "/..")) and not normalized_path.endswith("/"):
        normalized_path += "/"
    normalized_path = quote(normalized_path, safe="/%:@!$&'()*+,;=-._~")
    # Трекинговые параметры (googsrc, utm_*) не меняют страницу: удаляем только такие пары,
    # остальные исходные фрагменты сохраняем в исходном порядке и форме.
    def is_tracking(part):
        name = unquote_plus(part.split("=", 1)[0]).lower()
        return name == "googsrc" or name.startswith("utm_")
    kept = [part for part in p.query.split("&") if not is_tracking(part)]
    query = quote("&".join(kept), safe="%/?@!$&'()*+,;=:-._~[]")
    return urlunsplit((p.scheme.lower(), authority, normalized_path, query, ""))


class NetworkPolicy:
    def __init__(self, allowed_hosts, authorize=None, resolver=None):
        self.allowed_hosts = set(allowed_hosts)
        self.authorize = authorize
        self.resolver = resolver or socket.getaddrinfo

    def resolve(self, url, check_robots=True):
        url = normalize_url(url)
        p = urlsplit(url)
        if p.hostname not in self.allowed_hosts:
            raise _unsafe("host_not_allowed", url)
        if check_robots and self.authorize and not self.authorize(url):
            raise _unsafe("robots_not_authorized", url)
        answers = self.resolver(p.hostname, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
        if not answers:
            raise _unsafe("dns_empty", url)
        for _, _, _, _, addr in answers:
            ip = ipaddress.ip_address(addr[0])
            if not public_ip(ip):
                raise _unsafe("dns_non_public_ip", url)
        return answers


def guarded_open(request, policy, timeout):
    """Used only by automatic_pipeline._fetch_page_direct, not a retry owner."""
    redirects = []
    class Redirect(urllib.request.HTTPRedirectHandler):
        max_redirections = 5
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            from research.automatic_pipeline import filtered_headers, utc_now
            # urllib normally drains redirect bodies without a size limit.
            # Consume at most 64KiB+1, recording exact received bytes; never
            # follow an oversized response or a forbidden destination.
            data = fp.read(65537)
            redirects.append({"via":"direct", "http_status":code,
                "raw_bytes":data,"body_truncated":len(data)>65536,
                "content_type":headers.get_content_type(),"charset":headers.get_content_charset() or "utf-8",
                "transport_url":req.full_url,"final_url":req.full_url,
                "response_headers":filtered_headers(headers),"received_at":utc_now(),
                "outcome":"redirect"})
            if len(data)>65536:
                raise _unsafe("redirect_body_limit", req.full_url)
            policy.resolve(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    def connect(cls):
        def factory(host, **kwargs):
            connection = cls(host, **kwargs)
            def pinned(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
                scheme = "https" if cls is http.client.HTTPSConnection else "http"
                answers = policy.resolve(scheme + "://" + host + "/", check_robots=False)
                last = None
                for family, kind, proto, _, addr in answers:
                    sock = socket.socket(family, kind, proto)
                    try:
                        if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                            sock.settimeout(timeout)
                        if source_address:
                            sock.bind(source_address)
                        sock.connect(addr)
                        return sock
                    except OSError as exc:
                        sock.close()
                        last = exc
                raise last or UnsafeURL("connection_failed")
            connection._create_connection = pinned
            return connection
        return factory

    class HTTP(urllib.request.HTTPHandler):
        def http_open(self, req):
            policy.resolve(req.full_url)
            return self.do_open(connect(http.client.HTTPConnection), req)

    class HTTPS(urllib.request.HTTPSHandler):
        def https_open(self, req):
            policy.resolve(req.full_url)
            return self.do_open(connect(http.client.HTTPSConnection), req, context=self._context)

    policy.resolve(request.full_url)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Redirect(), HTTP(), HTTPS())
    try:
        response = opener.open(request, timeout=timeout)
        response.redirect_attempts = redirects
        return response
    except Exception as error:
        error.redirect_attempts = redirects
        raise
