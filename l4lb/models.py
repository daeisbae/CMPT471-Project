from __future__ import annotations

import time
from dataclasses import dataclass, replace
from threading import Lock
from typing import Iterable


@dataclass
class Backend:
    name: str
    host: str
    port: int
    healthy: bool = True
    active_connections: int = 0
    last_failure_at: float | None = None
    last_failure_reason: str | None = None
    last_recovery_at: float | None = None
    index: int = 0

    @property
    def address(self) -> tuple[str, int]:
        return (self.host, self.port)


class BackendPool:
    """Track backend state and select backends for new TCP flows."""

    def __init__(self, backends: Iterable[Backend]) -> None:
        self._backends = [replace(backend, index=index) for index, backend in enumerate(backends)]
        self._round_robin_cursor = 0
        self._lock = Lock()

    def snapshot(self) -> list[Backend]:
        with self._lock:
            return [replace(backend) for backend in self._backends]

    def get_backend(self, name: str) -> Backend:
        with self._lock:
            return replace(self._find_backend(name))

    def acquire(self, policy: str) -> Backend | None:
        with self._lock:
            healthy = [backend for backend in self._backends if backend.healthy]
            if not healthy:
                return None

            if policy == "least_connections":
                selected = min(
                    healthy,
                    key=lambda backend: (backend.active_connections, backend.index),
                )
            elif policy == "round_robin":
                selected = self._select_round_robin()
            else:
                raise ValueError(f"Unsupported policy: {policy}")

            selected.active_connections += 1
            return replace(selected)

    def release(self, name: str) -> None:
        with self._lock:
            backend = self._find_backend(name)
            backend.active_connections = max(0, backend.active_connections - 1)

    def mark_unhealthy(self, name: str, reason: str, when: float | None = None) -> bool:
        with self._lock:
            backend = self._find_backend(name)
            changed = backend.healthy
            backend.healthy = False
            backend.last_failure_reason = reason
            backend.last_failure_at = when if when is not None else time.time()
            return changed

    def mark_healthy(self, name: str, when: float | None = None) -> bool:
        with self._lock:
            backend = self._find_backend(name)
            changed = not backend.healthy
            backend.healthy = True
            backend.last_failure_reason = None
            backend.last_recovery_at = when if when is not None else time.time()
            return changed

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {backend.name: backend.active_connections for backend in self._backends}

    def healthy_names(self) -> list[str]:
        with self._lock:
            return [backend.name for backend in self._backends if backend.healthy]

    def _select_round_robin(self) -> Backend:
        backend_count = len(self._backends)
        for offset in range(backend_count):
            index = (self._round_robin_cursor + offset) % backend_count
            backend = self._backends[index]
            if backend.healthy:
                self._round_robin_cursor = (index + 1) % backend_count
                return backend
        raise RuntimeError("Round robin selection failed without a healthy backend.")

    def _find_backend(self, name: str) -> Backend:
        for backend in self._backends:
            if backend.name == name:
                return backend
        raise KeyError(f"Unknown backend: {name}")

