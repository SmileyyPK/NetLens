"""Running slow work (traceroute, DNS test) off the UI thread and getting the results back on it."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Signal


class Job(QObject):
    """job = Job(work); job.progress.connect(...); job.done.connect(...); job.start(arg...)

    `work` gets the arguments plus `report` (a function to call with progress values) and `cancel`
    (a threading.Event). Its return value arrives in `done`; an exception arrives as `failed(text)`."""

    progress = Signal(object)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, work: Callable[..., Any], parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.work = work
        self.cancel = threading.Event()
        self.thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self, *args) -> None:
        self.cancel = threading.Event()
        cancel = self.cancel

        def run() -> None:
            try:
                result = self.work(*args, report=self.progress.emit, cancel=cancel)
            except Exception as error:     # a job must never take the window down
                self.failed.emit(f"{error.__class__.__name__}: {error}")
                return
            self.done.emit(result)
        self.thread = threading.Thread(target=run, name="job", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.cancel.set()
