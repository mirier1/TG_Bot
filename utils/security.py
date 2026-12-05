import ipaddress
import socket
from urllib.parse import urlparse

ALLOWED_VIDEO_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "rutube.ru",
    "vk.com",
    "vkvideo.ru",
)


def is_safe_public_url(url: str, check_allowlist: bool = True) -> tuple[bool, str]:
    """Проверяет, что ссылка ведёт на безопасный публичный домен, а не во внутреннюю сеть (защита от SSRF)."""
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False, "Некорректный формат ссылки."

    if parsed.scheme != "https":
        return False, "Ссылка должна начинаться строго с https://"

    hostname = (parsed.hostname or "").lower()
    if not hostname or "." not in hostname:
        return False, "Некорректное доменное имя."

    # Проверка белого списка видеохостингов
    if check_allowlist:
        if not any(hostname == dom or hostname.endswith("." + dom) for dom in ALLOWED_VIDEO_DOMAINS):
            return False, f"Разрешены только видеохостинги: {', '.join(ALLOWED_VIDEO_DOMAINS)}"

    # Резолвим домен в IP и блокируем локальные/серые подсети
    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False, "Домен не существует или не резолвится."

    for info in addr_infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
            ):
                return False, "Доступ к локальным и внутренним IP-адресам запрещён."
        except ValueError:
            return False, "Некорректный IP-адрес хоста."

    return True, ""


def parse_sdg_id(raw_value: str) -> int | None:
    """Безопасно извлекает и проверяет номер ЦУР (строго от 1 до 17)."""
    try:
        sdg_id = int(raw_value)
        return sdg_id if 1 <= sdg_id <= 17 else None
    except (ValueError, TypeError):
        return None
