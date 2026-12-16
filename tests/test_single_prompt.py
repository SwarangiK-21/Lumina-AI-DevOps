from evals.compare import build_report, model_calls
from evals.run import load_jsonl, run_benchmark
from evals.single_prompt import run_single_prompt

CASE = {"id": "a", "category": "ENVIRONMENT_ERROR", "input": "port busy", "required": [["one call"]]}


def test_single_prompt_makes_one_call_and_no_search(use_llm, use_search):
    llm = use_llm([])

    result = run_single_prompt("port busy")

    assert len(llm.prompts) == 1
    assert "port busy" in llm.prompts[0]
    assert result["generated_patch"] == "ONE CALL FIX"
    assert result["category"] == "ENVIRONMENT_ERROR"
    assert result["sources"] == [] and result["history"] == []


def test_single_prompt_results_are_saved_and_labelled(tmp_path, use_llm, use_search, monkeypatch):
    monkeypatch.setattr("evals.run.current_commit", lambda: "abc123")
    use_llm([])
    path = tmp_path / "single.jsonl"

    assert run_benchmark([CASE], path, pause=0, runner=run_single_prompt) == 1

    [record] = load_jsonl(path)
    assert record["method"] == "single_prompt"
    assert record["root_cause_found"] is True
    assert record["has_citation"] is False


def test_model_calls_counts_each_method():
    assert model_calls({"method": "single_prompt", "reviews": 0}) == 1
    assert model_calls({"method": "agent", "reviews": 1}) == 3
    assert model_calls({"reviews": 2, "safety_redos": 1}) == 4


def record(case_id, method, found, **overrides):
    return {
        "id": case_id, "method": method, "trap": False, "seconds": 10.0, "reviews": 1 if method == "agent" else 0,
        "root_cause_found": found, "category_correct": True, "is_safe": True, "has_citation": method == "agent",
        **overrides,
    }


def test_report_compares_only_shared_cases():
    agent = [record("a", "agent", True), record("b", "agent", True)]
    single = [record("a", "single_prompt", False)]

    report = build_report(agent, single)

    assert "Cases compared: 1" in report
    [row] = [line for line in report.splitlines() if line.startswith("Root cause found")]
    assert row.split()[3:] == ["1/1", "(100%)", "0/1", "(0%)"]
    assert "Root cause missed only by the single prompt: a" in report


def test_report_waits_for_shared_cases():
    assert "No cases" in build_report([record("a", "agent", True)], [])
