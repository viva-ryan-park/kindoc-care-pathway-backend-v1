"""시간 기반 일회용 번호(TOTP, RFC 6238) — 2차 인증 (보안 준수 기준 LG-03).

30초마다 바뀌는 6자리 번호. 휴대폰 앱, 브라우저 확장, 비밀번호 관리자 어디에 등록해도 된다.
"""

from datetime import datetime

import pyotp
from pyotp.utils import strings_equal

__all__ = ["build_totp_uri", "generate_totp_secret", "verify_totp_code"]

# 앞뒤 1구간(30초)까지 받는다. 휴대폰과 서버의 시계 차이를 견딘다 (보안 준수 기준 §3).
_VALID_WINDOW = 1
_CODE_LENGTH = 6


def generate_totp_secret() -> str:
    """새 비밀값 (base32, 160비트)."""
    return pyotp.random_base32(length=32)


def build_totp_uri(secret: str, account_name: str, issuer: str) -> str:
    """OTP 앱에 등록할 otpauth:// 주소. 화면은 이 주소로 QR 코드를 그린다."""
    return pyotp.TOTP(secret).provisioning_uri(name=account_name, issuer_name=issuer)


def verify_totp_code(
    secret: str, code: str, now: datetime, last_used_step: int | None
) -> int | None:
    """번호가 맞으면 그 번호의 시간 구간(step)을, 틀리면 None 을 돌려준다.

    이미 쓴 구간과 같거나 이전 구간의 번호는 틀린 것으로 본다. 엿본 번호를 다시 쓰지 못하게 한다.
    호출한 쪽은 돌려받은 구간을 저장해 다음 확인에 넘긴다.
    """
    if len(code) != _CODE_LENGTH or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret)
    current_step = totp.timecode(now)
    for offset in range(-_VALID_WINDOW, _VALID_WINDOW + 1):
        step = current_step + offset
        if last_used_step is not None and step <= last_used_step:
            continue
        if strings_equal(code, totp.generate_otp(step)):
            return step
    return None
