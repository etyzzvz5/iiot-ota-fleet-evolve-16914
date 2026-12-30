"""Dispatch job queue with priority, delay and bounded retries.

Rollout work enters as jobs carrying a kind and a payload mapping.
Workers pop due jobs in priority order and either complete them or
return them with an exponential retry delay.
"""

import heapq
import itertools
from dataclasses import dataclass


@dataclass
class DispatchJob:
    """One unit of rollout dispatch work."""

    job_id: int
    kind: str
    payload: dict
    priority: int = 5
    run_at: float = 0.0
    attempts: int = 0
    state: str = "queued"

    def to_dict(self):
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "payload": dict(self.payload),
            "priority": self.priority,
            "run_at": self.run_at,
            "attempts": self.attempts,
            "state": self.state,}


class DispatchQueue:
    """Priority queue of dispatch jobs with retry handling."""

    def __init__(self, max_attempts=3):
        if int(max_attempts) < 1:
            raise ValueError("max_attempts must be positive")
        self.max_attempts = int(max_attempts)
        self._heap = []
        self._counter = itertools.count(1)
        self._jobs = {}
        self.completed = 0
        self.dead_lettered = 0

    def push(self, kind, payload, priority=5, run_at=0.0):
        """Enqueue a job and return its record."""
        job = DispatchJob(
            job_id=next(self._counter),
            kind=str(kind),
            payload=dict(payload),
            priority=int(priority),
            run_at=float(run_at),)
        self._jobs[job.job_id] = job
        heapq.heappush(self._heap, (job.priority, job.run_at, job.job_id))
        return job

    def pop_due(self, now, limit=10):
        """Remove and return due jobs in priority order."""
        due = []
        held = []
        while self._heap and len(due) < int(limit):
            entry = heapq.heappop(self._heap)
            job = self._jobs.get(entry[2])
            if job is None or job.state != "queued":
                continue
            if job.run_at <= float(now):
                job.state = "running"
                job.attempts += 1
                due.append(job)
            else:
                held.append(entry)
        for entry in held:
            heapq.heappush(self._heap, entry)
        return due

    def complete(self, job):
        """Mark a running job complete."""
        job.state = "complete"
        self.completed += 1
        return job

    def fail(self, job, now, base_delay_seconds=5.0, max_delay_seconds=300.0):
        """Retry a job with backoff, or dead letter it at the attempt cap."""
        if job.attempts >= self.max_attempts:
            job.state = "dead"
            self.dead_lettered += 1
            return job
        delay = min(
            float(max_delay_seconds),
            float(base_delay_seconds) * (2 ** (job.attempts - 1)),)
        job.state = "queued"
        job.run_at = float(now) + delay
        heapq.heappush(self._heap, (job.priority, job.run_at, job.job_id))
        return job

    def stats(self):
        """Queue depth and outcome counters."""
        states = {}
        for job in self._jobs.values():
            states[job.state] = states.get(job.state, 0) + 1
        return {
            "jobs": len(self._jobs),
            "queued": states.get("queued", 0),
            "running": states.get("running", 0),
            "completed": self.completed,
            "dead_lettered": self.dead_lettered,
            "max_attempts": self.max_attempts,}

    def __len__(self):
        return sum(1 for job in self._jobs.values() if job.state == "queued")
