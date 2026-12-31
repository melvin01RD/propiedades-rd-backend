"""
Bloqueo temporal por cuenta tras varias contraseñas incorrectas.

Complementa el límite por IP: quien reparte los intentos entre muchas IPs sigue
frenado, porque aquí se cuenta por correo. En memoria, igual que la blacklist
de tokens; ambos pasan a Redis en el próximo sprint.
"""

import time


class LoginGuard:
    MAX_FAILURES = 10
    WINDOW_SECONDS = 300
    _MAX_TRACKED = 10_000

    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}

    def _recent(self, email: str) -> list[float]:
        limit = time.monotonic() - self.WINDOW_SECONDS
        return [t for t in self._failures.get(email, []) if t > limit]

    def retry_after(self, email: str) -> int:
        """Segundos que faltan para poder intentar de nuevo; 0 si no está bloqueado."""
        recent = self._recent(email)
        if len(recent) < self.MAX_FAILURES:
            return 0
        return max(1, int(recent[0] + self.WINDOW_SECONDS - time.monotonic()) + 1)

    def record_failure(self, email: str) -> None:
        if len(self._failures) >= self._MAX_TRACKED:
            self._failures = {e: r for e in self._failures if (r := self._recent(e))}
        self._failures[email] = [*self._recent(email), time.monotonic()]

    def reset(self, email: str) -> None:
        self._failures.pop(email, None)

    def clear(self) -> None:
        self._failures.clear()


login_guard = LoginGuard()
