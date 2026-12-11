from app.core.exceptions import ConflictError


class DuplicateSessionError(ConflictError):
    """이미 로그인된 곳이 있다. 사용자가 확인하면 화면이 is_force=true 로 다시 로그인한다."""

    code = "DUPLICATE_SESSION"
    message = "이미 로그인된 세션이 존재합니다."
