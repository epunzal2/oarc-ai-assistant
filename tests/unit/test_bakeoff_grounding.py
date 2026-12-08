"""Provider-free regression coverage for embedding bake-off generation and judging."""

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from src.evaluation import batch_runner
from src.evaluation.llm_judge import LLMJudge
from src.rag import rag_pipeline


@pytest.mark.parametrize(
    "config_name", ["embedding_bakeoff", "embedding_bakeoff_smoke"]
)
def test_bakeoff_scores_only_evidence_used_by_generator(
    config_name, tmp_path, monkeypatch
):
    config = yaml.safe_load(Path(f"configs/evaluation/{config_name}.yml").read_text())
    config["experiment"]["output_dir"] = str(tmp_path)
    config["sweeps"] = {
        "embedding_models": [{"name": "synthetic"}],
        "chunk_size": [256],
        "chunk_overlap": [32],
        "top_k": [2],
    }
    config["frozen"]["generator"]["n_ctx"] = 1024
    questions = [
        "Which color is {answer}?",
        "Which shape?",
        "Which size?",
        "Which age?",
        "Which way?",
    ]
    answers = ["blue", "square", "small", "new", "left"]
    references = ["REFERENCE_ONLY red", "square", "small", "new", "left"]
    for name, texts in [("queries", questions), ("answers", references)]:
        path = tmp_path / f"{name}.jsonl"
        path.write_text(
            "".join(
                json.dumps({"id": str(i), "text": x}) + "\n"
                for i, x in enumerate(texts)
            )
        )
        config["dataset"][f"{name}_path"] = str(path)
    # The qrel always points to the second document, beyond the generator context cap.
    qrels = tmp_path / "qrels.tsv"
    qrels.write_text("".join(f"{i} 0 doc2 1\n" for i in range(len(questions))))
    config["dataset"]["qrels_path"] = str(qrels)

    def retrieve(question):
        if question == questions[-1]:
            return []
        fact = ["blue", "round", "small", "new"][questions.index(question)]
        return [
            Document(
                page_content=fact + "\n" + "x" * 2000, metadata={"chunk_id": "doc1"}
            ),
            Document(page_content="square HIDDEN_TAIL", metadata={"chunk_id": "doc2"}),
        ]

    generator_evidence = {}

    def generate(prompt):
        text = prompt.to_string()
        context, rest = text.split("Retrieved context:\n")[1].split("\n\nQuestion:\n")
        question = rest.split("\n\n", 1)[0]
        generator_evidence[question] = context
        return answers[questions.index(question)]

    judge_prompts = []

    def complete(prompt):
        judge_prompts.append(prompt)
        question = prompt.split("Question: ")[1].split("\n")[0]
        answer = prompt.split("Answer: ")[1].split("\n")[0]
        evidence = prompt.split("Retrieved evidence: ")[1].split("\n\nReturn ONLY")[0]
        assert evidence == generator_evidence[question]
        assert 0 < len(evidence) < 2000
        assert answer == answers[questions.index(question)]
        assert "HIDDEN_TAIL" not in prompt
        assert "REFERENCE_ONLY" not in prompt
        if question == questions[2]:
            return '{"justification": "no score"}'
        if question == questions[3]:
            raise RuntimeError("synthetic failure")
        return json.dumps(
            {"score": 5 if answer in evidence else 1, "justification": "fixture"}
        )

    monkeypatch.setenv("RAG_CORPUS_PROFILE", "legacy")
    monkeypatch.setenv("RAG_SOURCE_POLICY_ENABLED", "false")
    monkeypatch.setenv("RAG_MAX_CONTEXT_TOKENS", "512")
    monkeypatch.setattr(rag_pipeline, "_ENCODING", None)
    monkeypatch.setattr(rag_pipeline, "get_sampler", Mock())
    monkeypatch.setattr(
        rag_pipeline.config,
        "MLFLOW",
        replace(
            rag_pipeline.config.MLFLOW,
            enabled=False,
            runtime_sampling_probability=0,
        ),
    )
    monkeypatch.setattr(batch_runner, "load_corpus", lambda *args: [])
    monkeypatch.setattr(batch_runner, "chunk_documents", Mock(return_value=[]))
    monkeypatch.setattr(batch_runner, "load_embedding_from_spec", Mock())
    store = Mock()
    store.as_retriever.return_value = RunnableLambda(retrieve)
    monkeypatch.setattr(batch_runner, "build_vector_store", Mock(return_value=store))

    runner = batch_runner.BatchRunner(config)
    runner._generator_llm = RunnableLambda(generate)
    runner._judge = LLMJudge(config["judge"], Mock(get_completion=complete))
    run = runner.run()["runs"][0]

    assert len(judge_prompts) == len(set(judge_prompts)) == 4
    assert run["metrics"] == {
        "recall@10": 0.8,
        "ndcg@10": 0.5047,
        "judged_count": 2,
        "unjudged_count": 3,
        "faithfulness": 0.5,
        "hallucination_rate": 0.5,
        "mean_judge_score": 3,
    }
    records = batch_runner.load_jsonl(
        tmp_path / "runs" / run["run_id"] / "responses.jsonl"
    )
    assert [r["judge_score"] for r in records] == [5, 1, None, None, None]
    assert [r["judge_status"] for r in records] == [
        "scored",
        "scored",
        "invalid_score",
        "judge_error",
        "missing_evidence",
    ]
    assert all("question" not in r and "generator_evidence" not in r for r in records)

    # A completely unavailable judge still produces retrieval metrics and explicit null rates.
    runner.config["runtime"]["resume"] = False
    monkeypatch.setattr(
        runner, "_get_judge", Mock(side_effect=FileNotFoundError("missing judge"))
    )
    metrics = runner.run()["runs"][0]["metrics"]
    assert metrics["recall@10"] == 0.8 and metrics["ndcg@10"] == 0.5047
    assert metrics["judged_count"] == 0 and metrics["unjudged_count"] == 5
    assert all(
        metrics[name] is None
        for name in ("faithfulness", "hallucination_rate", "mean_judge_score")
    )

    # A custom resume directory may still contain old constant-prompt results.
    runner.config["runtime"]["resume"] = True
    checkpoint = tmp_path / "runs" / run["run_id"] / "metrics.json"
    checkpoint.write_text(json.dumps({"metrics": {"faithfulness": 1.0}}))
    previous_summary = Path(runner.per_run_metrics_path).read_bytes()
    with pytest.raises(ValueError, match="Legacy judge metrics"):
        runner.run()
    assert Path(runner.per_run_metrics_path).read_bytes() == previous_summary


@pytest.mark.parametrize(
    "reply", ["", "{}", '{"score":0}', '{"score":6}', '{"score":true}', '{"score":2.5}']
)
def test_invalid_judge_scores_are_unavailable(reply):
    judge = LLMJudge({}, Mock(get_completion=Mock(return_value=reply)))
    assert judge.evaluate_grounding("question", "answer", "evidence")[0] is None


def test_static_reference_rubric_renders_each_field_once():
    complete = Mock(
        return_value='```json\n{"score": "4", "justification": "close"}\n```'
    )
    judge = LLMJudge({"prompt": "Assess agreement."}, Mock(get_completion=complete))
    assert judge.evaluate("literal {answer}", "{ground_truth}", "reference") == (
        4,
        "close",
    )
    complete.assert_called_once_with(
        "Assess agreement.\nQuestion: literal {answer}\nAnswer: {ground_truth}\nGround truth: reference"
    )
