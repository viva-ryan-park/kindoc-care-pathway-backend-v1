"""글을 저장하고 비교하는 형식."""


def normalize_text(text: str) -> str:
    """줄바꿈은 LF 로 맞추고 앞뒤 공백을 지운다."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()
