"""The analysis loop permits plain explanations while retaining source-bound answers."""

import pytest
from langchain_core.messages import AIMessage

from backend.app.agent.assistant import AssistantAgent
from backend.app.agent.policy import Budget
from backend.app.evidence.repository import EvidenceRepository
from backend.app.evidence.retrieval import Retriever
from backend.app.providers import ChatModelProvider, ProviderError
from backend.tests.test_assistant_direct_answer import price_repository
from backend.tests.test_dynamic_agent import call
from backend.tests.test_provider_contract import RecordingChatModel


def text(answer):
    return AIMessage(content=answer, usage_metadata={
        "input_tokens": 100, "output_tokens": 25, "total_tokens": 125})


def test_explanation_uses_plain_text_without_formal_execution_or_tool_budget():
    model = RecordingChatModel(responses=[text("正式核验会按已确认要求逐项检查资料；你也可以先分析报价。")])
    formal_calls = []
    result = AssistantAgent(EvidenceRepository.empty("case", "snap"), ChatModelProvider(model),
        formal=lambda *args: formal_calls.append(args)).ask("正式核验怎么做？")
    assert result["status"] == "completed", result["error"]
    assert result["payload"]["kind"] == "chat"
    assert result["payload"]["candidate"] is None and not result["payload"]["citations"]
    assert result["dynamic_payload"] is None and not formal_calls
    assert result["usage"]["model_calls"] == 1 and result["usage"]["tools"] == 0
    assert result["usage"]["actual_input"] == 100
    assert model.requests[0]["tool_choice"] == "auto"


def test_analysis_needs_no_confirmed_checklist_and_preserves_tax_qualifier_and_sources():
    repo = price_repository()
    answer = "报价为25元/箱，不含税；最终含税金额仍需确认。本次为资料分析。"
    model = RecordingChatModel(responses=[
        call("search_evidence", {"query": "单价", "supplier": "甲供应商"}),
        call("answer_evidence", {"answer": answer, "citations": [
            {"evidence_id": block.evidence_id, "quote": block.text} for block in repo.blocks]}),
    ])
    result = AssistantAgent(repo, ChatModelProvider(model), retriever=Retriever(repo)).ask("帮我看看报价")
    assert result["status"] == "completed", result["error"]
    assert "25" in result["answer"] and "不含税" in result["answer"] and result["payload"]["kind"] == "evidence"
    assert "原文：" in result["answer"]
    assert result["payload"]["retrieval"]["complete_coverage"] is False
    assert len(result["payload"]["citations"]) == 3
    assert result["dynamic_payload"] is None and result["payload"]["candidate"] is None
    assert [request["tool_choice"] for request in model.requests] == ["auto", "required"]


@pytest.mark.parametrize("first", [
    ("search_evidence", {"query": "单价"}),
    ("prepare_changes", {"criterion_ids": [], "item_ids": []}),
])
def test_plain_text_cannot_end_source_answer_or_apply_a_requirement_change(first):
    repo = price_repository()
    model = RecordingChatModel(responses=[call(*first), text("已满足采购要求并更新了清单。")])
    result = AssistantAgent(repo, ChatModelProvider(model), retriever=Retriever(repo)).ask("看看价格")
    assert result["status"] == "partial" and result["error"] == "invalid_output"
    assert "已满足" not in result["answer"]
    assert not result["payload"]["citations"] and result["payload"]["candidate"] is None
    assert result["dynamic_payload"] is None
    assert model.requests[-1]["tool_choice"] == "required"
    assert result["usage"]["model_calls"] == 2


def test_unknown_connection_failure_has_readable_explanation_without_replay():
    class Unavailable:
        calls = 0

        def decide(self, *args, **kwargs):
            self.calls += 1
            raise ProviderError("connection_error", outcome_unknown=True)

    provider = Unavailable()
    result = AssistantAgent(EvidenceRepository.empty("case", "snap"), provider).ask("你好")
    assert provider.calls == 1 and result["status"] == "partial"
    assert result["error"] == "connection_error"
    assert "无法连接模型" in result["answer"] and "结果未知" in result["answer"]
    assert "未自动重试" in result["answer"]
    assert result["events"][-1]["outcome_unknown"] is True
    assert result["usage"]["unknown_usage_calls"] == 1


def test_last_retrieval_turn_answers_from_earlier_sources_when_another_field_is_missing():
    repo = price_repository()
    model = RecordingChatModel(responses=[
        call("search_evidence", {"query": "单价"}),
        call("search_evidence", {"query": "不存在的交期"}),
        call("answer_evidence", {"answer": "报价25元/箱，不含税；本次尚未核实交期。", "citations": [
            {"evidence_id": block.evidence_id, "quote": block.text} for block in repo.blocks]}),
    ])
    result = AssistantAgent(repo, ChatModelProvider(model), retriever=Retriever(repo),
                            budget=Budget(max_decisions=3)).ask("分析价格和交期")
    assert result["status"] == "completed", result["error"]
    assert result["usage"]["model_calls"] == 3
    assert [s['function']['name'] for s in model.requests[-1]['tools']] == ['answer_evidence']
    assert model.requests[-1]['tool_choice'] == 'answer_evidence'
    final_sources = next(m.content for m in reversed(model.requests[-1]['messages']) if m.type == 'tool')
    assert '不含税单价' in final_sources and '25' in final_sources and '元/箱' in final_sources
    assert len(result['payload']['citations']) == 3 and result['dynamic_payload'] is None


def test_repeated_rejected_tool_response_keeps_actual_usage_after_one_correction():
    response = call('chat', {'answer': 25})
    model = RecordingChatModel(responses=[response, response])
    result = AssistantAgent(price_repository(), ChatModelProvider(model)).ask('分析价格')
    assert result['status'] == 'partial' and result['error'] == 'invalid_output'
    assert result['usage']['model_calls'] == 2 and result['usage']['unknown_usage_calls'] == 0
    assert result['usage']['actual_input'] == response.usage_metadata['input_tokens'] * 2
    assert result['events'][-1]['usage'] == response.usage_metadata
    assert result['events'][-1]['failure_detail'] == 'tool_schema_type'
    assert not result['payload']['citations'] and len(model.requests) == 2


def test_rejected_response_usage_is_visible_even_when_it_exceeds_budget():
    response = call('answer_evidence', {'answer': 25, 'citations': []})
    response.usage_metadata = {'input_tokens': 50000, 'output_tokens': 25, 'total_tokens': 50025}
    result = AssistantAgent(price_repository(), ChatModelProvider(RecordingChatModel(responses=[response])),
                            budget=Budget(max_input=48000)).ask('分析价格')
    assert result['error'] in {'token_budget', 'input_budget'}
    assert result['events'][-1]['usage'] == response.usage_metadata
