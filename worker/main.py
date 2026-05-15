"""
Worker entrypoint. Polls DB for pending jobs and dispatches to processors.
Runs multiple concurrent workers using asyncio.gather.
"""

import asyncio
import os
import socket
import signal
from worker.processors.triage_processor import TriageProcessor
from worker.processors.resolution_processor import ResolutionProcessor, ResolutionInputResumeProcessor
from worker.config import get_settings
import structlog

logger = structlog.get_logger()
settings = get_settings()

# Worker identity for job claiming (pod name in k8s, hostname elsewhere)
WORKER_ID = os.environ.get("WORKER_ID", socket.gethostname())

_running = True

def _handle_shutdown(signum, frame):
    global _running
    logger.info("worker_shutdown_signal_received")
    _running = False

signal.signal(signal.SIGTERM, _handle_shutdown)
signal.signal(signal.SIGINT, _handle_shutdown)


async def run_triage_worker(worker_suffix: str):
    processor = TriageProcessor(worker_id=f"{WORKER_ID}-triage-{worker_suffix}")
    while _running:
        try:
            processed = await processor.process_next()
            if not processed:
                await asyncio.sleep(settings.poll_interval_seconds)
        except Exception as e:
            logger.error("triage_worker_error", error=str(e), worker=worker_suffix)
            await asyncio.sleep(5)


async def run_resolution_worker(worker_suffix: str):
    processor = ResolutionProcessor(worker_id=f"{WORKER_ID}-resolution-{worker_suffix}")
    while _running:
        try:
            processed = await processor.process_next()
            if not processed:
                await asyncio.sleep(settings.poll_interval_seconds)
        except Exception as e:
            logger.error("resolution_worker_error", error=str(e), worker=worker_suffix)
            await asyncio.sleep(5)


async def run_input_resume_worker():
    processor = ResolutionInputResumeProcessor(worker_id=f"{WORKER_ID}-input-resume")
    while _running:
        try:
            processed = await processor.process_next()
            if not processed:
                await asyncio.sleep(settings.poll_interval_seconds)
        except Exception as e:
            logger.error("input_resume_worker_error", error=str(e))
            await asyncio.sleep(5)


async def main():
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
    )

    logger.info("worker_starting", worker_id=WORKER_ID)

    # Run concurrent workers: 3 triage + 2 resolution + 1 input-resume
    workers = [
        run_triage_worker("0"),
        run_triage_worker("1"),
        run_triage_worker("2"),
        run_resolution_worker("0"),
        run_resolution_worker("1"),
        run_input_resume_worker(),
    ]

    await asyncio.gather(*workers)
    logger.info("worker_stopped")


if __name__ == "__main__":
    asyncio.run(main())
