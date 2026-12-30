"""Indexed views over the gateway fleet.

The index groups gateways by zone and hardware ABI once, then answers
membership, eligibility and summary questions without rescanning the
fleet for every operator request.
"""

from collections import Counter, defaultdict


class FleetIndex:
    """Zone, ABI and identifier indexes over gateway records."""

    def __init__(self, gateways):
        self._gateways = [dict(gateway) for gateway in gateways]
        self._by_id = {gateway["id"]: gateway for gateway in self._gateways}
        self._by_zone = defaultdict(list)
        self._by_abi = defaultdict(list)
        for gateway in self._gateways:
            self._by_zone[gateway["zone"]].append(gateway["id"])
            self._by_abi[gateway["hardware_abi"]].append(gateway["id"])

    def __len__(self):
        return len(self._gateways)

    def __contains__(self, gateway_id):
        return gateway_id in self._by_id

    def get(self, gateway_id):
        """One gateway record copy, or None when unknown."""
        row = self._by_id.get(gateway_id)
        return dict(row) if row is not None else None

    def ids(self):
        """All gateway identifiers in fleet order."""
        return [gateway["id"] for gateway in self._gateways]

    def by_zone(self, zone):
        """Gateway identifiers in one zone."""
        return list(self._by_zone.get(zone, ()))

    def by_abi(self, hardware_abi):
        """Gateway identifiers carrying one hardware ABI variant."""
        return list(self._by_abi.get(hardware_abi, ()))

    def zones(self):
        """Zone labels present in the fleet, sorted."""
        return sorted(self._by_zone)

    def eligible_ids(self):
        """Identifiers without a safety interlock, in fleet order."""
        return [
            gateway["id"]
            for gateway in self._gateways
            if not gateway["safety_interlock"]]

    def interlocked_ids(self):
        """Identifiers carrying a safety interlock, in fleet order."""
        return [
            gateway["id"]
            for gateway in self._gateways
            if gateway["safety_interlock"]]

    def search(self, zone=None, hardware_abi=None, safety_interlock=None):
        """Gateway records matching every supplied filter."""
        rows = []
        for gateway in self._gateways:
            if zone is not None and gateway["zone"] != zone:
                continue
            if hardware_abi is not None and gateway["hardware_abi"] != hardware_abi:
                continue
            if safety_interlock is not None:
                if bool(gateway["safety_interlock"]) != bool(safety_interlock):
                    continue
            rows.append(dict(gateway))
        return rows

    def zone_summary(self):
        """Per zone totals with interlock counts."""
        summary = {}
        for zone in self.zones():
            members = [self._by_id[gid] for gid in self._by_zone[zone]]
            summary[zone] = {
                "total": len(members),
                "safety_interlock": sum(
                    1 for row in members if row["safety_interlock"]),
                "hardware_abi": dict(
                    sorted(Counter(row["hardware_abi"] for row in members).items())),}
        return summary

    def stats(self):
        """Fleet level index statistics."""
        return {
            "gateways": len(self._gateways),
            "zones": len(self._by_zone),
            "eligible": len(self.eligible_ids()),
            "safety_interlock": len(self.interlocked_ids()),
            "hardware_abi": {
                abi: len(ids) for abi, ids in sorted(self._by_abi.items())},}
