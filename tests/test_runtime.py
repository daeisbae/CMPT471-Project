from __future__ import annotations

import asyncio
import socket
import unittest

from l4lb.backend_server import BackendServer
from l4lb.client import single_request
from l4lb.jsonlog import EventLogger
from l4lb.load_balancer import LoadBalancer
from l4lb.models import Backend


def get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def wait_for_port(host: str, port: int, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        try:
            reader, writer = await asyncio.open_connection(host, port)
        except OSError:
            if asyncio.get_running_loop().time() >= deadline:
                raise
            await asyncio.sleep(0.05)
            continue
        writer.close()
        await writer.wait_closed()
        return


class LoadBalancerRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.backend_handles: list[tuple[BackendServer, asyncio.Task[None]]] = []
        self.balancers: list[tuple[LoadBalancer, asyncio.Task[None]]] = []

    async def asyncTearDown(self) -> None:
        for balancer, task in reversed(self.balancers):
            await balancer.shutdown()
            if not task.done():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        for server, task in reversed(self.backend_handles):
            if server.server is not None:
                server.server.close()
                await server.server.wait_closed()
            if not task.done():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def start_backend(self, name: str, port: int, response_delay: float = 0.0) -> None:
        server = BackendServer(name=name, host="127.0.0.1", port=port, response_delay=response_delay)
        server.logger = EventLogger(stream=None)
        task = asyncio.create_task(server.serve())
        await wait_for_port("127.0.0.1", port)
        self.backend_handles.append((server, task))

    async def start_balancer(self, port: int, backends: list[Backend], policy: str) -> None:
        balancer = LoadBalancer(
            listen_host="127.0.0.1",
            listen_port=port,
            backends=backends,
            policy=policy,
            connect_timeout=0.2,
            stream_timeout=1.0,
            health_interval=0.1,
            health_timeout=0.1,
        )
        balancer.logger = EventLogger(stream=None)
        task = asyncio.create_task(balancer.serve())
        await wait_for_port("127.0.0.1", port)
        self.balancers.append((balancer, task))

    async def test_round_robin_routes_across_backends(self) -> None:
        s1_port = get_free_port()
        s2_port = get_free_port()
        lb_port = get_free_port()

        await self.start_backend("s1", s1_port)
        await self.start_backend("s2", s2_port)
        await self.start_balancer(
            lb_port,
            [
                Backend(name="s1", host="127.0.0.1", port=s1_port),
                Backend(name="s2", host="127.0.0.1", port=s2_port),
            ],
            "round_robin",
        )

        responses = []
        for request_number in range(4):
            result = await single_request("127.0.0.1", lb_port, "test-client", request_number, 0.5, 1.0)
            responses.append(result["backend"])

        self.assertEqual(set(responses), {"s1", "s2"})
        self.assertEqual(responses[0], responses[2])
        self.assertEqual(responses[1], responses[3])
        self.assertNotEqual(responses[0], responses[1])

    async def test_backend_recovers_after_health_check(self) -> None:
        s1_port = get_free_port()
        s2_port = get_free_port()
        lb_port = get_free_port()

        await self.start_backend("s1", s1_port)
        await self.start_balancer(
            lb_port,
            [
                Backend(name="s1", host="127.0.0.1", port=s1_port),
                Backend(name="s2", host="127.0.0.1", port=s2_port),
            ],
            "round_robin",
        )

        await asyncio.sleep(0.35)
        first_results = [
            await single_request("127.0.0.1", lb_port, "probe", request_number, 0.5, 1.0)
            for request_number in range(3)
        ]
        self.assertTrue(all(result["backend"] == "s1" for result in first_results))

        await self.start_backend("s2", s2_port)
        await asyncio.sleep(0.35)

        later_results = [
            await single_request("127.0.0.1", lb_port, "probe", request_number + 10, 0.5, 1.0)
            for request_number in range(6)
        ]
        self.assertIn("s2", [result["backend"] for result in later_results])


if __name__ == "__main__":
    unittest.main()
