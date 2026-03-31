from __future__ import annotations

import argparse
import asyncio
import random
import signal
import time

from .jsonlog import EventLogger


class BackendServer:
    def __init__(
        self,
        name: str,
        host: str,
        port: int,
        response_delay: float = 0.0,
        response_jitter: float = 0.0,
        read_timeout: float = 5.0,
        log_path: str | None = None,
    ) -> None:
        self.name = name
        self.host = host
        self.port = port
        self.response_delay = response_delay
        self.response_jitter = response_jitter
        self.read_timeout = read_timeout
        self.logger = EventLogger(log_path)
        self.server: asyncio.AbstractServer | None = None
        self._active_connections = 0

    async def serve(self) -> None:
        self.server = await asyncio.start_server(self.handle_client, self.host, self.port)
        self.logger.emit(
            "backend_started",
            backend=self.name,
            host=self.host,
            port=self.port,
            response_delay=self.response_delay,
        )
        async with self.server:
            await self.server.serve_forever()

    async def handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        peer = writer.get_extra_info("peername")
        started = time.time()
        self._active_connections += 1
        self.logger.emit(
            "connection_opened",
            backend=self.name,
            peer=str(peer),
            active_connections=self._active_connections,
        )
        try:
            try:
                payload = await asyncio.wait_for(reader.readline(), timeout=self.read_timeout)
            except asyncio.TimeoutError:
                payload = b""

            if self.response_delay:
                jitter = random.uniform(0.0, self.response_jitter)
                await asyncio.sleep(self.response_delay + jitter)

            if payload:
                message = payload.decode("utf-8", errors="replace").strip()
                response = f"{self.name},{time.time():.6f},{message}\n"
                writer.write(response.encode("utf-8"))
                await writer.drain()
                self.logger.emit(
                    "request_served",
                    backend=self.name,
                    request=message,
                    duration_s=time.time() - started,
                )
        except Exception as exc:  # pragma: no cover - defensive runtime logging
            self.logger.emit(
                "backend_error",
                backend=self.name,
                error=type(exc).__name__,
                detail=str(exc),
            )
        finally:
            self._active_connections = max(0, self._active_connections - 1)
            writer.close()
            await writer.wait_closed()
            self.logger.emit(
                "connection_closed",
                backend=self.name,
                peer=str(peer),
                active_connections=self._active_connections,
                duration_s=time.time() - started,
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backend TCP server for the L4 load balancer demo.")
    parser.add_argument("--name", required=True)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--response-delay", type=float, default=0.0)
    parser.add_argument("--response-jitter", type=float, default=0.0)
    parser.add_argument("--read-timeout", type=float, default=5.0)
    parser.add_argument("--log-path")
    return parser.parse_args()


async def _main_async(args: argparse.Namespace) -> None:
    server = BackendServer(
        name=args.name,
        host=args.host,
        port=args.port,
        response_delay=args.response_delay,
        response_jitter=args.response_jitter,
        read_timeout=args.read_timeout,
        log_path=args.log_path,
    )

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def stop() -> None:
        stop_event.set()
        if server.server is not None:
            server.server.close()

    for signame in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signame, stop)

    serve_task = asyncio.create_task(server.serve())
    await stop_event.wait()
    if server.server is not None:
        await server.server.wait_closed()
    if not serve_task.done():
        serve_task.cancel()
    try:
        await serve_task
    except asyncio.CancelledError:
        pass


def main() -> None:
    args = parse_args()
    try:
        asyncio.run(_main_async(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
