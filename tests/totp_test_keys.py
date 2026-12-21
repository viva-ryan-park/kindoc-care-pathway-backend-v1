"""시험용 2차 인증 비밀값 암호화 키. 시험을 돌릴 때마다 새로 만든다 (키를 저장소에 두지 않는다)."""

from app.lib.encryption import generate_encryption_key

TEST_TOTP_ENCRYPTION_KEY = generate_encryption_key()
