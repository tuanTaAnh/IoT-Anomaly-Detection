"""Consume prediction batches independently of telemetry and ticket delivery."""

import asyncio
import json
import logging

from aiokafka.errors import CommitFailedError
import psycopg

log = logging.getLogger(__name__)


async def consume_predictions(consumer, performance, stream):
    while True:
        try:
            await asyncio.to_thread(performance.initialize)
            break
        except psycopg.OperationalError:
            log.exception("Evaluation database unavailable. Retrying startup.")
            await asyncio.sleep(2)
    async with consumer:
        while True:
            batches = await consumer.getmany(timeout_ms=750, max_records=200)
            events = []
            for messages in batches.values():
                for message in messages:
                    try:
                        events.append(json.loads(message.value))
                    except (ValueError, UnicodeError):
                        log.warning("Ignoring invalid prediction JSON at offset %s", message.offset)
            if not batches:
                continue
            while True:
                try:
                    changed = await asyncio.to_thread(performance.store, events) if events else set()
                    break
                except psycopg.OperationalError:
                    log.exception("Prediction persistence unavailable. Retrying the current batch.")
                    await asyncio.sleep(2)
            try:
                await consumer.commit({partition: messages[-1].offset + 1
                                       for partition, messages in batches.items() if messages})
            except CommitFailedError:
                log.warning("Prediction consumer rebalanced. Redelivered rows will be deduplicated.")
            if changed:
                try:
                    current = await asyncio.to_thread(performance.current)
                    stream.publish({"type": "model.performance.updated", "payload": current})
                except psycopg.Error:
                    log.exception("Could not publish the updated evaluation snapshot.")
