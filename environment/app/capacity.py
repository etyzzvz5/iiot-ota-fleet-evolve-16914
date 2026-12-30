"""Rollout capacity arithmetic for wave dispatch.

Operators size dispatch parallelism from wave headcounts and per
gateway flash time. The helpers here keep that arithmetic in one
place with explicit units in every name.
"""

import math


def wave_headcounts(eligible_total, fractions):
    """Per wave gateway counts implied by cumulative fractions."""
    quotas = [math.ceil(float(fraction) * int(eligible_total)) for fraction in fractions]
    sizes = []
    previous = 0
    for quota in quotas:
        sizes.append(quota - previous)
        previous = quota
    return sizes


def estimate_dispatch_seconds(gateway_count, parallel, seconds_per_gateway):
    """Wall seconds to flash a wave at a fixed parallelism."""
    if int(parallel) < 1:
        raise ValueError("parallel must be positive")
    rounds = math.ceil(int(gateway_count) / int(parallel))
    return round(rounds * float(seconds_per_gateway), 3)


def required_parallel(gateway_count, seconds_per_gateway, budget_seconds):
    """Parallelism needed to finish a wave inside a time budget."""
    if float(budget_seconds) <= 0:
        raise ValueError("budget_seconds must be positive")
    rounds = max(1, math.floor(float(budget_seconds) / float(seconds_per_gateway)))
    return max(1, math.ceil(int(gateway_count) / rounds))


def utilisation(offered_per_second, service_seconds, workers):
    """Busy share of a worker pool under offered load."""
    if int(workers) < 1:
        raise ValueError("workers must be positive")
    return round(float(offered_per_second) * float(service_seconds) / int(workers), 4)


def little_law_inflight(rate_per_second, latency_seconds):
    """Mean in flight requests from rate and latency."""
    return round(float(rate_per_second) * float(latency_seconds), 4)


def cache_entries_for_memory(memory_mb, bytes_per_entry=256):
    """Cache entries that fit a memory budget at a fixed entry size."""
    return int(float(memory_mb) * 1024 * 1024 // int(bytes_per_entry))


def cache_memory_mb(entries, bytes_per_entry=256):
    """Memory megabytes consumed by a number of cache entries."""
    return round(int(entries) * int(bytes_per_entry) / (1024 * 1024), 4)


def throughput_headroom(current_per_second, ceiling_per_second):
    """Remaining dispatch throughput before a ceiling binds."""
    current = float(current_per_second)
    ceiling = float(ceiling_per_second)
    return {
        "headroom_per_second": round(max(ceiling - current, 0.0), 4),
        "headroom_share": round(max(ceiling - current, 0.0) / ceiling, 4)
        if ceiling
        else 0.0,}


def plan_capacity(eligible_total, fractions, seconds_per_gateway=45.0, parallel=16):
    """Wave sizes and dispatch timing for one rollout plan."""
    sizes = wave_headcounts(eligible_total, fractions)
    waves = []
    for index, size in enumerate(sizes):
        waves.append(
            {
                "wave": index + 1,
                "gateways": size,
                "dispatch_seconds": estimate_dispatch_seconds(
                    size, parallel, seconds_per_gateway),})
    return {
        "eligible_total": int(eligible_total),
        "parallel": int(parallel),
        "waves": waves,
        "total_dispatch_seconds": round(
            sum(wave["dispatch_seconds"] for wave in waves), 3),}
