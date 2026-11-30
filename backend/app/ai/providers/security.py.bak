"""Endpoint validation (SSRF protection) and API-key encryption for the optional provider."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

from app.core.config import get_settings

BLOCKED_SUFFIXES = (".local", ".internal", ".localhost", ".lan", ".home", ".corp", ".intranet")


class EndpointError(ValueError):
    pass


def allowed_hosts() -> set[str]:
    return {h.strip().lower() for h in get_settings().ai_provider_allowed_hosts.split(",") if h.strip()}


def _ip_ok(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return a.is_global and not (a.is_multicast or a.is_reserved or a.is_loopback or a.is_link_local or a.is_private)


def validate_endpoint(url: str, resolve: bool = True) -> str:
    """Return the normalised base URL or raise EndpointError.

    Rules: https only (http only for an explicitly allowlisted host); no credentials, query or fragment in the URL;
    default port unless allowlisted; host must not be a private/loopback/link-local/metadata address — checked for the
    literal and for every DNS answer. Allowlisted hosts (AI_PROVIDER_ALLOWED_HOSTS) are the administrator's explicit
    exception for self-hosted model servers.
    """
    if not url or len(url) > 300:
        raise EndpointError("Укажите адрес API (до 300 символов)")
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if not host:
        raise EndpointError("В адресе нет имени хоста")
    if parts.username or parts.password or "@" in parts.netloc:
        raise EndpointError("Учётные данные в адресе запрещены — ключ задаётся отдельным полем")
    if parts.query or parts.fragment:
        raise EndpointError("Адрес не должен содержать параметры запроса или фрагмент")
    allow = host in allowed_hosts()
    if parts.scheme != "https" and not (allow and parts.scheme == "http"):
        raise EndpointError("Разрешён только HTTPS")
    try:
        port = parts.port
    except ValueError as e:
        raise EndpointError("Некорректный порт") from e
    if port not in (None, 443) and not allow:
        raise EndpointError("Нестандартный порт разрешён только для хостов из AI_PROVIDER_ALLOWED_HOSTS")
    if not allow:
        if host == "localhost" or host.endswith(BLOCKED_SUFFIXES) or host in ("metadata.google.internal", "metadata"):
            raise EndpointError("Внутренние адреса запрещены (защита от SSRF)")
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None and not _ip_ok(host):
            raise EndpointError("Адрес указывает на внутреннюю сеть (защита от SSRF)")
        if resolve and literal is None:
            try:
                infos = socket.getaddrinfo(host, port or 443, proto=socket.IPPROTO_TCP)
            except socket.gaierror as e:
                raise EndpointError("Имя хоста не разрешается в DNS") from e
            ips = {i[4][0] for i in infos}
            if not ips or not all(_ip_ok(ip) for ip in ips):
                raise EndpointError("Имя хоста разрешается во внутренний адрес (защита от SSRF)")
    path = parts.path.rstrip("/")
    return f"{parts.scheme}://{parts.netloc}{path}"


# ------------------------------------------------------------------------------------------------ secrets

class SecretsUnavailable(RuntimeError):
    pass


def _fernet():
    from cryptography.fernet import Fernet

    key = get_settings().ai_secrets_key
    if not key:
        raise SecretsUnavailable("Не задан AI_SECRETS_KEY: хранение ключа API в базе отключено. Задайте ключ шифрования в окружении "
                                 "или передайте ключ API переменной AI_API_KEY.")
    try:
        return Fernet(key.encode())
    except Exception as e:  # malformed key
        raise SecretsUnavailable("AI_SECRETS_KEY имеет неверный формат (нужен ключ Fernet, 32 байта base64)") from e


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token: str) -> str:
    from cryptography.fernet import InvalidToken

    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise SecretsUnavailable("Ключ API не расшифровывается текущим AI_SECRETS_KEY — сохраните ключ заново") from e


def hint(secret: str) -> str:
    return "…" + secret[-4:] if len(secret) >= 8 else "…"


def redact(text: str, secret: str | None) -> str:
    """Remove a secret from any text before it is logged or returned."""
    if not text:
        return text
    if secret and len(secret) >= 4:
        text = text.replace(secret, "[ключ скрыт]")
    import re

    return re.sub(r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+[A-Za-z0-9._\-]{8,})", "[ключ скрыт]", text)
