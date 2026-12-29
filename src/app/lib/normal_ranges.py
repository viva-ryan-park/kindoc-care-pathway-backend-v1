"""수검자 성별에 맞는 정상 범위를 고른다."""

_MALE = 1


def get_normal_range(
    gender: int | None,
    male: tuple[float | None, float | None],
    female: tuple[float | None, float | None],
) -> tuple[float | None, float | None]:
    """(하한, 상한). 남성이 아니면 여성 기준을 쓰고, 0 은 기준 없음이다.

    결과를 등록할 때 주의를 계산하는 규칙과 같다.
    """
    lower, upper = male if gender == _MALE else female
    return lower or None, upper or None
