"""Rate limits while several jobs of a plan are planned at once.

The plan runner makes one Throttle per parallel run and makes it current (`active`); every task started inside inherits it, and
LlmClient sends each call to a hosted model through it (`send`). It lets at most `limit` calls be on their way. A rate-limit answer
halves the limit (never below 1) for the rest of that run, everything waits a while, and the refused call is sent again.
With no Throttle current - one job at a time - a call is sent once, as it always was."""
import asyncio
import logging
import random
from contextlib import contextmanager
from contextvars import ContextVar

from app.llm.errors import LlmError

log = logging.getLogger("planning")
RETRIES = 4             # times one call is sent again after a rate-limit answer
FIRST_WAIT = 2.0        # seconds, doubled for every further answer to the same call, when the provider names no time
LONGEST_WAIT = 60.0     # a provider that asks for longer than this is out of allowance, not briefly busy
JITTER = 1.0            # up to this many seconds more, so the calls don't all come back at the same moment

_current: ContextVar["Throttle | None"] = ContextVar("llm_throttle", default=None)


class Throttle:
    def __init__(self, limit: int, lowered=None):
        """`lowered(limit)` is called each time the limit is halved."""
        self.limit = limit
        self._lowered = lowered
        self._calls = 0
        self._freed = asyncio.Event()       # replaced each time a call ends
        self._halvings = 0
        self._resume_at = 0.0
        self._said = False

    @contextmanager
    def active(self):
        token = _current.set(self)
        try:
            yield self
        finally:
            _current.reset(token)

    async def run(self, make):
        """`await make()`, one of at most `limit` at a time, again after a rate-limit answer."""
        for attempt in range(1, RETRIES + 2):
            await self._turn()
            halvings = self._halvings
            self._calls += 1
            try:
                return await make()
            except LlmError as e:
                if not e.rate_limited:
                    raise
                if halvings == self._halvings:      # several calls refused together lower the limit once
                    self._lower()
                wait = e.retry_after if e.retry_after is not None else FIRST_WAIT * 2 ** (attempt - 1)
                if attempt > RETRIES or wait > LONGEST_WAIT:
                    raise
                self._resume_at = max(self._resume_at, asyncio.get_running_loop().time() + wait)
            finally:
                self._calls -= 1
                self._freed.set()
                self._freed = asyncio.Event()

    async def _turn(self):
        loop = asyncio.get_running_loop()
        while True:
            if (wait := self._resume_at - loop.time()) > 0:
                await asyncio.sleep(wait + random.uniform(0, JITTER))
            elif self._calls >= self.limit:
                await self._freed.wait()
            else:
                return

    def _lower(self):
        self._halvings += 1
        self.limit = max(1, self.limit // 2)
        if not self._said:
            self._said = True
            log.warning("the language model provider answered with a rate limit; waiting, and planning fewer jobs at once for the rest of this plan")
        if self._lowered:
            self._lowered(self.limit)


async def send(make):
    """`await make()` through the current Throttle, if a parallel run made one."""
    throttle = _current.get()
    return await (make() if throttle is None else throttle.run(make))
