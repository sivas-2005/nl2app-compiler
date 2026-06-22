"""
EVAL RUNNER

Runs the full dataset (20 prompts) through the pipeline and produces a
metrics report: success rate, retries per request, failure types,
latency, and a cost estimate.

Run with: python -m eval.runner
Outputs:  eval/results.json  +  prints a summary table to stdout
"""

import env_setup  # noqa: F401 -- loads .env before anything touches os.environ
import json
import time
from eval.dataset import get_all_prompts
from pipeline.orchestrator import run_pipeline

# Claude Sonnet pricing (per million tokens) -- update if pricing changes.
# Used only for the cost/quality tradeoff analysis, not for billing.
INPUT_COST_PER_M = 3.00
OUTPUT_COST_PER_M = 15.00


def estimate_cost(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens / 1_000_000) * INPUT_COST_PER_M + (
        output_tokens / 1_000_000
    ) * OUTPUT_COST_PER_M


def run_eval():
    prompts = get_all_prompts()
    results = []

    for i, item in enumerate(prompts):
        print(f"[{i+1}/{len(prompts)}] ({item['category']}) {item['prompt'][:60]}...")
        t0 = time.time()
        pipeline_result = run_pipeline(item["prompt"])
        wall_time = time.time() - t0

        total_input_tokens = sum(
            sr.total_input_tokens for sr in pipeline_result.stage_results.values()
        )
        total_output_tokens = sum(
            sr.total_output_tokens for sr in pipeline_result.stage_results.values()
        )

        results.append({
            "prompt": item["prompt"],
            "category": item["category"],
            "success": pipeline_result.success,
            "failed_stage": pipeline_result.failed_stage,
            "failure_detail": pipeline_result.failure_detail,
            "total_attempts": pipeline_result.total_attempts,
            "total_repairs": pipeline_result.total_repairs,
            "total_regenerations": pipeline_result.total_regenerations,
            "clarification_needed": pipeline_result.clarification_needed,
            "consistency_issues_fixed": (
                pipeline_result.refinement_report.issues_fixed
                if pipeline_result.refinement_report else []
            ),
            "latency_seconds": round(pipeline_result.total_latency_seconds, 2),
            "wall_time_seconds": round(wall_time, 2),
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "estimated_cost_usd": round(estimate_cost(total_input_tokens, total_output_tokens), 4),
        })

    _print_summary(results)
    with open("eval/results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("\nFull results written to eval/results.json")
    return results


def _print_summary(results):
    total = len(results)
    successes = sum(1 for r in results if r["success"])
    avg_retries = sum(r["total_repairs"] + r["total_regenerations"] for r in results) / total
    avg_latency = sum(r["latency_seconds"] for r in results) / total
    total_cost = sum(r["estimated_cost_usd"] for r in results)

    by_category = {}
    for r in results:
        cat = r["category"]
        by_category.setdefault(cat, {"total": 0, "success": 0})
        by_category[cat]["total"] += 1
        if r["success"]:
            by_category[cat]["success"] += 1

    failure_types = {}
    for r in results:
        if not r["success"] and r["failed_stage"]:
            failure_types[r["failed_stage"]] = failure_types.get(r["failed_stage"], 0) + 1

    print("\n" + "=" * 60)
    print("EVAL SUMMARY")
    print("=" * 60)
    print(f"Overall success rate: {successes}/{total} ({100*successes/total:.0f}%)")
    print(f"Avg repairs+regens per request: {avg_retries:.2f}")
    print(f"Avg latency per request: {avg_latency:.2f}s")
    print(f"Total estimated cost: ${total_cost:.4f}")
    print("\nBy category:")
    for cat, stats in by_category.items():
        print(f"  {cat:20s} {stats['success']}/{stats['total']}")
    print("\nFailure types:")
    for ftype, count in failure_types.items():
        print(f"  {ftype:30s} {count}")
    print("=" * 60)


if __name__ == "__main__":
    run_eval()
