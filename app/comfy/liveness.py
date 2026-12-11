"""Whether ComfyUI is there, judged over several checks: one slow or failed request doesn't make it offline."""
import time
from collections.abc import Callable
from contextlib import contextmanager

# A running ComfyUI is called offline after this many connection failures in a row, spread over at least this long...
OFFLINE_FAILURES = 3
OFFLINE_SECONDS = 15.0
# ...or sooner when nothing listens at the address (refused, or no connection to this machine), which can't be slowness.
REFUSED_FAILURES = 2
REFUSED_SECONDS = 2.0
SOCKET_ALIVE_SECONDS = 60.0     # a websocket that said something this recently proves ComfyUI is working


class Liveness:
    """`offline` and `busy` follow what the client reports. Until ComfyUI has answered once there is nothing to protect:
    the first failure then says offline."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self.seen = False         # it has answered at least once
        self.offline = False
        self.busy = False         # it is there but was too slow to answer the last request
        self._sockets = 0         # websockets being followed right now
        self._heard = 0.0         # when one of them last said something
        self._forget_failures()

    def _forget_failures(self):
        self._failures = self._refusals = 0
        self._failed_since = self._refused_since = 0.0

    @property
    def failing(self) -> bool:
        """Connections have been failing, but not for long enough to call it offline."""
        return self._failures > 0 and not self.offline

    def ok(self):
        """Any answer: an HTTP response, a websocket message."""
        self.seen, self.offline, self.busy = True, False, False
        self._forget_failures()

    def slow(self):
        """The connection was accepted but the answer didn't come in time: ComfyUI is there, and busy."""
        self.ok()
        self.busy = True

    def waiting(self):
        """An answer is taking long. Not proof of life (the connection may still be failing), so failures stay counted."""
        if not self.offline and not self._failures:
            self.busy = True

    def heard(self):
        self._heard = self._clock()
        self.ok()

    @contextmanager
    def following(self):
        """Around the reading of a websocket: while it keeps talking, only a refused connection counts against ComfyUI."""
        self._sockets += 1
        try:
            yield
        finally:
            self._sockets -= 1

    def failed(self, nothing_listens: bool, refused: bool = False):
        """A connection could not be made or broke. `nothing_listens`: the failure that a closed ComfyUI gives."""
        now = self._clock()
        if not refused and self._sockets and now - self._heard < SOCKET_ALIVE_SECONDS:
            self.busy = True
            self._forget_failures()
            return
        if not self._failures:
            self._failed_since = now
        self._failures += 1
        if nothing_listens:
            if not self._refusals:
                self._refused_since = now
            self._refusals += 1
        else:
            self._refusals = 0
        if (not self.seen
                or (self._refusals >= REFUSED_FAILURES and now - self._refused_since >= REFUSED_SECONDS)
                or (self._failures >= OFFLINE_FAILURES and now - self._failed_since >= OFFLINE_SECONDS)):
            self.offline, self.busy = True, False
