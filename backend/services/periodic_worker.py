"""A background thread that runs a function on a fixed interval.

This is the timing *mechanism* shared by the batch-writer flush and the recency
decay. It owns the thread and the start/stop lifecycle; *what* runs on each tick
is passed in as `task`, so the worker carries no business logic of its own -- the
flush and decay responsibilities stay in their own classes (one shared mechanism,
separate responsibilities).
"""

import threading


class PeriodicWorker:
    def __init__(self, interval_seconds: float, task, name: str):
        self._interval_seconds = interval_seconds
        self._task = task  # a zero-argument callable, run once per interval
        self._name = name
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join()

    def _run(self) -> None:
        # Event.wait sleeps up to the interval and returns False on timeout (run
        # the task) or True the instant stop() is called, so shutdown is prompt
        # and there is no busy-loop.
        while not self._stop_event.wait(self._interval_seconds):
            self._task()
