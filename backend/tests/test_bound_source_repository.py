"""Derived table labels survive the existing SQL, worker and download paths."""

from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from backend.app.api.auth import Principal
from backend.app.db.agent_snapshot import load_agent_snapshot
from backend.app.db.dynamic_repository import DynamicRepository
from backend.app.db.ingestion import DocumentIngestion
from backend.app.db.item_binding_repository import ItemBindingRepository
from backend.app.db.run_executor import execute_run
from backend.tests import test_document_ingestion
from backend.tests.test_material_agent import MaterialProvider

ingestion_case = test_document_ingestion.ingestion_case


def test_confirmed_source_name_survives_http_sql_review_and_historical_exports(ingestion_case):
    client, engine, storage, case_id = ingestion_case
    book = Workbook()
    book.active.title = "报价"
    book.active.append(("品目：脐橙礼箱 型号：CARE-OR", "橙子 30 箱，每箱 6 千克。"))
    stream = BytesIO()
    book.save(stream)
    uploaded = client.post(f"/api/v1/cases/{case_id}/documents", headers={"Idempotency-Key": "name-upload"},
        data={"role": "quote", "supplier_handle": "vendor-a", "supplier_name": "供应商甲", "expected_revision": "0"},
        files={"file": ("报价.xlsx", stream.getvalue(), "application/octet-stream")})
    assert uploaded.status_code == 201, uploaded.text
    snapshot, document = uploaded.json()["snapshot_id"], uploaded.json()["document_id"]
    assert DocumentIngestion(engine, storage).process_document(case_id, snapshot, document)["parse_status"] == "complete"
    prefix = f"/api/v1/cases/{case_id}/snapshots/{snapshot}"
    assert client.put(prefix + "/checklist", headers={"Idempotency-Key": "name-draft"}, json={
        "items": [{"item_id": "orange", "name": "脐橙礼箱", "specification": "CARE-OR"}],
        "criteria": [{"criterion_id": "quantity", "item_id": "orange", "name": "箱数",
            "rule": {"type": "numeric", "operator": "eq", "value": "30", "unit": "箱"},
            "source": {"kind": "user_defined", "reason": "买方确认"}}],
        "expected_revision": 1, "expected_checklist_revision": 0, "reason": "明确要求"}).status_code == 200
    confirmed = client.post(prefix + "/checklist/confirm", headers={"Idempotency-Key": "name-check-confirm"}, json={
        "criterion_ids": ["quantity"], "expected_revision": 1, "expected_checklist_revision": 1,
        "confirmed": True, "reason": "买方确认"})
    assert confirmed.status_code == 200, confirmed.text
    repo = load_agent_snapshot(engine, case_id, snapshot)
    cells = {b.cell: b for b in repo.blocks}
    anchor = {"evidence_refs": [cells["A1"].evidence_id], "quote": cells["A1"].text}
    body = {"entries": [{"document_id": document, "source_sha256": repo.documents[0].source_hash,
        "parser_version": repo.documents[0].parsed.parser_version, "item_id": "orange",
        "selector": {"kind": "whole"}, "single_item_confirmed": True, "anchor": anchor,
        "identifier_class": "sku", "supplier_sku": "CARE-OR", "sku_anchor": anchor, "source_name": "橙子"}],
        "checklist_version_id": confirmed.json()["confirmed_version"]["id"], "expected_revision": 1,
        "expected_checklist_revision": 2, "expected_binding_revision": 0, "confirmed": True, "reason": "操作者核对原文称呼"}
    binding = client.put(prefix + "/item-bindings", headers={"Idempotency-Key": "name-binding"}, json=body)
    assert binding.status_code == 200, binding.text
    version = binding.json()["current_version"]
    assert version["payload"]["entries"][0]["source_name"] == "橙子"
    assert client.get(prefix + "/item-bindings").json()["current_version"] == version
    conversation = client.post(f"/api/v1/cases/{case_id}/conversations").json()["id"]
    receipt = client.post(f"/api/v1/conversations/{conversation}/messages", headers={"Idempotency-Key": "name-review"},
        json={"content": "正式审查", "expected_revision": 1, "mode": "standard", "operation": "review"})
    assert receipt.status_code == 202, receipt.text
    run_id = receipt.json()["run_id"]
    attempt = client.get(f"/api/v1/agent-runs/{run_id}").json()["active_attempt_id"]
    candidate = {"criterion_id": "quantity", "item_id": "orange", "supplier": "vendor-a", "value": "30", "unit": "箱",
        "evidence_refs": [cells["B1"].evidence_id], "quote": cells["B1"].text}
    assert execute_run(engine, run_id, attempt, MaterialProvider([candidate]), heartbeat_interval_seconds=60).status == "completed"
    checks = client.get(f"/api/v1/agent-runs/{run_id}/checks").json()["checks"]
    assert checks[0]["business_status"] == "满足" and checks[0]["is_formal"]
    export = client.get(f"/api/v1/agent-runs/{run_id}/export").json()
    assert export["item_attribution"]["version"] == version
    xlsx = client.get(f"/api/v1/agent-runs/{run_id}/export?format=xlsx")
    assert xlsx.status_code == 200, xlsx.text
    rows = list(load_workbook(BytesIO(xlsx.content))["品目对应依据"].values)
    assert rows[6][-1] == "原文品目称呼" and rows[7][-1] == "橙子"
    del body["entries"][0]["source_name"]
    changed = client.put(prefix + "/item-bindings", headers={"Idempotency-Key": "remove-name"}, json={
        **body, "expected_binding_revision": 1, "reason": "撤回称呼确认"})
    assert changed.status_code == 200, changed.text
    assert "source_name" not in changed.json()["current_version"]["payload"]["entries"][0]
    assert client.get(f"/api/v1/agent-runs/{run_id}/export").json()["item_attribution"]["version"] == version


@pytest.mark.parametrize("metric", ["quantity", "price"])
def test_confirmed_data_row_keeps_derived_header_sources_in_sql_json_and_xlsx(ingestion_case, metric):
    client, engine, storage, case_id = ingestion_case
    book = Workbook()
    book.active.title = "报价"
    book.active.append(("品目名称", "数量", "单位") if metric == "quantity" else ("品目名称", "单价", "备注"))
    book.active.append(("苹果", 30, "箱") if metric == "quantity" else ("苹果", 48, "税费另议"))
    stream = BytesIO()
    book.save(stream)
    uploaded = client.post(f"/api/v1/cases/{case_id}/documents", headers={"Idempotency-Key": "context-upload"},
        data={"role": "quote", "supplier_handle": "vendor-a", "supplier_name": "供应商甲", "expected_revision": "0"},
        files={"file": ("报价.xlsx", stream.getvalue(), "application/octet-stream")})
    assert uploaded.status_code == 201, uploaded.text
    snapshot, document = uploaded.json()["snapshot_id"], uploaded.json()["document_id"]
    assert DocumentIngestion(engine, storage).process_document(case_id, snapshot, document)["parse_status"] == "complete"
    definition = {"items": [{"item_id": "apple", "name": "苹果"}], "criteria": [
        {"criterion_id": metric, "item_id": "apple", "name": "箱数" if metric == "quantity" else "不含税单价",
         "rule": {"type": "numeric", "operator": "eq", "value": "30", "unit": "箱"} if metric == "quantity" else
                 {"type": "money", "operator": "lte", "value": "50", "currency": "CNY", "per_unit": "箱", "tax_basis": "excluded"},
         "source": {"kind": "user_defined", "reason": "买方明确确认"}}]}
    prefix = f"/api/v1/cases/{case_id}/snapshots/{snapshot}"
    assert client.put(prefix + "/checklist", headers={"Idempotency-Key": "context-draft"}, json={
        **definition, "expected_revision": 1, "expected_checklist_revision": 0, "reason": "采购要求"}).status_code == 200
    confirmed = client.post(prefix + "/checklist/confirm", headers={"Idempotency-Key": "context-confirm"}, json={
        "criterion_ids": [metric], "expected_revision": 1, "expected_checklist_revision": 1,
        "confirmed": True, "reason": "确认"})
    assert confirmed.status_code == 200, confirmed.text
    repo = load_agent_snapshot(engine, case_id, snapshot)
    cells = {b.cell: b for b in repo.blocks}
    ItemBindingRepository(engine).put(case_id, snapshot, [{"document_id": document,
        "source_sha256": repo.documents[0].source_hash, "parser_version": repo.documents[0].parsed.parser_version,
        "item_id": "apple", "selector": {"kind": "xlsx", "sheet": "报价", "start_row": 2, "end_row": 2,
            "start_column": 1, "end_column": 3},
        "anchor": {"evidence_refs": [cells["A2"].evidence_id], "quote": cells["A2"].text},
        "identifier_class": "category"}], actor=Principal("local", "local").key,
        checklist_version_id=confirmed.json()["confirmed_version"]["id"], expected_revision=1,
        expected_checklist_revision=2, expected_binding_revision=0, confirmed=True,
        idempotency_key="context-binding", reason="操作者确认实际数据行，不把表头列入数据范围")
    conversation = client.post(f"/api/v1/cases/{case_id}/conversations").json()["id"]
    receipt = client.post(f"/api/v1/conversations/{conversation}/messages", headers={"Idempotency-Key": "context-review"},
        json={"content": "正式审查", "expected_revision": 1, "mode": "standard", "operation": "review"})
    assert receipt.status_code == 202, receipt.text
    run_id = receipt.json()["run_id"]
    attempt = client.get(f"/api/v1/agent-runs/{run_id}").json()["active_attempt_id"]
    candidate = {"criterion_id": metric, "item_id": "apple", "supplier": "vendor-a",
        "value": "30" if metric == "quantity" else "48", "unit": "箱" if metric == "quantity" else "",
        "evidence_refs": [cells[c].evidence_id for c in ("B2", "C2")], "quote": "30 箱" if metric == "quantity" else "48 税费另议"}
    if metric == "price":
        candidate.update(unit="元/箱", currency="CNY", per_unit="箱")
    assert execute_run(engine, run_id, attempt, MaterialProvider([candidate]), heartbeat_interval_seconds=60).status == "completed"
    payload = DynamicRepository(engine).verified(run_id)[1]
    if metric == "price":
        assert payload["batch_coverage"][0]["source_repaired_count"] == 1
    expected_refs = {cells[c].evidence_id for c in ("A2", "B1", "C1", "B2", "C2")}
    if metric == "price":
        expected_refs.add(cells["A1"].evidence_id)
    assert set(payload["checks"][0]["evidence_refs"]) == expected_refs
    checks = client.get(f"/api/v1/agent-runs/{run_id}/checks")
    assert checks.status_code == 200 and checks.json()["checks"][0]["is_formal"]
    assert checks.json()["checks"][0]["business_status"] == ("满足" if metric == "quantity" else "待人工确认")
    facts = client.get(f"/api/v1/agent-runs/{run_id}/facts")
    assert facts.status_code == 200
    assert facts.json()["fact_sets"][0]["facts"][0]["unit"] == ("箱" if metric == "quantity" else "")
    if metric == "price":
        events = client.get(f"/api/v1/agent-runs/{run_id}/events").json()["events"]
        assert any(e["summary"].get("source_repaired_count") == 1 for e in events if e["kind"] == "agent_tool")
    exported = client.get(f"/api/v1/agent-runs/{run_id}/export")
    assert exported.status_code == 200, exported.text
    assert {s["evidence_id"] for s in exported.json()["sources"]} == expected_refs
    xlsx = client.get(f"/api/v1/agent-runs/{run_id}/export?format=xlsx")
    assert xlsx.status_code == 200, xlsx.text
    texts = {r[6] for r in load_workbook(BytesIO(xlsx.content))["原文来源"].iter_rows(min_row=2, values_only=True)}
    assert texts == ({"苹果", "数量", "单位", "30", "箱"} if metric == "quantity" else
                     {"品目名称", "苹果", "单价", "备注", "48", "税费另议"})
    assert client.get(f"/api/v1/agent-runs/{run_id}/checks").json() == checks.json()
