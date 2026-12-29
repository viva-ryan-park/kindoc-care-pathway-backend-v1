# 추적관찰 보고서 알림톡 발송

넣는 때와 두 번 보내지 않는 방법은 유소견 알림톡과 같다 ([ADR 0023](../decisions/0023-알림톡-발송은-API-서버-안의-작업.md)).
코드는 `FollowUpSendService` 이고 `app/worker.py` 가 부른다.

## 유소견과 다른 점

- 검진 결과 한 건에 예약이 하나다. 예약 줄(`follow_up_report_send_schedules`)이 바뀌면 진행 상태의 `send_state` 도 같은 트랜잭션에서 바꾼다.
- 발송 상태가 바뀔 때마다 상태 이력에 `SEND` 줄을 남긴다. 발송 작업이 바꾼 줄은 변경자가 비어 있다.
- 메시지허브에 넣지 못하면 발송실패(재시도)로 두고 발송일을 포함해 3일 동안 다시 넣는다. 유소견은 다시 시도하지 않는다.
- 템플릿은 `notifications` 에서 `msg_type` 이 `RESULT_DISPATCH` 인 마지막 줄을 쓴다.

## 배포 전에 확인할 것

- 템플릿 버튼이 Pathway 의 수검자 보고서를 여는지 확인한다. 치환 값은 `center`, `done_date`, `name`, `key`(결과 키)다.
- 발송일을 포함해 3일이 지난 발송예약은 작업이 처음 돌 때 발송실패가 된다.
- 웹이 발송실패(재시도) 상태와 409 `FOLLOW_UP_SEND_ALREADY_PROCESSING` 을 아는 버전이어야 한다.
