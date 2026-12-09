"""모든 모델이 상속하는 공통 컬럼 (규약 §9)."""

from tortoise import fields


class BaseMixin:
    """id(BigInt PK), created_at, updated_at.

    모델은 `class Item(Model, BaseMixin)` 처럼 Model 과 함께 상속한다.
    시각 컬럼은 UTC 로 저장된다. KST 변환은 응답 스키마(KstDatetime)에서만 한다.
    """

    id = fields.BigIntField(primary_key=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)
