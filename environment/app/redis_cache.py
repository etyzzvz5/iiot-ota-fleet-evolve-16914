"""Shared gateway state cache backed by Redis.

When REDIS_HOST is present every operation uses a real redis.Redis
client over TCP and closes it in a finally block. Gateway posture
lives under a namespaced key with a TTL, zone membership lives in a
set per zone, and a sorted set tracks write order so residency stays
inside capacity. Without REDIS_HOST a small in process mapping serves
local unit level checks.
"""

import os
import time


class RedisFleetCache:
    """Gateway posture and zone membership cache with TTL bounds."""

    def __init__(self, capacity=5000, ttl_seconds=3600, env=None):
        if int(capacity) < 1:
            raise ValueError("capacity must be positive")
        if int(ttl_seconds) < 0:
            raise ValueError("ttl_seconds cannot be negative")
        source = os.environ if env is None else env
        self.capacity = int(capacity)
        self.ttl_seconds = int(ttl_seconds)
        self.host = source.get("REDIS_HOST") or ""
        self.port = int(source.get("REDIS_PORT") or 6379)
        self.db = int(source.get("REDIS_DB") or 0)
        self.password = source.get("REDIS_PASSWORD") or None
        self.prefix = source.get("REDIS_PREFIX") or "ota"
        self._memory = {}
        self._memory_sets = {}
        self.puts = 0
        self.gets = 0
        self.invalidations = 0
        self.evictions = 0

    @property
    def enabled(self):
        return bool(self.host)

    def describe(self):
        """Client shape and operation counters, without credentials."""
        return {
            "enabled": self.enabled,
            "host": self.host or None,
            "port": self.port,
            "db": self.db,
            "capacity": self.capacity,
            "ttl_seconds": self.ttl_seconds,
            "client": "redis.Redis",
            "puts": self.puts,
            "gets": self.gets,
            "invalidations": self.invalidations,
            "evictions": self.evictions,}

    def _client(self):
        if not self.enabled:
            raise RuntimeError("REDIS_HOST is not configured")
        import redis

        return redis.Redis(
            host=self.host,
            port=self.port,
            db=self.db,
            password=self.password,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,)

    def _run(self, work):
        client = self._client()
        try:
            return work(client)
        finally:
            client.close()

    def _state_key(self, gateway_id):
        return self.prefix + ":gateway-state:" + str(gateway_id)

    def _zone_key(self, zone):
        return self.prefix + ":zone-members:" + str(zone)

    def _order_key(self):
        return self.prefix + ":gateway-state-order"

    def ping(self):
        """Real Redis PING round trip when the cache is enabled."""
        if not self.enabled:
            return {"enabled": False, "status": "disabled"}

        def work(client):
            return {"enabled": True, "status": "ok", "ping": bool(client.ping())}

        return self._run(work)

    def put_gateway_state(self, gateway_id, state, zone=None):
        """Store one gateway posture value and its zone membership."""
        self.puts += 1
        if not self.enabled:
            self._memory[str(gateway_id)] = (str(state), time.time())
            if zone is not None:
                self._memory_sets.setdefault(str(zone), set()).add(str(gateway_id))
            while len(self._memory) > self.capacity:
                oldest = min(self._memory, key=lambda key: self._memory[key][1])
                del self._memory[oldest]
                self.evictions += 1
            return str(state)

        def work(client):
            key = self._state_key(gateway_id)
            if self.ttl_seconds > 0:
                client.setex(key, self.ttl_seconds, str(state))
            else:
                client.set(key, str(state))
            client.zadd(self._order_key(), {str(gateway_id): time.time()})
            if zone is not None:
                members = self._zone_key(zone)
                client.sadd(members, str(gateway_id))
                if self.ttl_seconds > 0:
                    client.expire(members, self.ttl_seconds)
            overflow = int(client.zcard(self._order_key())) - self.capacity
            evicted = 0
            if overflow > 0:
                victims = client.zrange(self._order_key(), 0, overflow - 1)
                for victim in victims:
                    client.delete(self._state_key(victim))
                    client.zrem(self._order_key(), victim)
                    evicted += 1
            self.evictions += evicted
            return str(state)

        return self._run(work)

    def seed_zone_members(self, fleet):
        """Record zone membership and posture for a whole fleet at once."""
        if not self.enabled:
            for gateway in fleet:
                self.put_gateway_state(
                    gateway["id"],
                    "slot-" + gateway["active_slot"] + ":" + gateway["firmware"],
                    zone=gateway["zone"],)
            return {"enabled": False, "seeded": len(fleet)}

        def work(client):
            pipe = client.pipeline()
            now = time.time()
            for gateway in fleet:
                state = "slot-" + gateway["active_slot"] + ":" + gateway["firmware"]
                if self.ttl_seconds > 0:
                    pipe.setex(
                        self._state_key(gateway["id"]), self.ttl_seconds, state)
                else:
                    pipe.set(self._state_key(gateway["id"]), state)
                pipe.sadd(self._zone_key(gateway["zone"]), gateway["id"])
                pipe.zadd(self._order_key(), {gateway["id"]: now})
            for zone in sorted({gateway["zone"] for gateway in fleet}):
                if self.ttl_seconds > 0:
                    pipe.expire(self._zone_key(zone), self.ttl_seconds)
            pipe.execute()
            self.puts += len(fleet)
            return {"enabled": True, "seeded": len(fleet)}

        return self._run(work)

    def get_gateway_state(self, gateway_id):
        """Read one gateway posture value, or None when absent."""
        self.gets += 1
        if not self.enabled:
            entry = self._memory.get(str(gateway_id))
            if entry is None:
                return None
            if self.ttl_seconds and time.time() - entry[1] > self.ttl_seconds:
                del self._memory[str(gateway_id)]
                return None
            return entry[0]

        def work(client):
            return client.get(self._state_key(gateway_id))

        return self._run(work)

    def zone_members(self, zone):
        """Sorted gateway identifiers recorded for one zone."""
        if not self.enabled:
            return sorted(self._memory_sets.get(str(zone), set()))

        def work(client):
            return sorted(client.smembers(self._zone_key(zone)))

        return self._run(work)

    def invalidate(self, gateway_id, zone=None):
        """Drop one gateway posture value and its zone membership."""
        self.invalidations += 1
        if not self.enabled:
            removed = self._memory.pop(str(gateway_id), None)
            if zone is not None:
                self._memory_sets.get(str(zone), set()).discard(str(gateway_id))
            return removed is not None

        def work(client):
            removed = client.delete(self._state_key(gateway_id))
            if zone is not None:
                client.srem(self._zone_key(zone), str(gateway_id))
            client.zrem(self._order_key(), str(gateway_id))
            return bool(removed)

        return self._run(work)

    def ttl(self, gateway_id):
        """Remaining TTL seconds for one gateway posture key."""
        if not self.enabled:
            entry = self._memory.get(str(gateway_id))
            if entry is None:
                return -2
            if not self.ttl_seconds:
                return -1
            return max(0, int(self.ttl_seconds - (time.time() - entry[1])))

        def work(client):
            return int(client.ttl(self._state_key(gateway_id)))

        return self._run(work)

    def stats(self):
        """Residency plus server command counters when live."""
        base = self.describe()
        if not self.enabled:
            base.update({"entries": len(self._memory), "mode": "memory"})
            return base

        def work(client):
            info = client.info("stats")
            return {
                "entries": int(client.zcard(self._order_key())),
                "mode": "redis",
                "total_commands_processed": int(
                    info.get("total_commands_processed", 0)),}

        base.update(self._run(work))
        return base

    def __len__(self):
        return int(self.stats()["entries"])

    def __contains__(self, gateway_id):
        return self.get_gateway_state(gateway_id) is not None
