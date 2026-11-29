"""Standalone job worker: ``python -m app.worker`` (optional; API processes also run in-process workers)."""
from __future__ import annotations

import logging
import time

from app.services import jobs


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    jobs.recover_stale()
    while True:
        if jobs.run_one() is None:
            time.sleep(5)


if __name__ == "__main__":
    main()
