import argparse
import json
import math
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx


EVENTS_URL = "http://127.0.0.1:8001"
BOOKING_URL = "http://127.0.0.1:8002"

TIMEOUT = 30.0
WARMUP_REQUESTS = 3


# Calculate percentile using the nearest-rank method
def percentile(values, percentage):

    if not values:
        return None

    ordered = sorted(values)

    index = math.ceil(
        percentage / 100 * len(ordered)
    ) - 1

    return ordered[max(0, index)]


# Create a separate event for the benchmark
def create_event(client, capacity):

    event_data = {
        "name": f"Benchmark {uuid4()}",
        "location": "Performance Test Hall",
        "date": (
            datetime.now(timezone.utc)
            + timedelta(days=30)
        ).isoformat(),
        "capacity": capacity,
    }

    response = client.post(
        f"{EVENTS_URL}/events",
        json=event_data,
    )

    response.raise_for_status()

    return response.json()["id"]


# Measure the response time of one booking request
def measure_booking(client, event_id, user_id):

    success = False
    status_code = "TRANSPORT_ERROR"

    start = time.perf_counter()

    try:

        response = client.post(
            f"{BOOKING_URL}/bookings",
            json={
                "event_id": event_id,
                "user_id": user_id,
            },
            headers={
                "Idempotency-Key": str(uuid4()),
            },
        )

        status_code = str(response.status_code)

        if response.status_code == 201:

            try:

                success = (
                    response.json()["status"]
                    == "confirmed"
                )

            except (ValueError, KeyError, TypeError):

                success = False

    except httpx.RequestError:

        success = False

    latency_ms = (
        time.perf_counter() - start
    ) * 1000

    return {
        "status_code": status_code,
        "success": success,
        "latency_ms": latency_ms,
    }


# Execute the performance benchmark
def run_benchmark(requests, workers, scenario):

    with httpx.Client(timeout=TIMEOUT) as client:

        event_id = create_event(
            client,
            capacity=requests + WARMUP_REQUESTS,
        )

        # Warm-up requests
        for i in range(WARMUP_REQUESTS):

            result = measure_booking(
                client,
                event_id,
                9000 + i,
            )

            if not result["success"]:
                print("Warning: warm-up request failed")

        # Start measuring performance
        start = time.perf_counter()

        with ThreadPoolExecutor(
            max_workers=workers
        ) as executor:

            results = list(
                executor.map(
                    lambda user_id: measure_booking(
                        client,
                        event_id,
                        user_id,
                    ),
                    range(10000, 10000 + requests),
                )
            )

        duration = time.perf_counter() - start

    # Collect measured response times
    latencies = [
        result["latency_ms"]
        for result in results
    ]

    successful = [
        result
        for result in results
        if result["success"]
    ]

    successful_latencies = [
        result["latency_ms"]
        for result in successful
    ]

    success_count = len(successful)

    failure_count = requests - success_count

    status_counts = Counter(
        result["status_code"]
        for result in results
    )

    # Calculate performance metrics
    summary = {
        "scenario": scenario,
        "total_requests": requests,
        "concurrent_workers": workers,
        "successful_requests": success_count,
        "failed_requests": failure_count,

        "success_rate_percent": round(
            success_count / requests * 100,
            2,
        ),

        "average_ms": round(
            statistics.mean(latencies),
            2,
        ),

        "minimum_ms": round(
            min(latencies),
            2,
        ),

        "maximum_ms": round(
            max(latencies),
            2,
        ),

        "p50_ms": round(
            statistics.median(latencies),
            2,
        ),

        "p95_ms": round(
            percentile(latencies, 95),
            2,
        ),

        "successful_p95_ms": (
            round(
                percentile(
                    successful_latencies,
                    95,
                ),
                2,
            )
            if successful_latencies
            else None
        ),

        "duration_seconds": round(
            duration,
            2,
        ),

        "throughput_requests_per_second": round(
            requests / duration,
            2,
        ),

        "status_codes": dict(status_counts),
    }

    return {
        "summary": summary,
        "requests": results,
    }


# Command-line interface
def main():

    parser = argparse.ArgumentParser(
        description=(
            "Event Ticket Booking "
            "Performance Benchmark"
        )
    )

    parser.add_argument(
        "--requests",
        type=int,
        default=30,
    )

    parser.add_argument(
        "--workers",
        type=int,
        default=3,
    )

    parser.add_argument(
        "--scenario",
        choices=[
            "normal",
            "degraded",
            "timeout",
        ],
        default="normal",
    )

    parser.add_argument(
        "--output",
        default=None,
    )

    args = parser.parse_args()

    if args.requests <= 0 or args.workers <= 0:

        parser.error(
            "Requests and workers must be positive"
        )

    results = run_benchmark(
        requests=args.requests,
        workers=args.workers,
        scenario=args.scenario,
    )

    print(
        json.dumps(
            results["summary"],
            indent=4,
        )
    )

    # Save benchmark results to a JSON file
    if args.output:

        output_path = Path(args.output)

        output_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        output_path.write_text(
            json.dumps(
                results,
                indent=4,
            ),
            encoding="utf-8",
        )

        print(
            f"Results saved to {output_path}"
        )


if __name__ == "__main__":
    main()