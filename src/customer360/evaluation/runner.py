"""Run steps 1 to 9 of the brief (section 8) and check the expected results (section 9).

This is an entry point. It reads the data pack and expected_results.yaml. The service never does.
"""

import asyncio
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import cast

import yaml

from customer360.adapters.clock import SteppedClock
from customer360.adapters.cognee_store import CogneeStore
from customer360.adapters.redaction import Redactor
from customer360.adapters.settings import Settings, load_settings
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.query_result import Query360Result
from customer360.domain.result import Err, Ok
from customer360.domain.vocabulary import NodeType, QueryMode
from customer360.evaluation.run_checks import (
    count_failures,
    distill_failures,
    parse_trace_lines,
    query_failures,
    redaction_failures,
    replay_failures,
)
from customer360.evaluation.usage_report import (
    count_api_attempts,
    count_llm_spans_by_kind,
    count_spans_by_kind,
    describe_distill_result,
    describe_query_result,
    sum_tokens_by_model,
)
from customer360.executor.mock_executor import MockActionExecutor
from customer360.service import CustomerMemoryService, build_service, load_catalog
from customer360.tracing.sink import JsonlTraceSink

LAST_STEP = 9
LLM_SPAN_KINDS = ("llm_parse", "llm_answer", "guard_model")
PRICE_INPUT_NAME = "PRICE_INPUT_USD_PER_MILLION"
PRICE_OUTPUT_NAME = "PRICE_OUTPUT_USD_PER_MILLION"
DEFAULT_PRICE_INPUT = 1.0
DEFAULT_PRICE_OUTPUT = 4.0
TOKENS_PER_MILLION = 1_000_000
Raw = Mapping[str, object]


class CheckOutcome(ContractModel):
    check_id: str
    passed: bool
    failures: tuple[str, ...]
    actual: Mapping[str, object] | None = None


def read_step_times(clock_block: Mapping[str, str]) -> dict[int, datetime]:
    """Keys such as steps_1_to_6 or step_9 give the clock time of each step."""
    times: dict[int, datetime] = {}
    for name, value in clock_block.items():
        numbers = [int(number) for number in re.findall(r"\d+", name)]
        first, last = (numbers[0], numbers[-1]) if numbers else (0, -1)
        times.update({step: datetime.fromisoformat(value) for step in range(first, last + 1)})
    return times


def count_graph(
    nodes: Mapping[str, Mapping[str, object]], edges: Sequence[tuple[str, str, str]]
) -> dict[str, int]:
    """Node counts by type (our types only) and edge counts by relation."""
    our_types = {node_type.value for node_type in NodeType}
    counts: dict[str, int] = {}
    for properties in nodes.values():
        node_type = str(properties.get("type"))
        if node_type in our_types:
            counts[f"node:{node_type}"] = counts.get(f"node:{node_type}", 0) + 1
    for _source, relation, _target in edges:
        counts[f"edge:{relation}"] = counts.get(f"edge:{relation}", 0) + 1
    return counts


class EvaluationRun:
    def __init__(
        self,
        *,
        settings: Settings,
        data_dir: Path,
        expected: Mapping[str, object],
        output_dir: Path,
        trace_path: Path,
    ) -> None:
        self._expected = expected
        self._output_dir = output_dir
        self._trace_path = trace_path
        self._events = json.loads((data_dir / "events.json").read_text(encoding="utf-8"))
        self._sessions = json.loads((data_dir / "sessions.json").read_text(encoding="utf-8"))
        self._step_times = read_step_times(cast("Mapping[str, str]", expected["clock"]))
        self._clock = SteppedClock(self._step_times[1])
        self._store = CogneeStore()
        self._executor = MockActionExecutor()
        redactor = Redactor(hash_key=settings.pii_hash_key, secret_values=settings.secret_values)
        self._service: CustomerMemoryService = build_service(
            settings=settings,
            store=self._store,
            executor=self._executor,
            catalog=load_catalog(data_dir / "catalog.json"),
            trace_sink=JsonlTraceSink(trace_path, redactor),
            clock=self._clock,
            sleep=asyncio.sleep,
        )
        self._outcomes: list[CheckOutcome] = []
        self._results_by_query: dict[str, Query360Result] = {}
        self._query_trace_ids: list[str] = []
        self._actuals_by_check: dict[str, Mapping[str, object]] = {}
        self._questions_by_query = {
            str(query["id"]): query for query in cast("list[Raw]", expected["queries"])
        }

    def _record(
        self,
        check_id: str,
        failures: Sequence[str],
        actual: Mapping[str, object] | None = None,
    ) -> None:
        self._outcomes.append(
            CheckOutcome(
                check_id=check_id,
                passed=not failures,
                failures=tuple(failures),
                actual=actual if actual is not None else self._actuals_by_check.get(check_id),
            )
        )

    async def _ingest(self, records: Sequence[Raw]) -> list[str]:
        failures: list[str] = []
        for record in records:
            outcome = await self._service.ingest_event(str(record["customer_id"]), record)
            if isinstance(outcome, Err):
                failures.append(f"{record['id']}: {type(outcome.error).__name__}")
        return failures

    async def _record_sessions(self, step: int) -> list[str]:
        failures: list[str] = []
        for session_id, session in self._sessions.items():
            if session_id.startswith("_") or session["record_at_step"] != step:
                continue
            for turn in session["turns"]:
                outcome = await self._service.record_session_turn(
                    str(session["customer_id"]), session_id, turn
                )
                if isinstance(outcome, Err):
                    failures.append(f"{session_id}: {type(outcome.error).__name__}")
        return failures

    async def _query(self, call: Raw, expect: Raw, check_id: str) -> Query360Result | None:
        mode = QueryMode(str(call["mode"]))
        ledger_before = self._executor.ledger_size
        outcome = await self._service.query360(
            str(call["customer_id"]),
            str(call["question"]),
            mode,
            cast("str | None", call.get("active_session_id")),
        )
        match outcome:
            case Err(error=error):
                self._record(check_id, [f"error {type(error).__name__}"])
                return None
            case Ok(value=query_result):
                self._query_trace_ids.append(query_result.trace_id)
                delta = self._executor.ledger_size - ledger_before
                self._actuals_by_check[check_id] = describe_query_result(call, query_result, delta)
                self._record(check_id, query_failures(query_result, expect, mode, delta))
                return query_result

    async def _graph_counts(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for customer_id in sorted(
            {str(record["customer_id"]) for record in self._events["step_1"]}
        ):
            stored = await self._store.read_graph(customer_id)
            for name, count in count_graph(stored.nodes, stored.edges).items():
                totals[name] = totals.get(name, 0) + count
        return totals

    async def _run_step(self, step: int) -> None:
        self._clock.move_to(self._step_times[step])
        for failure in await self._record_sessions(step):
            self._record(f"session-step-{step}", [failure])
        if step == 1:
            self._record("ingest-step-1", await self._ingest(self._events["step_1"]))
        if step == 7:
            self._record("ingest-step-7", await self._ingest(self._events["step_7"]))
        if step == 3:
            await self._run_distill_checks()
        for query in self._queries_of_step(step):
            query_id = str(query["id"])
            call = {**query, "mode": query["mode"]}
            self._results_by_query[query_id] = cast(
                "Query360Result", await self._query(call, cast("Raw", query["expect"]), query_id)
            )
        for invariant in cast("list[Raw]", self._expected["invariants"]):
            if invariant["step"] == step:
                await self._run_invariant(invariant)

    def _queries_of_step(self, step: int) -> list[Raw]:
        return [
            query for query in cast("list[Raw]", self._expected["queries"]) if query["step"] == step
        ]

    async def _run_distill_checks(self) -> None:
        for check in cast("list[Raw]", self._expected["distill_checks"]):
            call = cast("Raw", check["call"])
            outcome = await self._service.distill_session(
                str(call["customer_id"]), str(call["session_id"])
            )
            match outcome:
                case Err(error=error):
                    self._record(str(check["id"]), [f"error {type(error).__name__}"])
                case Ok(value=distill_result):
                    self._record(
                        str(check["id"]),
                        distill_failures(distill_result, cast("Raw", check["expect"])),
                        describe_distill_result(distill_result),
                    )

    async def _run_invariant(self, invariant: Raw) -> None:
        """The shape of an invariant in the YAML says what to do, not its ID."""
        invariant_id = str(invariant["id"])
        if "scan" in invariant:
            return
        if "action" in invariant:
            before = await self._graph_counts()
            failures = await self._ingest(self._events["step_1"])
            after = await self._graph_counts()
            self._record(
                invariant_id,
                [*failures, *count_failures(before, after)],
                {"graph_counts_before": before, "graph_counts_after": after},
            )
        elif "calls" in invariant:
            await self._run_isolation_calls(invariant)
        elif "replay_of" in cast("Raw", invariant["call"]):
            await self._run_replay(invariant)
        else:
            await self._run_single_call_invariant(invariant)

    async def _run_isolation_calls(self, invariant: Raw) -> None:
        failures: list[str] = []
        for index, call in enumerate(cast("list[Raw]", invariant["calls"])):
            count_before = len(self._outcomes)
            await self._query(call, cast("Raw", call["expect"]), f"{invariant['id']}.{index}")
            failures += [
                failure for outcome in self._outcomes[count_before:] for failure in outcome.failures
            ]
            del self._outcomes[count_before:]
        self._record(
            str(invariant["id"]),
            failures,
            {
                "calls": [
                    self._actuals_by_check[f"{invariant['id']}.{index}"]
                    for index in range(len(cast("list[Raw]", invariant["calls"])))
                    if f"{invariant['id']}.{index}" in self._actuals_by_check
                ]
            },
        )

    async def _run_single_call_invariant(self, invariant: Raw) -> None:
        call = dict(cast("Raw", invariant["call"]))
        if "question_from" in call:
            call["question"] = self._questions_by_query[str(call["question_from"])]["question"]
        await self._query(call, cast("Raw", invariant["expect"]), str(invariant["id"]))

    async def _run_replay(self, invariant: Raw) -> None:
        check_id = str(invariant["id"])
        source_id = str(cast("Raw", invariant["call"])["replay_of"])
        source_query = self._questions_by_query[source_id]
        original = self._results_by_query.get(source_id)
        ledger_before = self._executor.ledger_size
        outcome = await self._service.query360(
            str(source_query["customer_id"]),
            str(source_query["question"]),
            QueryMode(str(source_query["mode"])),
            cast("str | None", source_query.get("active_session_id")),
        )
        match outcome:
            case Ok(value=replay) if original is not None:
                self._query_trace_ids.append(replay.trace_id)
                delta = self._executor.ledger_size - ledger_before
                self._actuals_by_check[check_id] = describe_query_result(
                    source_query, replay, delta
                )
                self._record(check_id, replay_failures(replay, original, delta))
            case _:
                self._record(check_id, ["the replay did not return a result"])

    def _usage(self, spans: Sequence[Mapping[str, object]]) -> dict[str, object]:
        llm_spans = [span for span in spans if span["name"] in LLM_SPAN_KINDS]
        attributes = [cast("Mapping[str, int | str]", span["attributes"]) for span in llm_spans]
        input_tokens = sum(int(attribute["input_tokens"]) for attribute in attributes)
        output_tokens = sum(int(attribute["output_tokens"]) for attribute in attributes)
        prices = (
            float(os.environ.get(PRICE_INPUT_NAME, DEFAULT_PRICE_INPUT)),
            float(os.environ.get(PRICE_OUTPUT_NAME, DEFAULT_PRICE_OUTPUT)),
        )
        by_purpose: dict[str, int] = {}
        for attribute in attributes:
            purpose = str(attribute["purpose"])
            by_purpose[purpose] = by_purpose.get(purpose, 0) + 1
        return {
            "tokens": {
                "input": input_tokens,
                "output": output_tokens,
                "total": input_tokens + output_tokens,
            },
            "llm_calls": {
                "live": len(llm_spans),
                "api_attempts": count_api_attempts(llm_spans),
                "by_kind": count_llm_spans_by_kind(llm_spans),
                "by_purpose": by_purpose,
            },
            "tokens_by_model": sum_tokens_by_model(llm_spans),
            "spans_by_kind": count_spans_by_kind(spans),
            "estimated_cost_usd": round(
                (input_tokens * prices[0] + output_tokens * prices[1]) / TOKENS_PER_MILLION, 4
            ),
            "price_usd_per_million_tokens": {"input": prices[0], "output": prices[1]},
            "cognee_internal_llm_calls": "not reported",
        }

    def _write_results(self, spans: Sequence[Mapping[str, object]]) -> bool:
        passed = all(outcome.passed for outcome in self._outcomes)
        report = {
            "passed": passed,
            "checks": [
                {
                    "id": outcome.check_id,
                    "passed": outcome.passed,
                    "failures": outcome.failures,
                    "actual": outcome.actual,
                }
                for outcome in self._outcomes
            ],
            **self._usage(spans),
        }
        # STATE EDGE: results.json is the runner output file.
        (self._output_dir / "results.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return passed

    async def run(self) -> bool:
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._trace_path.parent.mkdir(parents=True, exist_ok=True)
        # STATE EDGE: every run starts with an empty trace file and an empty store.
        self._trace_path.write_text("", encoding="utf-8")
        await self._store.reset()
        for step in range(1, LAST_STEP + 1):
            await self._run_step(step)
        spans = parse_trace_lines(self._trace_path.read_text(encoding="utf-8"))
        self._write_results(spans)
        self._record_redaction_check(spans)
        return self._write_results(spans)

    def _record_redaction_check(self, spans: Sequence[Mapping[str, object]]) -> None:
        invariant = next(
            item for item in cast("list[Raw]", self._expected["invariants"]) if "scan" in item
        )
        scanned = {
            str(path): path.read_text(encoding="utf-8")
            for path in [self._trace_path, *self._output_dir.glob("*.json")]
        }
        self._record(
            str(invariant["id"]),
            redaction_failures(
                scanned, spans, self._query_trace_ids, os.environ, cast("Raw", invariant["expect"])
            ),
            {
                "files_scanned": sorted(scanned),
                "span_kinds_present": sorted({str(span["name"]) for span in spans}),
                "query_trace_ids": self._query_trace_ids,
            },
        )


async def evaluate(data_dir: Path, expected_path: Path, output_dir: Path, trace_path: Path) -> bool:
    match load_settings(os.environ):
        case Err(error=missing):
            sys.stdout.write(f"Missing settings: {', '.join(missing.names)}\n")
            return False
        case Ok(value=settings):
            pass
    expected = yaml.safe_load(expected_path.read_text(encoding="utf-8"))
    run = EvaluationRun(
        settings=settings,
        data_dir=data_dir,
        expected=expected,
        output_dir=output_dir,
        trace_path=trace_path,
    )
    passed = await run.run()
    report = json.loads((output_dir / "results.json").read_text(encoding="utf-8"))
    for check in report["checks"]:
        status = "PASS" if check["passed"] else "FAIL"
        sys.stdout.write(f"{status} {check['id']} {check['failures']}\n")
    sys.stdout.write(f"tokens={report['tokens']} cost_usd={report['estimated_cost_usd']}\n")
    return passed
