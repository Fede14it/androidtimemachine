import logging
import os
import signal
import threading

from atm.config import get_settings
from atm.engine.restic import restic_available
from atm.worker import scheduler
from atm.worker.handlers import FAILURE_HOOKS, HANDLERS
from atm.worker.queue import claim, execute, recover_stale

log = logging.getLogger("atm.worker")


def _work(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            job = claim()
        except Exception:
            log.exception("cannot read the queue")
            stop.wait(5)
            continue
        if job is None:
            stop.wait(1)
        else:
            execute(job, HANDLERS, FAILURE_HOOKS)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    if not restic_available(settings.restic_binary):
        raise SystemExit(f"restic not found: {settings.restic_binary}")
    for folder in (settings.repositories_dir, settings.staging, settings.cache):
        folder.mkdir(parents=True, exist_ok=True)

    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    threads = [
        threading.Thread(target=_work, args=(stop,), name=f"worker-{index}")
        for index in range(int(os.environ.get("ATM_WORKER_CONCURRENCY", "2")))
    ]
    threads.append(threading.Thread(target=scheduler.run_forever, args=(stop,), name="scheduler"))
    for thread in threads:
        thread.start()
    log.info("worker ready")
    while not stop.wait(30):
        try:
            recover_stale(FAILURE_HOOKS)
        except Exception:
            log.exception("cannot recover stale jobs")
    log.info("stopping: waiting for running jobs")
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
