"""Append human opinions without rewriting automatic review results."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Engine, insert, select, update

from ..evidence.repository import digest
from .checklist_repository import _view
from .models import (
    agent_runs,
    cases,
    document_versions,
    evidence_blocks,
    idempotency_records,
    input_snapshots,
    item_binding_heads,
    procurement_assessments,
    suppliers,
)


class AssessmentError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _iso(value):
    return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z") if value else None


class CaseAssessment:
    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _binding_id(connection, case_id):
        return connection.scalar(select(item_binding_heads.c.version_id).where(item_binding_heads.c.case_id == case_id))

    @staticmethod
    def _context(connection, case_id, *, lock=False):
        query = select(cases).where(cases.c.id == case_id)
        case = connection.execute(query.with_for_update() if lock else query).mappings().first()
        if case is None:
            raise AssessmentError("not_found")
        if case["deletion_requested_at"] is not None:
            raise AssessmentError("case_deleting")
        snapshot = connection.scalar(select(input_snapshots.c.id).where(
            input_snapshots.c.case_id == case_id, input_snapshots.c.revision == case["revision"]))
        version = _view(connection, case_id, snapshot, case["revision"])["confirmed_version"] if snapshot else None
        return case, snapshot, version

    def get(self, case_id):
        with self.engine.connect() as conn:
            case, snapshot, version = self._context(conn, case_id)
            binding_id = self._binding_id(conn, case_id)
            vendors = conn.execute(select(suppliers.c.handle, suppliers.c.name).where(
                suppliers.c.case_id == case_id).order_by(suppliers.c.handle)).mappings().all()
            rows = conn.execute(select(procurement_assessments).where(
                procurement_assessments.c.case_id == case_id).order_by(
                procurement_assessments.c.created_at.desc(), procurement_assessments.c.id.desc())).mappings().all()
        version_id = version["id"] if version else None
        records = [{**dict(row), "evidence": row["evidence_json"], "fact": row["fact_json"],
                    "created_at": _iso(row["created_at"]),
                    "is_current": row["snapshot_id"] == snapshot and row["checklist_version_id"] == version_id
                    and row["item_binding_version_id"] == binding_id}
                   for row in rows]
        seen = set()
        for record in records:
            record.pop("evidence_json"); record.pop("fact_json")
            subject = (record["kind"], record["supplier"], record["criterion_id"])
            record["is_latest"] = subject not in seen
            record["is_current"] = record["is_current"] and record["is_latest"]
            seen.add(subject)
        return {"case_id": case_id, "revision": case["revision"], "snapshot_id": snapshot,
                "checklist_version_id": version_id, "archived_at": _iso(case["archived_at"]),
                "item_binding_version_id": binding_id,
                "archive_reason": case["archive_reason"], "archived_by": case["archived_by"],
                "suppliers": [dict(v) for v in vendors],
                "criteria": version["definition"]["criteria"] if version else [], "records": records}

    def save(self, case_id, request, actor, key):
        data = request.model_dump(mode="json")
        fingerprint = digest([actor, data])
        scope = f"case:{case_id}:assessment"
        with self.engine.begin() as conn:
            case, snapshot, version = self._context(conn, case_id, lock=True)
            replay = conn.execute(select(idempotency_records).where(
                idempotency_records.c.operation_scope == scope, idempotency_records.c.key == key)).mappings().first()
            if replay:
                if replay["request_hash"] != fingerprint:
                    raise AssessmentError("idempotency_conflict")
                return {"id": replay["resource_id"], "replayed": True}
            if case["archived_at"] is not None:
                raise AssessmentError("case_archived")
            if case["revision"] != request.expected_revision:
                raise AssessmentError("revision_conflict")
            if request.expected_checklist_version_id != (version["id"] if version else None):
                raise AssessmentError("assessment_version_changed")
            binding_id = self._binding_id(conn, case_id)
            if request.expected_item_binding_version_id != binding_id:
                raise AssessmentError("assessment_version_changed")
            supplier_id = conn.scalar(select(suppliers.c.id).where(
                suppliers.c.case_id == case_id, suppliers.c.handle == request.supplier))
            if not supplier_id:
                raise AssessmentError("assessment_supplier")
            criterion = None
            if request.kind == "criterion":
                if version:
                    criterion = next((c for c in version["definition"]["criteria"]
                                      if c["criterion_id"] == request.criterion_id and c["enabled"]), None)
                if criterion is None:
                    raise AssessmentError("assessment_criterion")
            refs = request.evidence_refs
            sources = conn.execute(select(evidence_blocks, document_versions.c.original_name,
                document_versions.c.source_sha256, document_versions.c.supplier_id).join(
                    document_versions, document_versions.c.id == evidence_blocks.c.document_version_id).where(
                    document_versions.c.case_id == case_id, document_versions.c.snapshot_id == snapshot,
                    document_versions.c.supplier_id == supplier_id, evidence_blocks.c.id.in_(refs))).mappings().all() if refs else []
            if {r["id"] for r in sources} != set(refs):
                raise AssessmentError("assessment_evidence")
            if request.kind == "criterion" and request.outcome != "needs_information" and not refs:
                raise AssessmentError("assessment_evidence")
            evidence = [{"id": r["id"], "document_id": r["document_version_id"], "quote": r["source_text"],
                         "original_name": r["original_name"], "source_sha256": r["source_sha256"],
                         "page_idx": r["page_idx"], "sheet": r["sheet"], "cell": r["cell"]} for r in sources]
            fact, status = None, None
            if request.fact_value is not None:
                try:
                    fact, status = self._manual_fact(conn, case_id, snapshot, version, criterion, request)
                except AssessmentError:
                    raise
                except ValueError as exc:
                    raise AssessmentError("assessment_fact") from exc
                expected = {"satisfied": "满足", "not_satisfied": "不满足"}.get(request.outcome)
                if status in {"满足", "不满足"} and expected and status != expected:
                    raise AssessmentError("assessment_fact_conflict")
            now, identity = datetime.now(UTC).replace(tzinfo=None), uuid4().hex
            conn.execute(insert(procurement_assessments).values(
                id=identity, case_id=case_id, snapshot_id=snapshot,
                checklist_version_id=version["id"] if version else None,
                item_binding_version_id=binding_id,
                kind=request.kind, supplier=request.supplier, criterion_id=request.criterion_id,
                criterion_name=criterion["name"] if criterion else None,
                outcome=request.outcome, reason=request.reason, evidence_json=evidence,
                fact_json=fact, calculated_status=status, actor=actor, created_at=now))
            conn.execute(insert(idempotency_records).values(id=uuid4().hex,
                operation_scope=scope, key=key, request_hash=fingerprint,
                resource_type="assessment", resource_id=identity, created_at=now))
        return {"id": identity, "calculated_status": status}

    def _manual_fact(self, connection, case_id, snapshot, version, criterion, request):
        from ..criteria.facts import (
            BINDING_RULE_VERSION,
            evaluate_checklist,
            validate_fact,
        )
        from .agent_snapshot import load_agent_snapshot
        from .item_binding_repository import ItemBindingRepository

        binding = ItemBindingRepository(self.engine)._view(connection, case_id, snapshot)["current_version"]
        if binding is None:
            raise AssessmentError("assessment_binding_required")
        binding = {"version_id": binding["id"], "digest": binding["digest"], "payload": binding["payload"]}
        repo = load_agent_snapshot(self.engine, case_id, snapshot)
        refs = [b.evidence_id for b in repo.blocks if b.evidence_id in request.evidence_refs]
        rule = criterion["rule"]
        value = request.fact_value
        if rule["type"] == "presence":
            if value not in {"true", "false"}:
                raise AssessmentError("assessment_fact")
            value = value == "true"
        candidate = {"criterion_id": criterion["criterion_id"], "item_id": criterion["item_id"],
                     "supplier": request.supplier, "value": value, "unit": request.fact_unit,
                     "evidence_refs": refs, "quote": " ".join(b.text for b in repo.read(refs))}
        if rule["type"] == "duration":
            candidate.update(calendar=rule["calendar"], start_event=rule["start_event"])
        try:
            fact = validate_fact(candidate, version["definition"], repo, request.supplier,
                                 rule_version=BINDING_RULE_VERSION, item_bindings=binding)
            checks = evaluate_checklist(version["definition"], [fact], {request.supplier: True},
                snapshot_id=snapshot, rule_version=BINDING_RULE_VERSION, item_bindings=binding,
                item_coverage={request.supplier: {criterion["item_id"]: True}})
        except ValueError as exc:
            raise AssessmentError("assessment_fact") from exc
        result = next(c for c in checks if c["criterion_id"] == criterion["criterion_id"]
                      and c["supplier"] == request.supplier)
        return fact, result["business_status"]

    def archive(self, case_id, request, actor):
        with self.engine.begin() as conn:
            case, snapshot, version = self._context(conn, case_id, lock=True)
            if case["revision"] != request.expected_revision:
                raise AssessmentError("revision_conflict")
            if request.archived and conn.scalar(select(agent_runs.c.id).where(
                    agent_runs.c.case_id == case_id, agent_runs.c.status.in_(("queued", "running"))).limit(1)):
                raise AssessmentError("case_busy")
            if bool(case["archived_at"]) != request.archived:
                now = datetime.now(UTC).replace(tzinfo=None)
                conn.execute(update(cases).where(cases.c.id == case_id).values(
                    archived_at=now if request.archived else None,
                    archive_reason=request.reason, archived_by=actor))
                conn.execute(insert(procurement_assessments).values(
                    id=uuid4().hex, case_id=case_id, snapshot_id=snapshot,
                    checklist_version_id=version["id"] if version else None, kind="task",
                    item_binding_version_id=self._binding_id(conn, case_id),
                    supplier="", outcome="archived" if request.archived else "reopened",
                    reason=request.reason, evidence_json=[], actor=actor, created_at=now))
        return self.get(case_id)
