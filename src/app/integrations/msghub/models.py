"""메시지허브(LG U+) 발송 대기 테이블 UMS_MSG. Tortoise 앱 이름은 msghub 다.

우리 테이블이 아니라 마이그레이션을 만들지 않는다 (db/config.py 가 migrations 를 주지 않는다).
칸은 기존 adoc-backend ums_msg/db/rdb/schema.py 와 같다. 에이전트가 ready 줄을 가져가 보낸다.
"""

from tortoise import fields
from tortoise.models import Model


class UmsMsg(Model):
    client_key = fields.CharField(max_length=40, primary_key=True, source_field="CLIENT_KEY")
    traffic_type = fields.CharField(max_length=10, source_field="TRAFFIC_TYPE")
    # UTC 로 넣는다 (기존과 같음: "UMS_MSG.req_date 는 UTC 기준")
    req_date = fields.DatetimeField(source_field="REQ_DATE")
    msg_status = fields.CharField(max_length=10, source_field="MSG_STATUS")
    msg_biz_key = fields.CharField(max_length=20, null=True, source_field="MSG_BIZ_KEY")
    template_code = fields.CharField(max_length=20, source_field="TEMPLATE_CODE")
    callback_number = fields.CharField(max_length=15, null=True, source_field="CALLBACK_NUMBER")
    campaign_id = fields.CharField(max_length=100, null=True, source_field="CAMPAIGN_ID")
    dept_code = fields.CharField(max_length=20, null=True, source_field="DEPT_CODE")
    phone = fields.CharField(max_length=20, null=True, source_field="PHONE")
    kv_json = fields.CharField(max_length=4000, null=True, source_field="KV_JSON")
    kv_json2 = fields.CharField(max_length=4000, null=True, source_field="KV_JSON2")
    push_user_id = fields.CharField(max_length=20, null=True, source_field="PUSH_USER_ID")
    file_list = fields.CharField(max_length=1000, null=True, source_field="FILE_LIST")
    route_info = fields.CharField(max_length=20, null=True, source_field="ROUTE_INFO")
    sent_date = fields.DatetimeField(null=True, source_field="SENT_DATE")
    done_product = fields.CharField(max_length=20, null=True, source_field="DONE_PRODUCT")
    done_date = fields.DatetimeField(null=True, source_field="DONE_DATE")
    done_code = fields.CharField(max_length=10, null=True, source_field="DONE_CODE")
    done_code_desc = fields.CharField(max_length=200, null=True, source_field="DONE_CODE_DESC")
    done_fb_detail = fields.CharField(max_length=1000, null=True, source_field="DONE_FB_DETAIL")
    done_telco = fields.CharField(max_length=10, null=True, source_field="DONE_TELCO")

    class Meta:
        table = "UMS_MSG"
        app = "msghub"
