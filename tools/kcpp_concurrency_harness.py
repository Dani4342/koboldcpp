#!/usr/bin/env python3
"""Launch KoboldCPP, exercise concurrent slots, and emit machine-readable proof."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import subprocess
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import psutil


FIXED_MESSAGES = [
    {
        "role": "system",
        "content": "Emit only the requested repeated word. Never explain or conclude.",
    },
    {
        "role": "user",
        "content": "Output test repeatedly, separated by one space, until the token limit.",
    },
]


def load_profile(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"{path} contains a UTF-8 BOM")
    return json.loads(raw.decode("utf-8"))


async def wait_ready(base_url: str, process: subprocess.Popen, timeout: float) -> str:
    deadline = time.monotonic() + timeout
    error = "not started"
    async with httpx.AsyncClient() as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"KoboldCPP exited with code {process.returncode}")
            try:
                response = await client.get(f"{base_url}/api/v1/model", timeout=3)
                response.raise_for_status()
                model = str(response.json().get("result", ""))
                if model and model != "inactive":
                    return model
                error = f"inactive model: {model!r}"
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            await asyncio.sleep(1)
    raise TimeoutError(f"KoboldCPP not ready after {timeout:g}s: {error}")


async def run_worker(
    client: httpx.AsyncClient,
    *,
    base_url: str,
    model: str,
    worker_id: int,
    max_tokens: int,
    abort_after_chunks: int | None,
    stop: list[str] | None,
) -> dict[str, Any]:
    started_wall = datetime.now().astimezone().isoformat()
    started = time.perf_counter()
    first_token: float | None = None
    chunks = 0
    text = ""
    usage: dict[str, Any] = {}
    finish_reason: str | None = None
    error: str | None = None
    aborted = False
    payload: dict[str, Any] = {
        "model": model,
        "messages": FIXED_MESSAGES
        + [{"role": "user", "content": f" Worker marker {worker_id}."}],
        "temperature": 0,
        "seed": 10_000 + worker_id,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
        "cache_prompt": False,
    }
    if stop:
        payload["stop"] = stop
    try:
        async with client.stream(
            "POST",
            f"{base_url}/v1/chat/completions",
            json=payload,
            timeout=None,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data == "[DONE]":
                    break
                event = json.loads(data)
                if event.get("usage"):
                    usage = event["usage"]
                for choice in event.get("choices", []):
                    delta = choice.get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        if first_token is None:
                            first_token = time.perf_counter()
                        chunks += 1
                        text += piece
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                if abort_after_chunks is not None and chunks >= abort_after_chunks:
                    aborted = True
                    break
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    ended = time.perf_counter()
    return {
        "worker_id": worker_id,
        "requested_tokens": max_tokens,
        "started_at": started_wall,
        "start_offset_seconds": started,
        "elapsed_seconds": ended - started,
        "ttft_seconds": None if first_token is None else first_token - started,
        "stream_chunks": chunks,
        "text_bytes": len(text.encode("utf-8")),
        "prompt_tokens": int(usage.get("prompt_tokens", 0)),
        "completion_tokens": int(usage.get("completion_tokens", chunks)),
        "finish_reason": finish_reason,
        "aborted": aborted,
        "error": error,
    }


async def sample_memory(process: subprocess.Popen, stop: asyncio.Event) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    root = psutil.Process(process.pid)
    while not stop.is_set() and process.poll() is None:
        rss = vms = uss = 0
        processes = [root]
        with suppress(psutil.Error):
            processes.extend(root.children(recursive=True))
        for item in processes:
            with suppress(psutil.Error):
                info = item.memory_full_info()
                rss += info.rss
                vms += info.vms
                uss += getattr(info, "uss", 0)
        samples.append(
            {
                "offset_seconds": time.perf_counter(),
                "rss_bytes": rss,
                "commit_bytes": vms,
                "private_bytes": uss,
            }
        )
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=1)
    return samples


def parse_telemetry(log_path: Path) -> dict[str, Any]:
    text = log_path.read_text(encoding="utf-8", errors="replace")
    events = []
    for match in re.finditer(r"\[KCPP_BATCH\]\s*(\{[^\r\n]+\})", text):
        with suppress(json.JSONDecodeError):
            events.append(json.loads(match.group(1)))
    decode_events = [event for event in events if event.get("event") == "batch_decode"]
    mixed = [
        event
        for event in decode_events
        if len(set(event.get("slots", []))) >= 2
    ]
    allocations = [event for event in events if event.get("event") == "slot_allocate"]
    releases = [event for event in events if event.get("event") == "slot_release"]
    return {
        "event_count": len(events),
        "decode_iterations": len(decode_events),
        "mixed_slot_decode_iterations": len(mixed),
        "active_workers_peak": max(
            (int(event.get("active_workers", 0)) for event in events),
            default=0,
        ),
        "slots_seen": sorted(
            {
                int(slot)
                for event in decode_events
                for slot in event.get("slots", [])
            }
        ),
        "request_ids_allocated": [event.get("request_id") for event in allocations],
        "request_ids_released": [event.get("request_id") for event in releases],
        "drafted_tokens": sum(int(event.get("drafted", 0)) for event in releases),
        "accepted_draft_tokens": sum(int(event.get("accepted", 0)) for event in releases),
        "rejected_draft_tokens": sum(int(event.get("rejected", 0)) for event in releases),
        "native_rejections": [
            event for event in events if event.get("event") == "native_submit_rejected"
        ],
        "full_gpu_offload_34_of_34": bool(
            re.search(r"offloaded\s+34/34\s+layers", text, re.IGNORECASE)
        ),
        "batch_fallback_seen": '"event":"batch_fallback"' in text,
    }


def terminate_tree(process: subprocess.Popen) -> None:
    with suppress(psutil.Error):
        root = psutil.Process(process.pid)
        children = root.children(recursive=True)
        for item in children:
            with suppress(psutil.Error):
                item.terminate()
        with suppress(psutil.Error):
            root.terminate()
        _, alive = psutil.wait_procs(children + [root], timeout=10)
        for item in alive:
            with suppress(psutil.Error):
                item.kill()


async def run(args: argparse.Namespace) -> dict[str, Any]:
    profile = load_profile(args.profile)
    configured_workers = int(profile.get("parallelrequests", 1))
    port = int(profile.get("port_param", profile.get("port", 5001)))
    base_url = f"http://127.0.0.1:{port}"
    args.results.mkdir(parents=True, exist_ok=True)
    log_path = args.results / "koboldcpp.log"
    log_file = log_path.open("wb")
    process = subprocess.Popen(
        [str(args.exe), "--config", str(args.profile)],
        cwd=args.exe.parent,
        stdin=subprocess.DEVNULL,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    started = time.perf_counter()
    stop_memory = asyncio.Event()
    memory_task = asyncio.create_task(sample_memory(process, stop_memory))
    workers: list[dict[str, Any]] = []
    try:
        model = await wait_ready(base_url, process, args.load_timeout)
        limits = httpx.Limits(
            max_connections=max(8, args.workers + 2),
            max_keepalive_connections=max(8, args.workers + 2),
        )
        timeout = httpx.Timeout(args.request_timeout)
        async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
            for wave in range(args.waves):
                wave_workers = await asyncio.gather(
                    *[
                        run_worker(
                            client,
                            base_url=base_url,
                            model=model,
                            worker_id=wave * args.workers + worker,
                            max_tokens=args.lengths[worker],
                            abort_after_chunks=(
                                args.abort_after_chunks
                                if wave == 0 and worker == args.abort_worker
                                else None
                            ),
                            stop=(
                                ["test test test"]
                                if wave == 0 and worker == args.stop_worker
                                else None
                            ),
                        )
                        for worker in range(args.workers)
                    ]
                )
                workers.extend(wave_workers)
        await asyncio.sleep(1)
    finally:
        stop_memory.set()
        memory_samples = await memory_task
        terminate_tree(process)
        log_file.close()

    wall_seconds = time.perf_counter() - started
    telemetry = parse_telemetry(log_path)
    expected_full = [
        worker
        for worker in workers
        if not worker["aborted"] and worker["worker_id"] % args.workers != args.stop_worker
    ]
    failures = []
    if configured_workers != args.workers:
        failures.append("configured_worker_count")
    if any(worker["error"] for worker in workers):
        failures.append("worker_error")
    if any(
        worker["completion_tokens"] != worker["requested_tokens"]
        for worker in expected_full
    ):
        failures.append("completion_token_count")
    if telemetry["active_workers_peak"] < args.workers:
        failures.append("active_worker_overlap")
    if telemetry["mixed_slot_decode_iterations"] == 0:
        failures.append("mixed_slot_decode")
    if telemetry["native_rejections"] or telemetry["batch_fallback_seen"]:
        failures.append("batch_fallback")
    if not telemetry["full_gpu_offload_34_of_34"]:
        failures.append("gpu_offload")
    total_tokens = sum(worker["completion_tokens"] for worker in workers)
    elapsed = [worker["elapsed_seconds"] for worker in expected_full]
    ttft = [
        worker["ttft_seconds"]
        for worker in workers
        if worker["ttft_seconds"] is not None
    ]
    result = {
        "schema_version": 1,
        "created_at": datetime.now().astimezone().isoformat(),
        "executable": str(args.exe.resolve()),
        "profile": str(args.profile.resolve()),
        "configured_workers": configured_workers,
        "requested_workers": args.workers,
        "waves": args.waves,
        "wall_seconds": wall_seconds,
        "total_completion_tokens": total_tokens,
        "aggregate_tokens_per_second": total_tokens / wall_seconds,
        "latency_p50_seconds": statistics.median(elapsed) if elapsed else None,
        "latency_p95_seconds": (
            sorted(elapsed)[max(0, int(len(elapsed) * 0.95) - 1)] if elapsed else None
        ),
        "ttft_p50_seconds": statistics.median(ttft) if ttft else None,
        "ttft_p95_seconds": (
            sorted(ttft)[max(0, int(len(ttft) * 0.95) - 1)] if ttft else None
        ),
        "memory_peak": {
            field: max((sample[field] for sample in memory_samples), default=0)
            for field in ("rss_bytes", "commit_bytes", "private_bytes")
        },
        "workers": workers,
        "telemetry": telemetry,
        "passed": not failures,
        "failure_reasons": failures,
        "log": str(log_path.resolve()),
    }
    (args.results / "results.json").write_bytes(
        json.dumps(result, indent=2, ensure_ascii=False).encode("utf-8")
    )
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--tokens", type=int, default=256)
    parser.add_argument("--lengths", type=int, nargs="+")
    parser.add_argument("--waves", type=int, default=1)
    parser.add_argument("--abort-worker", type=int, default=-1)
    parser.add_argument("--abort-after-chunks", type=int, default=8)
    parser.add_argument("--stop-worker", type=int, default=-1)
    parser.add_argument("--load-timeout", type=float, default=600)
    parser.add_argument("--request-timeout", type=float, default=2400)
    args = parser.parse_args()
    if args.lengths is None:
        args.lengths = [args.tokens] * args.workers
    if len(args.lengths) != args.workers:
        parser.error("--lengths must contain exactly --workers values")
    return args


def main() -> int:
    args = parse_args()
    result = asyncio.run(run(args))
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
