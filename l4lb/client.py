from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any


async def single_request(
    host: str,
    port: int,
    client_id: str,
    request_number: int,
    connect_timeout: float,
    response_timeout: float,
) -> dict[str, Any]:
    started = time.time()
    backend = None
    success = False
    error = None
    response_text = ""
    writer: asyncio.StreamWriter | None = None

    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=connect_timeout,
        )
        payload = f"{client_id}:{request_number}:{started:.6f}\n"
        writer.write(payload.encode("utf-8"))
        await writer.drain()
        response = await asyncio.wait_for(reader.readline(), timeout=response_timeout)
        if not response:
            raise ConnectionError("empty response")
        response_text = response.decode("utf-8", errors="replace").strip()
        backend = response_text.split(",", 1)[0]
        success = True
    except Exception as exc:
        error = f"{type(exc).__name__}:{exc}"
    finally:
        if writer is not None:
            writer.close()
            await writer.wait_closed()

    finished = time.time()
    return {
        "client_id": client_id,
        "request_number": request_number,
        "started_at": started,
        "finished_at": finished,
        "latency_ms": (finished - started) * 1000.0,
        "success": success,
        "backend": backend,
        "response": response_text,
        "error": error,
    }


async def run_load(
    host: str,
    port: int,
    client_id: str,
    requests: int,
    concurrency: int,
    connect_timeout: float,
    response_timeout: float,
) -> list[dict[str, Any]]:
    semaphore = asyncio.Semaphore(concurrency)
    results: list[dict[str, Any]] = []

    async def run_request(request_number: int) -> None:
        async with semaphore:
            result = await single_request(
                host=host,
                port=port,
                client_id=client_id,
                request_number=request_number,
                connect_timeout=connect_timeout,
                response_timeout=response_timeout,
            )
            results.append(result)

    tasks = [asyncio.create_task(run_request(i)) for i in range(requests)]
    await asyncio.gather(*tasks)
    return sorted(results, key=lambda row: row["request_number"])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="TCP client used for load-balancer measurements.")
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--connect-timeout", type=float, default=1.0)
    parser.add_argument("--response-timeout", type=float, default=5.0)
    parser.add_argument("--output-path", required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    results = asyncio.run(
        run_load(
            host=args.host,
            port=args.port,
            client_id=args.client_id,
            requests=args.requests,
            concurrency=args.concurrency,
            connect_timeout=args.connect_timeout,
            response_timeout=args.response_timeout,
        )
    )
    output_path = Path(args.output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for result in results:
            handle.write(json.dumps(result, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
