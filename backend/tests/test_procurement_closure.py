"""The normal procurement lifecycle, using isolated files and controlled models."""

import pytest
from sqlalchemy import select

from backend.app.db.case_cleanup import CaseCleanup
from backend.app.db.models import document_versions
from backend.tests import test_document_upload, test_dynamic_workflow
from backend.tests.test_assistant_direct_answer import ask_price
from backend.tests.test_bound_metric_labels import named_sample

uploaded_api = test_document_upload.uploaded_api
ingestion_case = test_dynamic_workflow.ingestion_case
dynamic_case = test_dynamic_workflow.dynamic_case


def upload(client, case, revision, *, mode="append", target=None, key="quote", role="quote"):
    data = {"role": role, "expected_revision": str(revision), "upload_mode": mode}
    if role != "requirement":
        data.update(supplier_handle="a", supplier_name="A")
    if target:
        data["replace_document_id"] = target
    return client.post(f"/api/v1/cases/{case}/documents", data=data,
        headers={"Idempotency-Key": key},
        files={"file": (f"{key}.xlsx", test_dynamic_workflow.workbook(key))})


def test_append_and_target_replacement_preserve_the_quote_and_history(uploaded_api):
    client, engine, _ = uploaded_api
    case = test_document_upload._case(client)
    first = upload(client, case, 0).json()
    second = upload(client, case, 1, key="tax")
    assert second.status_code == 201, second.text
    current = client.get(f"/api/v1/cases/{case}/documents").json()
    assert {d["original_name"] for d in current["documents"]} == {"quote.xlsx", "tax.xlsx"}
    quote = next(d for d in current["documents"] if d["original_name"] == "quote.xlsx")
    replaced = upload(client, case, 2, mode="replace", target=quote["id"], key="new-quote")
    assert replaced.status_code == 201, replaced.text
    current = client.get(f"/api/v1/cases/{case}/documents").json()
    assert {d["original_name"] for d in current["documents"]} == {"new-quote.xlsx", "tax.xlsx"}
    with engine.connect() as conn:
        assert conn.scalar(select(document_versions.c.id).where(
            document_versions.c.id == first["document_id"])) == first["document_id"]
    invalid = upload(client, case, 3, mode="replace", target=first["document_id"], key="old-target")
    assert invalid.status_code == 409


def test_archive_keeps_reads_and_blocks_writes_until_reopened(uploaded_api):
    client, engine, storage = uploaded_api
    case = test_document_upload._case(client)
    path = f"/api/v1/cases/{case}"
    closed = client.put(path + "/archive", json={"expected_revision": 0,
        "archived": True, "reason": "本次评审结束，保留全部记录"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["archived_at"]
    assert client.get(path + "/documents").status_code == 200
    assert client.post(path + "/conversations").status_code == 409
    reopened = client.put(path + "/archive", json={"expected_revision": 0,
        "archived": False, "reason": "供应商提交补充说明，继续处理"})
    assert reopened.status_code == 200 and reopened.json()["archived_at"] is None
    assert client.post(path + "/conversations").status_code == 201
    assert client.delete(path + "?expected_revision=0").status_code == 202
    assert CaseCleanup(engine, storage).process_once(case_id=case)["status"] == "deleted"


def test_human_review_survives_as_history_after_source_update(dynamic_case):
    from backend.app.providers.base import ProviderError

    client, _, case_id, snapshot, _ = dynamic_case
    confirmation, definition = test_dynamic_workflow.confirm(dynamic_case)
    run_id = test_dynamic_workflow.message(dynamic_case, key="incomplete-extraction")
    provider = test_dynamic_workflow.ScriptProvider()
    provider.failure = ProviderError("unavailable")
    assert test_dynamic_workflow.run(dynamic_case, run_id, provider).status == "partial"
    criterion = definition["criteria"][0]
    documents = client.get(f"/api/v1/cases/{case_id}/documents").json()["documents"]
    quote = next(d for d in documents if d["supplier_handle"] == "vendor-a")
    evidence = client.get(f"/api/v1/cases/{case_id}/snapshots/{snapshot}/documents/"
                         f"{quote['id']}/evidence").json()["evidence"][0]
    base = f"/api/v1/cases/{case_id}/assessment"
    binding_id = client.get(base).json()["item_binding_version_id"]
    body = {"expected_revision": 3, "expected_checklist_version_id": confirmation["confirmed_version"]["id"], "kind": "criterion", "supplier": "vendor-a",
            "expected_item_binding_version_id": binding_id,
            "criterion_id": criterion["criterion_id"], "outcome": "satisfied",
            "reason": "已核对原文中的采购数量", "evidence_refs": [evidence["id"]],
            "fact_value": "12", "fact_unit": "箱"}
    headers = {"Idempotency-Key": "human-1"}
    saved = client.post(base, json=body, headers=headers)
    assert saved.status_code == 201, saved.text
    assert saved.json()["calculated_status"] == "满足"
    assert client.get(f"/api/v1/agent-runs/{run_id}").json()["status"] == "partial"
    assert client.post(base, json=body, headers=headers).json()["id"] == saved.json()["id"]
    stale_rule = client.post(base, json={**body, "expected_checklist_version_id": "0" * 32},
                             headers={"Idempotency-Key": "stale-rule"})
    assert stale_rule.status_code == 409
    bad = client.post(base, json={**body, "fact_value": "9999"},
                     headers={"Idempotency-Key": "bad-fact"})
    assert bad.status_code == 422
    decision = {"expected_revision": 3, "expected_checklist_version_id": confirmation["confirmed_version"]["id"], "kind": "supplier", "supplier": "vendor-a",
                "expected_item_binding_version_id": binding_id,
                "outcome": "pending", "reason": "等待供应商补充税费说明"}
    assert client.post(base, json=decision, headers={"Idempotency-Key": "decision"}).status_code == 201
    view = client.get(base).json()
    assert len(view["records"]) == 2 and all(r["is_current"] for r in view["records"])
    assert client.get(base + "/export?format=xlsx").status_code == 200
    changed = client.post(f"/api/v1/cases/{case_id}/documents", data={
        "role": "quote", "supplier_handle": "vendor-a", "supplier_name": "vendor-a",
        "expected_revision": "3", "upload_mode": "append"},
        headers={"Idempotency-Key": "supplement"},
        files={"file": ("tax.xlsx", test_dynamic_workflow.workbook("含税"))})
    assert changed.status_code == 201, changed.text
    history = client.get(base).json()["records"]
    assert len(history) == 2 and not any(r["is_current"] for r in history)


def test_answer_cannot_publish_a_number_absent_from_its_sources():
    repo, _, result = ask_price("供应商单价9999元/箱，不含税。")
    assert result["status"] == "completed"
    assert "9999" not in result["answer"]
    assert all(block.text in result["answer"] for block in repo.blocks)
    assert [(c["evidence_id"], c["quote"]) for c in result["payload"]["citations"]] == [
        (block.evidence_id, block.text) for block in repo.blocks]


@pytest.mark.parametrize("name,source", [("台数", None), ("采购数量", "苹果手机 数量10台")])
def test_quantity_display_name_can_use_its_real_unit(name, source):
    from backend.app.criteria.facts import BINDING_RULE_VERSION, validate_fact

    definition, repo, frozen, raw = named_sample(name, source=source)
    assert validate_fact(raw, definition, repo, "A", rule_version=BINDING_RULE_VERSION,
                         item_bindings=frozen)["value"] == "10"
