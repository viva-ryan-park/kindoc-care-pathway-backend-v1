"""X-Forwarded-For 에서 요청자가 위조할 수 없는 클라이언트 IP 를 고른다."""

from ipaddress import ip_address


def resolve_client_ip(forwarded_for: str | None, peer_ip: str | None) -> str | None:
    """X-Forwarded-For 의 맨 오른쪽 값을 쓴다.

    맨 오른쪽 값은 서버 바로 앞의 로드밸런서가 붙여 요청자가 바꿀 수 없다.
    왼쪽 값은 요청자가 헤더에 마음대로 넣을 수 있어 쓰지 않는다.
    헤더가 없거나 비었거나 맨 오른쪽 값이 IP 모양이 아니면 직접 연결한 IP(peer_ip)를 쓴다.

    로드밸런서 앞에 CloudFront 가 더 있으면 맨 오른쪽 값은 CloudFront 의 IP 가 된다.
    서버 앞 구성은 인프라 확인 필요.
    """
    entries = [entry.strip() for entry in (forwarded_for or "").split(",")]
    entries = [entry for entry in entries if entry]
    if not entries:
        return peer_ip
    chosen = entries[-1]
    return chosen if _is_ip(chosen) else peer_ip


def _is_ip(value: str) -> bool:
    try:
        ip_address(value)
    except ValueError:
        return False
    return True
