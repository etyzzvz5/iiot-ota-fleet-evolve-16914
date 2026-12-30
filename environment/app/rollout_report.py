"""Operator reports over rollout plans and watcher state.

Reports join a wave plan back to fleet records so zone balance,
deferred gateways and promotion readiness read as one picture.
"""

from collections import Counter


def summarise_plan(plan, fleet):
    """Wave sizes, quotas and deferred share for one plan."""
    waves = plan.get("waves", [])
    return {
        "waves": len(waves),
        "wave_sizes": [len(wave) for wave in waves],
        "quotas": list(plan.get("quotas", [])),
        "eligible_total": int(plan.get("eligible_total", 0)),
        "deferred": len(plan.get("deferred", [])),
        "fleet_total": len(fleet),
        "scheduled": sum(len(wave) for wave in waves),}


def wave_zone_matrix(plan, fleet):
    """Per wave gateway counts grouped by zone."""
    zone_of = {gateway["id"]: gateway["zone"] for gateway in fleet}
    matrix = []
    for wave in plan.get("waves", []):
        counts = Counter(zone_of.get(gateway_id, "unknown") for gateway_id in wave)
        matrix.append({zone: counts[zone] for zone in sorted(counts)})
    return matrix


def wave_abi_matrix(plan, fleet):
    """Per wave gateway counts grouped by hardware ABI variant."""
    abi_of = {gateway["id"]: gateway["hardware_abi"] for gateway in fleet}
    matrix = []
    for wave in plan.get("waves", []):
        counts = Counter(abi_of.get(gateway_id, "unknown") for gateway_id in wave)
        matrix.append({abi: counts[abi] for abi in sorted(counts)})
    return matrix


def deferred_summary(plan, fleet):
    """Deferred gateways grouped by zone and ABI variant."""
    deferred = set(plan.get("deferred", []))
    rows = [gateway for gateway in fleet if gateway["id"] in deferred]
    return {
        "deferred": len(rows),
        "zones": dict(sorted(Counter(row["zone"] for row in rows).items())),
        "hardware_abi": dict(
            sorted(Counter(row["hardware_abi"] for row in rows).items())),}


def promotion_readiness(watcher_stats, plan):
    """Combine watcher state and plan shape into a readiness view."""
    halted = bool(watcher_stats.get("halted"))
    return {
        "can_promote": not halted,
        "halted": halted,
        "halt_reason": watcher_stats.get("halt_reason"),
        "samples": int(watcher_stats.get("samples", 0)),
        "failure_rate": float(watcher_stats.get("failure_rate", 0.0)),
        "waves_remaining": len(plan.get("waves", [])),}


def render_plan_text(plan, fleet):
    """Plain text plan summary, one line per wave."""
    summary = summarise_plan(plan, fleet)
    lines = [
        "eligible=%d deferred=%d scheduled=%d"
        % (summary["eligible_total"], summary["deferred"], summary["scheduled"])]
    for index, size in enumerate(summary["wave_sizes"]):
        lines.append("wave %d gateways=%d" % (index + 1, size))
    return "\n".join(lines)
