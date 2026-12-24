from dataclasses import dataclass

from app.enums.health_ages import HealthAgeOrgan


@dataclass(frozen=True)
class HealthAgeCreateData:
    """service → repository 전달용. 부위 하나의 건강나이."""

    organ: HealthAgeOrgan
    health_age: float
    peer_rank: int | None
    best_age_difference: int | None
