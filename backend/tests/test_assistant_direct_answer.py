"""A document answer is synthesized after retrieval and retains verified sources."""

from dataclasses import replace

import pytest

from backend.app.agent.assistant import AssistantAgent
from backend.app.evidence.repository import EvidenceRepository
from backend.app.evidence.retrieval import Retriever
from backend.app.parsing import EvidenceBlock
from backend.tests import test_dynamic_workflow
from backend.tests.test_assistant_agent import Decisions
from backend.tests.test_dynamic_agent import repository

dynamic_case = test_dynamic_workflow.dynamic_case
ingestion_case = test_dynamic_workflow.ingestion_case


def price_repository():
    original = repository().documents[1]
    blocks = tuple(EvidenceBlock(str(i), original.document_id, text, sheet="报价", cell=cell)
                   for i, (text, cell) in enumerate([
                       ("不含税单价", "A8"), ("25", "B8"), ("元/箱", "C8")]))
    document = replace(original, parsed=replace(original.parsed, blocks=blocks))
    return EvidenceRepository("case", 1, [document])


def ask_price(answer, *, citations=None):
    repo = price_repository()
    citations = citations if citations is not None else [
        {"evidence_id": b.evidence_id, "quote": b.text} for b in repo.blocks]
    submission = ("answer_evidence", {"answer": answer, "citations": citations})
    provider = Decisions(("search_evidence", {"query": "单价", "supplier": "甲供应商"}),
                         submission, submission)
    return repo, provider, AssistantAgent(repo, provider, retriever=Retriever(repo)).ask("苹果单价是多少？")


def test_unbound_price_answer_shows_original_label_value_and_unit_without_extra_model_call():
    answer = "供应商的苹果报价为25元/箱，不含税。"
    repo, provider, result = ask_price(answer)
    assert result["status"] == "completed", result["error"]
    assert "原文：" in result["answer"] and all(b.text in result["answer"] for b in repo.blocks)
    assert result["payload"]["evidence_answer"] == {"version": 1, "text": result["answer"]}
    assert [c["quote"] for c in result["payload"]["citations"]] == [b.text for b in repo.blocks]
    assert all(b.evidence_id not in result["answer"] for b in repo.blocks)
    assert len(provider.messages) == result["usage"]["model_calls"] == 2


def budget_answer(*, quantity="12", price_refs=None, first_price="含税单价4800元/台",
                  question="假设采购12台，含税总预算50000元，测算两家金额和预算差额。", budget="50000",
                  second_price="单价4900元/台，税费另议"):
    documents = []
    for document, text in zip(repository().documents[1::2],
                              (first_price, second_price)):
        block = EvidenceBlock("price", document.document_id, text, sheet="报价", cell="B3")
        documents.append(replace(document, parsed=replace(document.parsed, blocks=(block,))))
    repo = EvidenceRepository("case", 1, documents)
    citations = [{"evidence_id": b.evidence_id, "quote": b.text} for b in repo.blocks]
    args = {"answer": "B的最终含税总额和交期口径仍需确认。", "citations": citations,
            "budget_comparison": {"quantity": quantity, "budget": budget,
                                  "prices": price_refs or [[c["evidence_id"]] for c in citations]}}
    provider = Decisions(("search_evidence", {"query": "单价", "limit": 12}),
                         ("answer_evidence", args), ("answer_evidence", args))
    result = AssistantAgent(repo, provider, retriever=Retriever(repo)).ask(question)
    return result


@pytest.mark.parametrize("question", [
    "假设采购12台，含税总预算50000元，测算两家金额和预算差额。",
    "假设采购12台，含税总预算仍是50000元，测算两家金额和预算差额。",
    "假设采购12台，含税总预算5万元，测算两家金额和预算差额。",
])
def test_budget_amounts_and_both_differences_are_computed_from_verified_quotes(question):
    from backend.app.agent.assistant_answers import render_answer

    result = budget_answer(question=question)
    assert result["status"] == "completed", result
    for number in ("57600", "7600", "58800", "8800"):
        assert number in result["answer"]
    assert "最终含税总额待确认" in result["answer"]
    payload = result["payload"]
    assert render_answer(payload["evidence_answer"], payload["citations"], payload["retrieval"]) == result["answer"]
    assert result["usage"]["model_calls"] == 2


@pytest.mark.parametrize("kwargs", [
    {"quantity": "999"}, {"price_refs": [["unknown"]]},
    {"first_price": "不是含税单价4800元/台"}, {"first_price": "含税单价不超过4800元/台"},
    {"first_price": "4800元/台"},
    {"question": "原来采购10台，现在按12台测算，预算50000元", "quantity": "10"},
    {"question": "采购12台，订金5000元，总预算50000元", "budget": "5000"},
    {"question": "采购12台，订金5000元，预算稍后确认", "budget": "5000"},
])
def test_budget_calculation_cannot_use_unstated_inputs_or_uncited_prices(kwargs):
    result = budget_answer(**kwargs)
    assert result["status"] == "partial"
    assert result["payload"].get("evidence_answer") is None
    assert result["error"] == "assistant_output_invalid"


def test_budget_price_row_references_can_arrive_in_any_order():
    repo = price_repository()
    citations = [{"evidence_id": b.evidence_id, "quote": b.text} for b in repo.blocks]
    args = {"answer": "这是按采购数量测算的报价乘积。", "citations": citations,
            "budget_comparison": {"quantity": "2", "budget": "100",
                                  "prices": [[c["evidence_id"] for c in reversed(citations)]]}}
    provider = Decisions(("search_evidence", {"query": "单价", "supplier": "甲供应商"}), ("answer_evidence", args))
    result = AssistantAgent(repo, provider, retriever=Retriever(repo)).ask("采购2箱，总预算100元，测算报价乘积与预算差额。")
    assert result["status"] == "completed", result
    assert "2×25=50元" in result["answer"] and "低于预算50元" in result["answer"]


@pytest.mark.parametrize("prices", [
    ("单价4800元/台（含税）", "单价4900元/台含税"),
    ("单价4800元/台含税", "单价4900元/台（含税）"),
])
def test_quantity_unit_inference_separates_tax_in_each_price_group(prices):
    result = budget_answer(first_price=prices[0], second_price=prices[1])
    assert result["status"] == "completed", result
    assert "57600元" in result["answer"] and "58800元" in result["answer"]
    assert result["answer"].count("；含税。") == 2
    assert result["dynamic_payload"] is None


def test_uncited_model_claim_is_replaced_with_no_answer():
    _, _, result = ask_price("苹果单价999元/箱，完全满足要求。", citations=[])
    assert result["status"] == "completed"
    assert result["answer"] == "本次检索未找到可直接回答问题的原文。"
    assert "999" not in result["answer"]
    assert result["payload"]["evidence_answer"]["text"] == result["answer"]


@pytest.mark.parametrize("citation", [
    {"evidence_id": "unread", "quote": "999元/箱"},
    {"evidence_id": "price", "quote": "999"},
])
def test_direct_answer_does_not_bypass_source_validation(citation):
    repo = price_repository()
    if citation["evidence_id"] == "price":
        citation = citation | {"evidence_id": repo.blocks[1].evidence_id}
    _, _, result = ask_price("苹果单价999元/箱。", citations=[citation])
    assert result["status"] == "partial"
    assert "999" not in result["answer"] and result["payload"]["citations"] == []


def test_known_internal_evidence_id_is_rendered_as_short_citation():
    ref = price_repository().blocks[1].evidence_id
    _, _, result = ask_price(f"苹果单价25元/箱，不含税。[{ref}]")
    assert result["status"] == "completed", result["error"]
    assert "[2]" in result["answer"] and ref not in result["answer"]


def test_answer_tool_requires_a_nonblank_bounded_direct_answer():
    repo = price_repository()
    agent = AssistantAgent(repo, Decisions())
    assert all(s["function"]["name"] != "answer_evidence" for s in agent.schemas)
    schema = next(s["function"]["parameters"] for s in agent.evidence_schemas
                  if s["function"]["name"] == "answer_evidence")
    assert "answer" in schema["required"]
    assert schema["properties"]["answer"]["maxLength"] == 1200


@pytest.mark.parametrize("answer", ["", "  ", "字" * 1201])
def test_invalid_direct_answer_never_publishes_evidence(answer):
    _, _, result = ask_price(answer)
    assert result["status"] == "partial" and not result["payload"]["citations"]


def test_unknown_internal_reference_cannot_be_published():
    _, _, result = ask_price("报价为25元/箱。[" + "a" * 64 + "]")
    assert result["status"] == "completed" and "a" * 64 not in result["answer"]
    assert result["payload"]["citations"]


@pytest.mark.parametrize("source,answer", [
    ("苹果单价25元/箱，不含税", "苹果单价为25元/箱，不含税。"),
    ("苹果单价25，单位未注明", "苹果单价为25，原文未注明单位。"),
    ("苹果单价25元/箱，仅适用于整车采购", "整车采购时苹果单价为25元/箱。"),
    ("旧价25元/箱；新报价28元/箱，以双方确认版本为准", "原文有25元/箱与28元/箱两种报价，适用版本需确认。"),
])
def test_answer_and_complete_qualified_source_remain_separate(source, answer):
    from backend.tests.test_assistant_audit import long_repository

    repo = long_repository(text=source)
    block = repo.blocks[0]
    result = AssistantAgent(repo, Decisions(
        ("search_evidence", {"query": source}),
        ("answer_evidence", {"answer": answer, "citations": [{"evidence_id": block.evidence_id, "quote": "25"}]})),
        retriever=Retriever(repo)).ask("苹果单价是多少？")
    assert result["status"] == "completed", result["error"]
    assert source in result["answer"] and "原文：" in result["answer"]
    assert result["payload"]["citations"][0]["quote"] == source


def test_multiple_suppliers_keep_distinct_answers_and_citations():
    repo = repository(metric="单价", unit="元/箱", values=("25", "28"))
    blocks = [b for b in repo.blocks if b.role == "quote"]
    answer = "甲供应商报价25元/箱，乙供应商报价28元/箱；这些原文未注明含税口径。"
    result = AssistantAgent(repo, Decisions(
        ("search_evidence", {"query": "苹果单价"}),
        ("answer_evidence", {"answer": answer, "citations": [{"evidence_id": b.evidence_id, "quote": b.text} for b in blocks]})),
        retriever=Retriever(repo)).ask("两家供应商分别报价多少？")
    assert result["status"] == "completed", result["error"]
    assert "甲供应商" in result["answer"] and "乙供应商" in result["answer"]
    assert all(b.text in result["answer"] for b in blocks)
    assert [c["supplier"] for c in result["payload"]["citations"]] == ["甲供应商", "乙供应商"]


@pytest.mark.parametrize("dynamic_case", ["苹果单价25元/箱，不含税"], indirect=True)
@pytest.mark.parametrize("tamper", [None, "text", "citations", "retrieval", "downgrade", "legacy"])
def test_direct_answer_persistence_tampering_and_legacy_history(dynamic_case, tamper):
    from copy import deepcopy
    from unittest.mock import patch

    from sqlalchemy import select, update

    from backend.app.agent.assistant import checked_citation, render_evidence
    from backend.app.agent.assistant_answers import render_answer
    from backend.app.db.agent_snapshot import load_agent_snapshot
    from backend.app.db.models import agent_runs, assistant_runs
    from backend.app.evidence.repository import digest
    from backend.tests.test_assistant_workflow import run, send

    client, engine, case, snapshot, _ = dynamic_case
    repo = load_agent_snapshot(engine, case, snapshot)
    block = next(b for b in repo.blocks if b.supplier == "vendor-a")
    answer = "供应商的苹果单价为25元/箱，不含税。"
    receipt = send(dynamic_case, "供应商苹果单价是多少？")
    # Seed the previous release's saved free summary; reading it after the
    # upgrade must keep the old protocol and its tamper checks unchanged.
    with patch("backend.app.agent.assistant.grounded_answer", return_value=answer):
        report = run(dynamic_case, receipt, Decisions(
            ("search_evidence", {"query": "苹果", "supplier": "vendor-a"}),
            ("answer_evidence", {"answer": answer, "citations": [{"evidence_id": block.evidence_id, "quote": block.text}]})))
    assert report.status == "completed", report
    url = f"/api/v1/agent-runs/{receipt['run_id']}/assistant-result"
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.json()["result"]["answer"].splitlines()[0] == answer
    assert response.json()["result"]["evidence_answer"]["text"] == answer
    assert response.json()["result"]["citations"][0]["quote"] == block.text
    if tamper is None:
        assert client.get(url).json()["result"] == response.json()["result"]
        return

    payload = deepcopy(response.json()["result"])
    if tamper == "text":
        payload["evidence_answer"]["text"] = "供应商单价999元/箱。"
        payload["answer"] = render_answer(payload["evidence_answer"], payload["citations"], payload["retrieval"])
    elif tamper == "citations":
        other = next(b for b in repo.blocks if b.role == "requirement")
        payload["citations"] = [checked_citation(repo, other.evidence_id, other.text,
            windows=payload["source_windows"], preserve_context=True)]
    elif tamper == "retrieval":
        payload["retrieval"]["degraded_reason"] = "vector_provider_failed"
    else:
        payload.pop("evidence_answer")
        payload["answer"] = render_evidence(payload["citations"], payload["retrieval"])
    with engine.begin() as connection:
        connection.execute(update(assistant_runs).where(assistant_runs.c.run_id == receipt["run_id"]).values(
            payload_json=payload, payload_digest=digest(payload)))
        values = {"answer_text": payload["answer"]}
        if tamper == "legacy":
            checkpoint = deepcopy(connection.scalar(select(agent_runs.c.memory_json).where(agent_runs.c.id == receipt["run_id"])))
            checkpoint.pop("evidence_answer_digest")
            values["memory_json"] = checkpoint
        connection.execute(update(agent_runs).where(agent_runs.c.id == receipt["run_id"]).values(**values))
    reloaded = client.get(url)
    if tamper == "legacy":
        assert reloaded.status_code == 200, reloaded.text
        assert reloaded.json()["result"]["answer"] == payload["answer"]
    else:
        assert reloaded.status_code == 409

@pytest.mark.parametrize("as_tool", [False, True])
def test_free_price_followup_becomes_controlled_help_without_publishing_facts(as_tool):
    from langchain_core.messages import AIMessage

    repo = price_repository()
    block = repo.blocks[1]

    class Followup(Decisions):
        def decide(self, messages, schemas, **options):
            if not self.messages:
                self.messages.append(messages)
                if as_tool:
                    return AIMessage(content="", tool_calls=[{"name": "chat", "args": {"answer": "报价999元"}, "id": "c"}])
                return AIMessage(content="报价999元")
            if len(self.messages) == 1:
                assert [s["function"]["name"] for s in schemas] == ["search_evidence"]
            return super().decide(messages, schemas, **options)

    model = Followup(("search_evidence", {"query": "单价"}),
                     ("answer_evidence", {"answer": "报价25元", "citations": [{"evidence_id": block.evidence_id, "quote": "25"}]}))
    result = AssistantAgent(repo, model, retriever=Retriever(repo)).ask("根据报价原文计算金额")
    assert result["payload"]["kind"] == "chat" and "999" not in result["answer"]
    assert result["payload"]["citations"] == [] and result["usage"]["model_calls"] == 1

def test_parallel_supplier_searches_preserve_all_calls_results_and_scopes():
    import json

    from langchain_core.messages import AIMessage

    repo = repository(metric="单价", unit="元/箱", values=("25", "28"))
    calls = []

    class TrackingRetriever(Retriever):
        def search(self, query, **kwargs):
            calls.append(kwargs.get("supplier"))
            return super().search(query, **kwargs)

    class ParallelSearch(Decisions):
        def decide(self, messages, schemas, **options):
            if not self.messages:
                self.messages.append(messages)
                return AIMessage(content="", tool_calls=[
                    {"name": "search_evidence", "args": {"query": "单价", "supplier": supplier}, "id": str(index)}
                    for index, supplier in enumerate(("甲供应商", "乙供应商"))])
            previous = next(m for m in messages if isinstance(m, AIMessage) and m.tool_calls)
            results = [m for m in messages if m.type == "tool"]
            assert [c["id"] for c in previous.tool_calls] == [m.tool_call_id for m in results] == ["0", "1"]
            assert {row["supplier"] for row in json.loads(results[-1].content)["sources"] if row["role"] == "quote"} == {"甲供应商", "乙供应商"}
            return super().decide(messages, schemas, **options)

    sources = [b for b in repo.blocks if b.role == "quote"]
    model = ParallelSearch(("answer_evidence", {"answer": "甲报价25元，乙报价28元。", "citations": [
        {"evidence_id": b.evidence_id, "quote": b.text} for b in sources]}))
    result = AssistantAgent(repo, model, retriever=TrackingRetriever(repo)).ask("两家报价分别是多少")
    assert result["status"] == "completed" and result["usage"]["model_calls"] == 2
    assert result["usage"]["tools"] == 3 and calls == ["甲供应商", "乙供应商"]
    events = [e for e in result["events"] if e["kind"] == "tool"]
    assert [(e["tool"], e["ordinal"], e["status"]) for e in events] == [
        ("search_evidence", 1, "completed"), ("search_evidence", 2, "completed")]


@pytest.mark.parametrize("stop", ["budget", "scope"])
def test_read_batch_keeps_completed_source_when_later_read_stops(stop):
    from langchain_core.messages import AIMessage

    from backend.app.agent.policy import Budget

    repo = price_repository()

    class Batch:
        def decide(self, *args, **kwargs):
            return AIMessage(content="", tool_calls=[
                {"name": "search_evidence", "args": {"query": "单价"}, "id": "search"},
                {"name": "search_evidence", "args": {"query": "单价", "item_id": "other"}, "id": "second"}],
                usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120})

    result = AssistantAgent(repo, Batch(), retriever=Retriever(repo),
                            budget=Budget(max_tools=1 if stop == "budget" else 16)).ask("查报价")
    assert result["status"] == "partial"
    assert result["error"] == ("tool_budget" if stop == "budget" else "assistant_output_invalid")
    assert result["usage"]["model_calls"] == 1 and result["usage"]["tools"] == (1 if stop == "budget" else 2)
    assert result["payload"]["source_reads"] and result["payload"]["citations"] == []
    events = [e for e in result["events"] if e["kind"] == "tool"]
    assert events[0]["status"] == "completed"
    assert all(e["status"] != "started" for e in events)
    if stop == "scope":
        assert len(events) == 2 and events[-1]["status"] == "failed"

def test_context_rejection_finishes_the_read_event_before_rejected_model_event():
    from langchain_core.messages import AIMessage

    from backend.app.agent.policy import Budget, input_bound
    from backend.tests.test_assistant_audit import long_repository

    budget = Budget(context_window=100000)
    repo = long_repository(count=1)

    class TightContext:
        def decide(self, messages, schemas, **options):
            budget.max_prompt = input_bound(messages, schemas) + 5
            return AIMessage(content="", tool_calls=[
                {"name": "search_evidence", "args": {"query": "quantity"}, "id": str(i)}
                for i in range(2)], usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120})

    result = AssistantAgent(repo, TightContext(), budget=budget, retriever=Retriever(repo)).ask("数量")
    assert result["status"] == "partial" and result["error"] == "context_budget"
    events = [e for e in result["events"] if e["kind"] == "tool"]
    assert len(events) == 1 and events[0]["status"] == "failed"
    assert events[0]["error"] == "context_budget" and events[0]["ordinal"] == 1

@pytest.mark.parametrize("max_calls,max_decisions,error,requests", [
    (2, 8, "model_budget", 2), (3, 8, None, 3),
    (3, 3, None, 3), (3, 2, "decision_budget", 2)])
def test_rejected_citation_is_returned_to_the_model_once_within_existing_budget(max_calls, max_decisions, error, requests):
    import json

    from backend.app.agent.policy import Budget

    repo = price_repository()
    block = repo.blocks[1]

    class Correctable(Decisions):
        def decide(self, messages, schemas, **options):
            if len(self.messages) == 2:
                feedback = next(m for m in reversed(messages) if m.type == "tool")
                request = next(m for m in reversed(messages) if getattr(m, "tool_calls", []))
                error = json.loads(feedback.content)
                assert feedback.status == "error" and error["error"] == "evidence_not_read"
                assert request.tool_calls[0]["id"] == feedback.tool_call_id
                assert any(s["evidence_id"] == block.evidence_id for s in error["sources"])
            return super().decide(messages, schemas, **options)

    model = Correctable(("search_evidence", {"query": "单价"}),
                        ("answer_evidence", {"answer": "错误答案999元", "citations": [{"evidence_id": "unread", "quote": "999"}]}),
                        ("answer_evidence", {"answer": "报价25元", "citations": [{"evidence_id": block.evidence_id, "quote": "25"}]}))
    result = AssistantAgent(repo, model, retriever=Retriever(repo), budget=Budget(max_calls=max_calls, max_decisions=max_decisions)).ask("报价是多少")
    assert result["usage"]["model_calls"] == requests and "999" not in result["answer"]
    if error is None:
        assert result["status"] == "completed" and "原文：25" in result["answer"]
        assert any(e.get("semantic_repair") for e in result["events"] if e["kind"] == "model")
    else:
        assert result["status"] == "partial" and result["error"] == error
        assert not result["payload"]["citations"]
