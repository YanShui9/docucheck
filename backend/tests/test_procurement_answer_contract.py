"""New publication and action contracts, with scripted known model responses."""

import pytest

from backend.app.agent.assistant import AssistantAgent
from backend.app.agent.policy import Budget
from backend.app.evidence.retrieval import Retriever
from backend.app.providers import ChatModelProvider
from backend.tests import test_dynamic_workflow
from backend.tests.test_assistant_agent import Decisions
from backend.tests.test_assistant_analysis_loop import text
from backend.tests.test_assistant_checklist_answer import price_definition
from backend.tests.test_assistant_direct_answer import ask_price, price_repository
from backend.tests.test_bound_enum_headers import source
from backend.tests.test_dynamic_agent import call
from backend.tests.test_provider_contract import RecordingChatModel

dynamic_case = test_dynamic_workflow.dynamic_case
ingestion_case = test_dynamic_workflow.ingestion_case

BAD_QUOTE = "乙供应商报价9999元/台，含税。"


@pytest.mark.parametrize("response", [text(BAD_QUOTE), call("chat", {"answer": BAD_QUOTE})])
def test_free_text_and_chat_cannot_publish_supplier_facts(response):
    result = AssistantAgent(price_repository(), ChatModelProvider(RecordingChatModel(responses=[response]))).ask("苹果单价多少？")
    assert result["status"] == "completed"
    assert BAD_QUOTE not in result["answer"]
    assert "9999" not in result["answer"] and "正式核验" in result["answer"]
    assert not result["payload"]["citations"] and result["dynamic_payload"] is None


@pytest.mark.parametrize("answer", [BAD_QUOTE, "甲供应商25元/台，不含税。", "甲供应商25元/箱，含税。", "甲供应商25元/箱，不含税。"])
def test_cited_answers_are_rendered_from_sources_instead_of_free_model_text(answer):
    _, _, result = ask_price(answer)
    assert result["status"] == "completed", result
    assert answer not in result["answer"]
    assert "甲供应商" in result["answer"] and "25" in result["answer"]
    assert "元/箱" in result["answer"] and "不含税" in result["answer"]
    assert "乙供应商" not in result["answer"] and "元/台" not in result["answer"] and "9999" not in result["answer"]
    assert result["usage"]["model_calls"] == 2


def test_confirmed_rule_text_cannot_be_used_as_a_supplier_quote():
    provider = Decisions(("read_checklist", {"query": "单价"}),
                         ("answer_checklist", {"answer": BAD_QUOTE, "criterion_ids": ["metric-1"]}))
    result = AssistantAgent(price_repository(), provider,
        confirmed_definition=price_definition(), checklist_version_id="v1").ask("买方上限？")
    assert result["status"] == "completed", result
    assert "买方要求" in result["answer"] and "25 CNY/箱" in result["answer"]
    assert "不含税" in result["answer"] and "可选" in result["answer"]
    assert "9999" not in result["answer"] and "乙供应商" not in result["answer"]


def test_read_rules_can_recover_to_evidence_search_without_authorizing_review():
    repo = price_repository()
    provider = Decisions(("read_checklist", {}), ("search_evidence", {"query": "单价"}),
                         ("answer_evidence", {"answer": BAD_QUOTE, "citations": [
                             {"evidence_id": b.evidence_id, "quote": b.text} for b in repo.blocks]}))
    calls = []
    result = AssistantAgent(repo, provider, retriever=Retriever(repo),
        confirmed_definition=price_definition(), checklist_version_id="v1", formal=lambda *args: calls.append(args)).ask("解释要求并列出报价依据，请勿正式审查")
    assert result["status"] == "completed", result
    assert len(result["payload"]["citations"]) == 3 and not calls
    assert result["payload"]["kind"] == "evidence" and "9999" not in result["answer"]


def test_model_misselection_of_review_never_calls_formal_and_may_reselect_once():
    model = RecordingChatModel(responses=[call("review_checklist", {}), call("chat", {"answer": "请使用正式核验入口"})])
    calls = []
    result = AssistantAgent(price_repository(), ChatModelProvider(model), formal=lambda *args: calls.append(args)).ask("请正式审查")
    assert not calls and result["dynamic_payload"] is None
    assert result["status"] == "completed" and "正式核验" in result["answer"]
    assert len(model.requests) == result["usage"]["model_calls"] == 2
    assert all("review_checklist" not in {s["function"]["name"] for s in r["tools"]} for r in model.requests)


@pytest.mark.parametrize("repeat", [False, True])
def test_known_unexecuted_schema_failure_gets_one_budgeted_correction(repeat):
    bad = call("search_evidence", {"query": 25})
    model = RecordingChatModel(responses=[bad, bad if repeat else call("chat", {"answer": "可以先分析资料"})])
    result = AssistantAgent(price_repository(), ChatModelProvider(model)).ask("分析报价")
    assert result["usage"]["model_calls"] == len(model.requests) == 2
    assert result["usage"]["unknown_usage_calls"] == 0
    assert result["status"] == ("partial" if repeat else "completed")
    assert "tool_schema_type" in str(result["events"])
    assert not result["payload"]["citations"]


def test_correction_does_not_gain_a_second_call_when_original_budget_is_exhausted():
    model = RecordingChatModel(responses=[call("search_evidence", {"query": 25})])
    result = AssistantAgent(price_repository(), ChatModelProvider(model), budget=Budget(max_calls=1)).ask("分析报价")
    assert result["status"] == "partial" and result["error"] == "model_budget"
    assert len(model.requests) == 1 and result["usage"]["unknown_usage_calls"] == 0


@pytest.mark.parametrize("original,simple", [
    ("含税单价25元/箱", True),
    ("不含税单价25元/箱", True),
    ("不 含税单价25元/箱", True),
    ("未 含税单价25元/箱", True),
    ("单价25元/箱", True),
    ("单价25元/箱，税费另议", False),
    ("含税单价25元/箱，仅适用于整车采购", False),
    ("含税单价25元/箱，不含税", False),
])
def test_confirmed_item_simple_quote_or_qualified_excerpt_keeps_original_basis(original, simple):
    definition, repo, frozen = source("单价", {"type": "money", "operator": "lte", "value": "30",
        "currency": "CNY", "per_unit": "箱", "tax_basis": "included"}, [("B6", original)])
    retriever = Retriever(repo)
    retriever.set_item_scope(frozen, definition)
    provider = Decisions(("search_evidence", {"query": "单价", "item_id": "sample"}),
                         ("answer_evidence", {"answer": BAD_QUOTE, "citations": [
                             {"evidence_id": repo.blocks[1].evidence_id, "quote": original}]}))
    result = AssistantAgent(repo, provider, retriever=retriever).ask("样品单价？")
    assert result["status"] == "completed", result
    assert "9999" not in result["answer"]
    assert ("原文：" not in result["answer"]) is simple
    if simple:
        assert "单价25元/箱" in result["answer"]
        if "税" not in original:
            assert "税口径未说明" in result["answer"]
        elif "不含税" in original or "未含税" in original.replace(" ", "") or "不含税" in original.replace(" ", ""):
            assert "不含税" in result["answer"]
    else:
        assert original in result["answer"]


def test_budget_cannot_skip_a_read_qualifier_at_the_end_of_the_price_row():
    definition, repo, frozen = source("单价", {"type": "money", "operator": "lte", "value": "30",
        "currency": "CNY", "per_unit": "箱", "tax_basis": "included"},
        [("A6", "含税单价"), ("B6", "25"), ("C6", "元/箱"), ("D6", "仅适用于整车采购")])
    retriever = Retriever(repo)
    retriever.set_item_scope(frozen, definition)
    args = {"answer": BAD_QUOTE, "citations": [{"evidence_id": b.evidence_id, "quote": b.text} for b in repo.blocks[1:]],
            "budget_comparison": {"quantity": "2", "budget": "100", "prices": [[b.evidence_id for b in repo.blocks[1:4]]]}}
    result = AssistantAgent(repo, Decisions(("search_evidence", {"query": "单价", "item_id": "sample"}),
        ("answer_evidence", args), ("answer_evidence", args)), retriever=retriever).ask("采购2箱，预算100元，测算金额")
    assert result["status"] == "partial" and "2×25" not in result["answer"]
    assert result["error"] == "assistant_output_invalid"


def test_registered_formal_retry_bypasses_new_routing_without_calling_the_model():
    calls = []
    def formal(operation, budget):
        calls.append(operation)
        return {"status": "completed", "answer": "旧正式任务显式重试完成", "payload": {}, "events": []}
    result = AssistantAgent(price_repository(), Decisions(), formal=formal).ask("原提交", formal_operation="review")
    assert result["status"] == "completed" and calls == ["review"]
    assert result["payload"]["kind"] == "review" and result["usage"]["model_calls"] == 0


def test_read_rules_can_finish_with_controlled_operation_help():
    result = AssistantAgent(price_repository(), Decisions(("read_checklist", {}),
        ("chat", {"answer": BAD_QUOTE})), confirmed_definition=price_definition(), checklist_version_id="v1").ask("解释要求后告诉我怎么正式审查")
    assert result["status"] == "completed", result
    assert "正式核验" in result["answer"] and "9999" not in result["answer"]
    assert result["usage"]["model_calls"] == 2 and result["dynamic_payload"] is None


def test_known_balance_rejection_is_readable_and_never_automatically_retried():
    from backend.app.providers import ProviderError

    class Rejected:
        calls = 0
        def decide(self, *args, **kwargs):
            self.calls += 1
            raise ProviderError("insufficient_balance")
    provider = Rejected()
    result = AssistantAgent(price_repository(), provider).ask("核对报价")
    assert result["status"] == "partial" and result["error"] == "insufficient_balance"
    assert "余额不足" in result["answer"] and "未自动重试" in result["answer"]
    assert "结果未知" not in result["answer"] and provider.calls == 1
    assert not any(e.get("outcome_unknown") for e in result["events"])


@pytest.mark.parametrize("first", [None, ("read_checklist", {}), ("search_evidence", {"query": "单价"})])
def test_dedicated_review_entry_help_can_end_routing_without_reading_more(first):
    provider = Decisions(*([first] if first else []), ("show_review_entry", {}))
    calls = []
    repo = price_repository()
    result = AssistantAgent(repo, provider, retriever=Retriever(repo), formal=lambda *args: calls.append(args),
        confirmed_definition=price_definition(), checklist_version_id="v1").ask("请按当前要求执行完整正式审查。")
    assert result["status"] == "completed", result
    assert "核验准备" in result["answer"] and "本次聊天没有执行" in result["answer"]
    assert not calls and result["payload"]["kind"] == "chat"
    assert result["payload"]["retrieval"] is None and result["payload"]["source_reads"] == {}
    assert result["usage"]["model_calls"] == (2 if first else 1)


def test_evidence_search_then_rule_answer_can_be_saved_and_read_back(dynamic_case):
    from backend.tests.test_assistant_workflow import run, send

    _, definition = test_dynamic_workflow.confirm(dynamic_case, bindings=False)
    criterion = definition["criteria"][0]["criterion_id"]
    receipt = send(dynamic_case, "先找苹果原文，再解释已确认数量要求")
    report = run(dynamic_case, receipt, Decisions(("search_evidence", {"query": "苹果"}),
        ("read_checklist", {"query": "数量"}),
        ("answer_checklist", {"answer": BAD_QUOTE, "criterion_ids": [criterion]})))
    assert report.status == "completed", report
    result = dynamic_case[0].get(f"/api/v1/agent-runs/{receipt['run_id']}/assistant-result")
    assert result.status_code == 200, result.text
    payload = result.json()["result"]
    assert payload["checklist_answer"] and payload["retrieval"] is None and payload["source_reads"] == {}
    assert "9999" not in payload["answer"] and "买方要求" in payload["answer"]
