"""resolve_client_ip — X-Forwarded-For 에서 위조할 수 없는 IP 고르기."""

import pytest

from app.lib.client_ip import resolve_client_ip

_PEER_IP = "10.0.0.5"


@pytest.mark.parametrize(
    ("forwarded_for", "expected"),
    [
        ("203.0.113.7", "203.0.113.7"),
        # 왼쪽 값은 요청자가 넣을 수 있어 쓰지 않는다.
        ("1.2.3.4, 203.0.113.7", "203.0.113.7"),
        ("1.2.3.4,203.0.113.7 ", "203.0.113.7"),
        ("2001:db8::1", "2001:db8::1"),
    ],
)
def test_resolve_client_ip_forwarded_for_returns_rightmost_entry(
    forwarded_for: str, expected: str
) -> None:
    assert resolve_client_ip(forwarded_for, _PEER_IP) == expected


@pytest.mark.parametrize("forwarded_for", [None, "", " , ", "203.0.113.7, not-an-ip"])
def test_resolve_client_ip_missing_or_invalid_header_returns_peer_ip(
    forwarded_for: str | None,
) -> None:
    assert resolve_client_ip(forwarded_for, _PEER_IP) == _PEER_IP


def test_resolve_client_ip_no_header_and_no_peer_returns_none() -> None:
    assert resolve_client_ip(None, None) is None
