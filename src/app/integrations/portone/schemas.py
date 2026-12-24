"""포트원 V1 API 응답. 쓰는 칸만 적는다."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class PortoneToken(BaseModel):
    access_token: str = Field(min_length=1, repr=False, description="요청에 싣는 토큰")


class PortoneTokenResponse(BaseModel):
    code: Literal[0] = Field(description="0 이면 성공. 실패하면 0 이 아니다")
    response: PortoneToken


class Certification(BaseModel):
    """휴대폰 본인인증을 마친 사람. 개인정보라 repr 에 싣지 않는다."""

    # 인증하지 않고 창만 연 번호를 걸러 낸다
    certified: Literal[True] = Field(description="인증에 성공했는지")
    name: str = Field(min_length=1, repr=False, description="실명")
    birthday: date = Field(repr=False, description="생년월일")
    gender: Literal["male", "female"] = Field(repr=False, description="성별")
    phone: str = Field(
        min_length=1,
        repr=False,
        description="인증에 쓴 휴대폰 번호 (숫자만). 통신사 승인을 받은 가맹점에만 온다",
    )


class CertificationResponse(BaseModel):
    code: Literal[0] = Field(description="0 이면 성공. 실패하면 0 이 아니다")
    response: Certification
