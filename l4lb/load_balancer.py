from __future__ import annotations

import argparse
import asyncio
import signal
from typing import Iterable

from .jsonlog import EventLogger
from .models import Backend, BackendPool


def parse_backend(value: str) -> Backend:
    name, host, port_text = [item.strip() for item in value.split(",", 2)]
    return Backend(name=name, host=host, port=int(port_text))


class LoadBalancer:
    def __init__(
        self,
        listen_host: str,
        listen_port: int,
        backends: Iterable[Backend],
        policy: str,
        connect_timeout: float = 1.0,
        stream_timeout: float = 3.0,
        health_interval: float = 1.0,
        health_timeout: float = 0.5,
        log_path: str | None = None,
    ) -> None:
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.policy = policy
        self.connect_timeout = connect_timeout
        self.stream_timeout = stream_timeout
        self.health_interval = health_interval
        self.health_timeout = health_timeout
        self.pool = BackendPool(backends)
        self.logger = EventLogger(log_path)
        self.server: asyncio.AbstractServer | None = None
        self._health_task: asyncio.Task[None] | None = None

    async def serve(self) -> None:
        self.server = await asyncio.start_server(self.handle_client, self.listen_host, self.listen_port)
        self.logger.emit(
            "load_balancer_started",
            listen_host=self.listen_host,
            listen_port=self.listen_port,
            policy=self.policy,
            healthy_backends=self.pool.healthy_names(),
        )
        self._health_task = asyncio.create_task(self.health_loop())
        async with self.server:
            await self.server.serve_forever()

    async def shutdown(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
        if self._health_task is not None:
            self._health_task.cancel()
            try:
                await self._health_task
            except asyncio.CancelledError:
                pass

    async def health_loop(self) -> None:
        while True:
            for backend in self.pool.snapshot():
                healthy = await self._probe_backend(backend)
                if healthy:
                    if self.pool.mark_healthy(backend.name):
                        self.logger.emit("backend_recovered", backend=backend.name)
                else:
                    if self.pool.mark_unhealthy(backend.name, "active_health_check"):
                        self.logger.emit(
                            "backend_unhealthy",
                            backend=backend.name,
                            reason="active_health_check",
                        )
            await asyncio.sleep(self.health_interval)

    async def _probe_backend(self, backend: Backend) -> bool:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(backend.host, backend.port),
                timeout=self.health_timeout,
            )
        except (asyncio.TimeoutError, ConnectionError, OSError):
            return False
        writer.close()
        await writer.wait_closed()
        return True

    async def handle_client(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        client = str(client_writer.get_extra_info("peername"))
        backend = self.pool.acquire(self.policy)
        if backend is None:
            self.logger.emit("no_backend_available", client=client)
            client_writer.close()
            await client_writer.wait_closed()
            return

        self.logger.emit(
            "backend_selected",
            client=client,
            backend=backend.name,
            policy=self.policy,
            active_connections=backend.active_connections,
        )

        backend_reader: asyncio.StreamReader | None = None
        backend_writer: asyncio.StreamWriter | None = None
        backend_failure_reason: str | None = None

        try:
            try:
                backend_reader, backend_writer = await asyncio.wait_for(
                    asyncio.open_connection(backend.host, backend.port),
                    timeout=self.connect_timeout,
                )
            except (asyncio.TimeoutError, ConnectionError, OSError) as exc:
                backend_failure_reason = f"connect_failed:{type(exc).__name__}"
                self._mark_backend_unhealthy(backend.name, backend_failure_reason)
                client_writer.close()
                await client_writer.wait_closed()
                return

            inbound_task = asyncio.create_task(self._pipe_client_to_backend(client_reader, backend_writer))
            outbound_task = asyncio.create_task(self._pipe_backend_to_client(backend_reader, client_writer))
            inbound_result, outbound_result = await asyncio.gather(inbound_task, outbound_task)
            backend_failure_reason = inbound_result or outbound_result
            if backend_failure_reason:
                self._mark_backend_unhealthy(backend.name, backend_failure_reason)
        finally:
            if backend_writer is not None:
                backend_writer.close()
                await backend_writer.wait_closed()
            client_writer.close()
            await client_writer.wait_closed()
            self.pool.release(backend.name)
            self.logger.emit(
                "connection_finished",
                client=client,
                backend=backend.name,
                active_connections=self.pool.get_backend(backend.name).active_connections,
                backend_failure_reason=backend_failure_reason,
            )

    async def _pipe_client_to_backend(
        self,
        client_reader: asyncio.StreamReader,
        backend_writer: asyncio.StreamWriter,
    ) -> str | None:
        while True:
            data = await client_reader.read(65536)
            if not data:
                self._safe_write_eof(backend_writer)
                return None
            try:
                backend_writer.write(data)
                await backend_writer.drain()
            except (BrokenPipeError, ConnectionResetError, OSError) as exc:
                return f"backend_write_failed:{type(exc).__name__}"

    async def _pipe_backend_to_client(
        self,
        backend_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> str | None:
        while True:
            try:
                data = await asyncio.wait_for(
                    backend_reader.read(65536),
                    timeout=self.stream_timeout,
                )
            except asyncio.TimeoutError:
                return "backend_stream_timeout"
            except (ConnectionResetError, OSError) as exc:
                return f"backend_read_failed:{type(exc).__name__}"

            if not data:
                self._safe_write_eof(client_writer)
                return None

            try:
                client_writer.write(data)
                await client_writer.drain()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return None

    def _mark_backend_unhealthy(self, backend_name: str, reason: str) -> None:
        if self.pool.mark_unhealthy(backend_name, reason):
            self.logger.emit("backend_unhealthy", backend=backend_name, reason=reason)

    @staticmethod
    def _safe_write_eof(writer: asyncio.StreamWriter) -> None:
        try:
            writer.write_eof()
        except (AttributeError, OSError):
            pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Adaptive Layer 4 TCP load balancer.")
    parser.add_argument("--listen-host", default="0.0.0.0")
    parser.add_argument("--listen-port", type=int, default=9000)
    parser.add_argument(
        "--policy",
        choices=["round_robin", "least_connections"],
        default="round_robin",
    )
    parser.add_argument("--backend", action="append", required=True, help="name,host,port")
    parser.add_argument("--connect-timeout", type=float, default=1.0)
    parser.add_argument("--stream-timeout", type=float, default=3.0)
    parser.add_argument("--health-interval", type=float, default=1.0)
    parser.add_argument("--health-timeout", type=float, default=0.5)
    parser.add_argument("--log-path")
    return parser.parse_args()


async def _main_async(args: argparse.Namespace) -> None:
    balancer = LoadBalancer(
        listen_host=args.listen_host,
        listen_port=args.listen_port,
        backends=[parse_backend(item) for item in args.backend],
        policy=args.policy,
        connect_timeout=args.connect_timeout,
        stream_timeout=args.stream_timeout,
        health_interval=args.health_interval,
        health_timeout=args.health_timeout,
        log_path=args.log_path,
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def stop() -> None:
        stop_event.set()
        if balancer.server is not None:
            balancer.server.close()

    for signame in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signame, stop)

    serve_task = asyncio.create_task(balancer.serve())
    await stop_event.wait()
    await balancer.shutdown()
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
