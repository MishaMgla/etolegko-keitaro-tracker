import math
from collections.abc import Callable
from time import perf_counter

import httpx
import pytest

from app.db import write_tx
from tests.factories import make_offer, make_stream_with_offers


@pytest.mark.perf
async def test_editor_latency(
    client: httpx.AsyncClient, record_property: Callable[[str, object], None]
) -> None:
    async with write_tx() as session:
        await make_stream_with_offers(session, shares=[2] * 50, offer_ids=range(1, 51))
        await make_offer(session, id=1)
        await make_offer(session, id=51)

    base = "/api/streams/5000/offers"
    measurements: dict[str, list[float]] = {"add": [], "remove": []}
    for action in measurements:
        for iteration in range(110):
            if action == "remove":
                start = perf_counter()
                response = await client.post(f"{base}/1/remove")
                elapsed = (perf_counter() - start) * 1000
                assert response.status_code == 200, response.text
                response = await client.post(f"{base}/1/restore")
            else:
                start = perf_counter()
                response = await client.post(base, json={"offer_id": 51})
                elapsed = (perf_counter() - start) * 1000
                assert response.status_code == 200, response.text
                response = await client.post(f"{base}/51/remove")
            assert response.status_code == 200, response.text
            if iteration >= 10:
                measurements[action].append(elapsed)

    for action, samples in measurements.items():
        samples.sort()
        p50 = samples[math.ceil(len(samples) * 0.50) - 1]
        p95 = samples[math.ceil(len(samples) * 0.95) - 1]
        record_property(f"{action}_p50_ms", p50)
        record_property(f"{action}_p95_ms", p95)
        print(f"{action}: p50={p50:.2f} ms, p95={p95:.2f} ms")
        assert p95 < 200, f"{action} p95={p95:.2f} ms"
