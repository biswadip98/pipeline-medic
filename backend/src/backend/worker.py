"""A background thread that finishes interrupted executions (D39).

If the API stops while a fix PR's CI is being watched, nothing would ever write
the result. On start and then every 30 seconds this looks for executions still
`executing` or `fix_pr_opened` (CI pending) and hands each to the executor. The
executor takes a database lock per incident, so two workers (or a worker and the
request that started it) never handle the same one. Every status change goes
through the executor's own audited update, so the live stream sees it too.
"""

import logging
import threading
from collections.abc import Callable
from uuid import UUID

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL = 30.0


class ResumeWorker:
    def __init__(
        self,
        find: Callable[[], list[UUID]],
        handle: Callable[[UUID], None],
        interval_seconds: float = DEFAULT_INTERVAL,
    ) -> None:
        self._find = find
        self._handle = handle
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="resume", daemon=True)
        # A watch can last many minutes: it runs in its own thread, once per incident
        self._running: set[UUID] = set()
        self._guard = threading.Lock()
        self._children: list[threading.Thread] = []

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Ask it to stop and wait for the loop. Watches in progress are daemon threads."""
        self._stop.set()
        self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.is_set():  # the first pass is right at start
            self.tick()
            self._stop.wait(self._interval)

    def tick(self) -> None:
        try:
            for incident_id in self._find():
                self._spawn(incident_id)
        except Exception as error:  # noqa: BLE001 - the loop must survive a database blip
            logger.error(
                "looking for unfinished executions failed: %s", type(error).__name__
            )

    def _spawn(self, incident_id: UUID) -> None:
        with self._guard:
            if incident_id in self._running:
                return
            self._running.add(incident_id)
        child = threading.Thread(
            target=self._work, args=(incident_id,), name="resume-one", daemon=True
        )
        self._children.append(child)
        child.start()

    def _work(self, incident_id: UUID) -> None:
        try:
            self._handle(incident_id)
        finally:
            with self._guard:
                self._running.discard(incident_id)

    def join_children(self, timeout: float = 30.0) -> None:
        """For tests: wait for the watches that were started."""
        for child in list(self._children):
            child.join(timeout)
