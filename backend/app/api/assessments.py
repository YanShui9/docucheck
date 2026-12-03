"""Human procurement handling and its explicit export."""

from io import BytesIO
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Request, Response
from openpyxl import Workbook
from pydantic import Field, model_validator

from ..criteria.models import Contract
from ..db.case_assessment import CaseAssessment
from .route_auth import AuthorizedRoute


class AssessmentIn(Contract):
    expected_revision: int = Field(ge=0)
    expected_checklist_version_id: str | None = Field(default=None, max_length=32)
    expected_item_binding_version_id: str | None = Field(default=None, max_length=32)
    kind: Literal["criterion", "supplier"]
    supplier: str = Field(min_length=1, max_length=64)
    criterion_id: str | None = Field(default=None, max_length=64)
    outcome: Literal["satisfied", "not_satisfied", "needs_information", "continue", "pending", "rejected"]
    reason: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    evidence_refs: list[str] = Field(default_factory=list, max_length=4)
    fact_value: str | None = Field(default=None, min_length=1, max_length=500)
    fact_unit: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def subject(self):
        if (self.kind == "criterion" and (not self.criterion_id or self.outcome not in {
                "satisfied", "not_satisfied", "needs_information"}) or
                self.kind == "supplier" and (self.criterion_id or self.fact_value is not None
                                            or self.outcome not in {"continue", "pending", "rejected"})):
            raise ValueError("assessment_subject")
        if len(set(self.evidence_refs)) != len(self.evidence_refs):
            raise ValueError("duplicate_evidence")
        return self


class ArchiveIn(Contract):
    expected_revision: int = Field(ge=0)
    archived: bool
    reason: str = Field(min_length=1, max_length=2000, pattern=r"\S")


def assessment_router(engine):
    router = APIRouter(route_class=AuthorizedRoute)
    service = CaseAssessment(engine)

    @router.get("/cases/{case_id}/assessment")
    def get(case_id: str):
        return service.get(case_id)

    @router.post("/cases/{case_id}/assessment", status_code=201)
    def save(case_id: str, body: AssessmentIn, request: Request,
             key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=255)]):
        actor = request.state.principal.key if hasattr(request.state, "principal") else "local-developer"
        return service.save(case_id, body, actor, key)

    @router.put("/cases/{case_id}/archive")
    def archive(case_id: str, body: ArchiveIn, request: Request):
        actor = request.state.principal.key if hasattr(request.state, "principal") else "local-developer"
        return service.archive(case_id, body, actor)

    @router.get("/cases/{case_id}/assessment/export")
    def export(case_id: str, format: Literal["json", "xlsx"] = "json"):
        view = service.get(case_id)
        if format == "json":
            return view
        book = Workbook()
        sheet = book.active
        sheet.title = "人工处理记录"
        sheet.append(["类型", "供应商", "指标", "处理意见", "理由", "原文依据", "规则计算", "版本", "当前", "处理人", "时间"])
        for row in view["records"]:
            kinds = {"criterion": "逐项人工复核", "supplier": "供应商处理", "task": "任务状态"}
            outcomes = {"satisfied": "人工认为符合", "not_satisfied": "人工认为不符", "needs_information": "待补充",
                        "continue": "继续评审", "pending": "待澄清或补充", "rejected": "本次不采用",
                        "archived": "完成并归档", "reopened": "重新开启"}
            values = [kinds[row["kind"]], row["supplier"], row["criterion_name"], outcomes[row["outcome"]], row["reason"],
                      "\n".join(f"{s['original_name']} {s['sheet'] or ''} {s['cell'] or ''}: {s['quote']}" for s in row["evidence"]),
                      row["calculated_status"], row["snapshot_id"], "是" if row["is_current"] else "历史",
                      row["actor"], row["created_at"]]
            sheet.append(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v for v in values])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        output = BytesIO()
        book.save(output)
        return Response(output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="procurement-assessment.xlsx"'})

    return router
