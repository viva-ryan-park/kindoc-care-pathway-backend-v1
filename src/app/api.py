"""/api/v1 아래의 도메인 라우터를 모은다. 새 도메인은 여기에 include_router 한다."""

from fastapi import APIRouter

from app.access_logs.router import router as access_reason_router
from app.accounts.router import router as accounts_router
from app.ai_summaries.router import evaluation_callback_router as ai_evaluation_callback_router
from app.ai_summaries.router import regeneration_router as ai_summary_regeneration_router
from app.ai_summaries.router import router as ai_summaries_router
from app.audit_log_lists.router import access_log_router
from app.audit_log_lists.router import router as audit_log_lists_router
from app.auth.router import router as auth_router
from app.checkup_centers.router import accessible_center_router, center_group_router
from app.checkup_centers.router import router as checkup_centers_router
from app.checkup_items.router import large_checkup_router, middle_checkup_router
from app.checkup_result_details.router import router as checkup_result_details_router
from app.checkup_result_inputs.router import router as checkup_result_inputs_router
from app.checkup_result_lists.router import router as checkup_result_lists_router
from app.checkup_result_memos.router import router as checkup_result_memos_router
from app.checkup_result_summaries.router import router as checkup_result_summaries_router
from app.checkup_result_uploads.router import router as checkup_result_uploads_router
from app.checkup_results.router import router as checkup_results_router
from app.evaluations.router import checkup_result_router as evaluation_checkup_result_router
from app.evaluations.router import router as evaluations_router
from app.follow_up_reports.router import clinical_evidence_router
from app.follow_up_reports.router import preview_token_router as follow_up_preview_token_router
from app.follow_up_reports.router import router as follow_up_reports_router
from app.small_checkups.router import small_checkup_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(accounts_router)
api_router.include_router(audit_log_lists_router)
api_router.include_router(access_log_router)
# 고정 경로 /checkup-centers/accessible 이 /{centerId} 보다 먼저 맞아야 한다.
api_router.include_router(accessible_center_router)
api_router.include_router(checkup_centers_router)
api_router.include_router(center_group_router)
api_router.include_router(large_checkup_router)
api_router.include_router(middle_checkup_router)
# 고정 경로 /small-checkups/result-input 이 /{smallCheckupId} 보다 먼저 맞아야 한다.
api_router.include_router(checkup_result_inputs_router)
api_router.include_router(small_checkup_router)
api_router.include_router(checkup_result_lists_router)
# 고정 경로(/checkup-results/bulk-template)가 나중에 생길
# /checkup-results/{id} 보다 먼저 맞도록 앞에 둔다.
api_router.include_router(checkup_result_uploads_router)
api_router.include_router(checkup_results_router)
# /checkup-results/{id} 는 고정 경로(bulk-template 등) 뒤에 둔다.
api_router.include_router(checkup_result_details_router)
api_router.include_router(access_reason_router)
api_router.include_router(checkup_result_summaries_router)
api_router.include_router(follow_up_reports_router)
api_router.include_router(evaluations_router)
api_router.include_router(evaluation_checkup_result_router)
api_router.include_router(checkup_result_memos_router)
api_router.include_router(follow_up_preview_token_router)
api_router.include_router(clinical_evidence_router)
api_router.include_router(ai_summary_regeneration_router)
api_router.include_router(ai_summaries_router)
api_router.include_router(ai_evaluation_callback_router)
