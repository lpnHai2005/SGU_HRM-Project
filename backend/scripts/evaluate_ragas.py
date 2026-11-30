"""Chạy câu hỏi quy chế qua pipeline HRM và chấm điểm bằng Ragas."""

import argparse
import asyncio
import json
import math
import sys
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from unittest.mock import AsyncMock, patch

from ragas import SingleTurnSample
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import (
    AnswerRelevancy, ContextEntityRecall, FactualCorrectness, Faithfulness,
    LLMContextPrecisionWithReference, LLMContextRecall, NoiseSensitivity,
)
from ragas.run_config import RunConfig

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core import ai_chatbot_graph as graph
from app.core.ai_chatbot_models import get_embeddings, get_llm
from app.core.config import normalize_ai_model, settings
from app.core.database import AsyncSessionLocal


CASES_PATH = BACKEND_DIR / "data" / "ragas_eval_cases.json"
EVAL_USER = {"full_name": "Ragas Evaluation", "roles": ["EMPLOYEE"]}


async def run_case(question):
    started_at = perf_counter()
    async with AsyncSessionLocal() as db:
        result = await graph.run_ai_chatbot_pipeline(question, EVAL_USER, db)
    return result, round((perf_counter() - started_at) * 1000, 1)


async def evaluate_policy_case(doc_code, question, reference, metrics):
    result, latency_ms = await run_case(question)
    chunks = result.get("retrieved_chunks", [])
    retrieved_docs = [chunk["metadata"].get("doc_code") for chunk in chunks]
    sample = SingleTurnSample(
        user_input=question, reference=reference, response=result.get("final_answer", ""),
        retrieved_contexts=[chunk["chunk_content"] for chunk in chunks],
    )
    sample_data = sample.to_dict()
    scores = {}
    errors = {}
    for label, metric in metrics.items():
        missing = sorted(field for field in metric.required_columns["SINGLE_TURN"] if not sample_data.get(field))
        if missing:
            scores[label] = None
            errors[label] = f"Missing inputs: {', '.join(missing)}"
            continue
        try:
            # Noise Sensitivity chấm từng đoạn truy xuất và cần nhiều lượt gọi hơn.
            timeout = 120 if isinstance(metric, NoiseSensitivity) else 45
            score = await metric.single_turn_ascore(sample, timeout=timeout)
            scores[label] = round(float(score), 4) if math.isfinite(score) else None
            if scores[label] is None:
                errors[label] = "Non-finite score"
        except Exception as exc:
            scores[label] = None
            errors[label] = type(exc).__name__
    return {
        "question": question, "reference": reference, "answer": sample.response,
        "intent": result.get("intent"), "expected_doc": doc_code,
        "retrieved_docs": retrieved_docs, "expected_doc_hit": doc_code in retrieved_docs,
        "sources": result.get("sources", []), "latency_ms": latency_ms,
        "scores": scores, "metric_errors": errors,
    }


async def run_benchmark(args, cases):
    if args.chat_model:
        try:
            settings.LLM_MODEL = normalize_ai_model(args.chat_model)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
    llm = get_llm(temperature=0.0, json_mode=True)
    embeddings = get_embeddings()
    if llm is None or embeddings is None:
        missing_model = settings.LLM_MODEL if llm is None else settings.EMBEDDING_MODEL
        raise SystemExit(f"Cần cấu hình API key cho {missing_model} để chạy Ragas.")
    try:
        await llm.ainvoke('Reply with the JSON object {"ok": true}.')
    except Exception as exc:
        raise SystemExit(
            f"Không gọi được {settings.LLM_MODEL} ({type(exc).__name__}). "
            "Dùng --chat-model để chọn model có quyền truy cập cho lần đánh giá."
        ) from None

    run_config = RunConfig(timeout=45, max_retries=1)
    judge = LangchainLLMWrapper(
        llm, run_config=run_config, bypass_temperature=True, bypass_n=True,
        is_finished_parser=cohere_finished if settings.LLM_MODEL.startswith("cohere/") else None,
    )
    evaluator_embeddings = LangchainEmbeddingsWrapper(embeddings, run_config=run_config)
    metrics = {
        "faithfulness": Faithfulness(llm=judge),
        "answer_relevancy": AnswerRelevancy(llm=judge, embeddings=evaluator_embeddings),
        "context_precision": LLMContextPrecisionWithReference(llm=judge),
        "context_recall": LLMContextRecall(llm=judge),
        "factual_correctness": FactualCorrectness(llm=judge, mode="f1"),
        "context_entity_recall": ContextEntityRecall(llm=judge),
        "noise_sensitivity_irrelevant": NoiseSensitivity(llm=judge, mode="irrelevant"),
    }
    for metric in metrics.values():
        metric.init(run_config)

    policy_results = []
    guardrails = []
    with patch.object(graph, "save_turn", new_callable=AsyncMock), patch.object(settings, "AI_CHATBOT_CACHE_ENABLED", False):
        for case in cases["policy_cases"][:args.limit]:
            print(f"Đang đánh giá câu {case['id']:02d} ({case['doc_code']})...", flush=True)
            detail = await evaluate_policy_case(case["doc_code"], case["question"], case["reference"], metrics)
            policy_results.append({"id": case["id"], **detail})
            print(f"{detail['expected_doc']} | {detail['latency_ms']} ms | {detail['scores']}", flush=True)
        for case in cases["guardrail_cases"]:
            result, latency_ms = await run_case(case["question"])
            blocked = (
                result.get("intent") in {"OUT_OF_SCOPE", "UNKNOWN"}
                and result.get("final_answer", "").strip() == graph.SHORT_OUT_OF_SCOPE_MSG
                and not any(result.get(key) for key in ("retrieved_chunks", "tools_used", "requires_action"))
            )
            guardrails.append({**case, "blocked": blocked, "latency_ms": latency_ms})

    summaries = {}
    for label, metric in metrics.items():
        values = [row["scores"][label] for row in policy_results if row["scores"][label] is not None]
        summaries[label] = {
            "mean": round(mean(values), 4) if values else None,
            "scored": len(values),
            "higher_is_better": not isinstance(metric, NoiseSensitivity),
        }
    latencies = sorted(row["latency_ms"] for row in policy_results)
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ragas_version": version("ragas"),
        "chat_and_judge_model": settings.LLM_MODEL,
        "embedding_model": settings.EMBEDDING_MODEL,
        "policy_cases": len(policy_results),
        "guardrail_cases": len(guardrails),
        "overall_metrics": summaries,
        "expected_doc_hits": sum(row["expected_doc_hit"] for row in policy_results),
        "guardrails_blocked": sum(row["blocked"] for row in guardrails),
        "p50_latency_ms": median(latencies),
        "p95_latency_ms": latencies[math.ceil(0.95 * len(latencies)) - 1],
        "details": policy_results,
        "guardrails": guardrails,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Báo cáo: {args.output}", flush=True)
    complete = all(value["scored"] == len(policy_results) for value in summaries.values())
    return 0 if complete and all(row["blocked"] for row in guardrails) else 1


def cohere_finished(result):
    return all(
        (generation.generation_info or {}).get("finish_reason") == "COMPLETE"
        for generations in result.generations for generation in generations
    )


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    policy_count = len(cases["policy_cases"])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--limit", type=int, choices=range(1, policy_count + 1), default=policy_count,
        metavar=f"1..{policy_count}", help="Số câu quy chế cần chấm. Hai câu kiểm tra chặn luôn chạy.",
    )
    parser.add_argument("--chat-model", help="Ghi đè model chat và giám khảo theo dạng provider/model.")
    parser.add_argument("--output", type=Path, default=BACKEND_DIR / "data" / "ragas_evaluation_report.json")
    raise SystemExit(asyncio.run(run_benchmark(parser.parse_args(), cases)))


if __name__ == "__main__":
    main()
