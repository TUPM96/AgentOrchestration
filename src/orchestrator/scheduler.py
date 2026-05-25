"""Task Scheduler — Priority-based task queuing and dispatch."""

import heapq
import logging
import time
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)


class PriorityQueue:
    def __init__(self):
        self._queue = []
        self._counter = 0

    def push(self, item: Any, priority: int = 0) -> None:
        heapq.heappush(self._queue, (-priority, self._counter, item))
        self._counter += 1

    def pop(self) -> Optional[Any]:
        if self._queue:
            return heapq.heappop(self._queue)[2]
        return None

    def peek(self) -> Optional[Any]:
        if self._queue:
            return self._queue[0][2]
        return None

    def __len__(self) -> int:
        return len(self._queue)


class TaskScheduler:
    def __init__(
        self,
        reservation_ttl: float = 30.0,
        time_fn: Callable[[], float] = time.time,
    ):
        self._queues: Dict[str, PriorityQueue] = {}
        self._scheduled: Dict[str, Dict[str, Any]] = {}
        self._in_flight: Dict[str, Dict] = {}
        self._audit_records: List[Dict[str, Any]] = []
        self._max_retries = 3
        self._reservation_ttl = reservation_ttl
        self._time_fn = time_fn

    def _record_audit(self, event: str, **details: Any) -> None:
        record = {
            "event": event,
            "timestamp": self._time_fn(),
            "details": details,
        }
        self._audit_records.append(record)
        logger.info("%s: %s", event, details)

    def audit_records(self) -> List[Dict[str, Any]]:
        return list(self._audit_records)

    def _push_task(
        self,
        task: Dict,
        queue: str = "default",
        priority: int = 0,
    ) -> None:
        if queue not in self._queues:
            self._queues[queue] = PriorityQueue()
        task["queue"] = queue
        task["priority"] = priority
        self._queues[queue].push(task, priority)

    def enqueue(
        self,
        task: Dict,
        queue: str = "default",
        priority: int = 0,
    ) -> str:
        task_id = str(uuid4())
        task["id"] = task_id
        task["enqueued_at"] = self._time_fn()
        task["retries"] = 0

        self._push_task(task, queue, priority)
        return task_id

    def schedule(
        self,
        task: Dict,
        delay: float,
        queue: str = "default",
        priority: int = 0,
    ) -> str:
        task_id = str(uuid4())
        task["id"] = task_id
        self._scheduled[task_id] = {
            "task": task,
            "due_at": self._time_fn() + delay,
            "queue": queue,
            "priority": priority,
        }
        return task_id

    async def dequeue(
        self,
        queue: str = "default",
        timeout: float = 1.0,
        worker_id: Optional[str] = None,
    ) -> Optional[Dict]:
        now = self._time_fn()
        self.reclaim_expired_reservations(now=now)
        expired = [
            tid for tid, entry in self._scheduled.items()
            if entry["due_at"] <= now
        ]
        for tid in expired:
            entry = self._scheduled.pop(tid)
            self._push_task(
                entry["task"],
                entry["queue"],
                entry["priority"],
            )

        if queue in self._queues and len(self._queues[queue]) > 0:
            task = self._queues[queue].pop()
            if task:
                reservation_id = str(uuid4())
                task["reservation_id"] = reservation_id
                task["reserved_at"] = now
                task["lease_expires_at"] = now + self._reservation_ttl
                task["worker_id"] = worker_id
                self._in_flight[task["id"]] = {
                    "task": task,
                    "queue": queue,
                    "priority": task.get("priority", 0),
                    "reservation_id": reservation_id,
                    "worker_id": worker_id,
                    "lease_expires_at": task["lease_expires_at"],
                }
                return task
        return None

    def complete(
        self,
        task_id: str,
        reservation_id: Optional[str] = None,
    ) -> bool:
        reservation = self._in_flight.get(task_id)
        if not self._matches_reservation(reservation, reservation_id):
            self._record_audit(
                "scheduler.reservation_ack_rejected",
                reason="stale_or_unknown_reservation",
            )
            return False
        self._in_flight.pop(task_id, None)
        return True

    def fail(
        self,
        task_id: str,
        queue: str = "default",
        reservation_id: Optional[str] = None,
    ) -> bool:
        reservation = self._in_flight.get(task_id)
        if not self._matches_reservation(reservation, reservation_id):
            self._record_audit(
                "scheduler.reservation_ack_rejected",
                reason="stale_or_unknown_reservation",
            )
            return False
        reservation = self._in_flight.pop(task_id)
        if reservation:
            task = reservation["task"]
            task["retries"] += 1
            if task["retries"] < self._max_retries:
                self._push_task(task, queue, priority=task.get("priority", 0))
                return True
        return False

    def reclaim_worker_jobs(
        self,
        worker_id: str,
        queue: Optional[str] = None,
    ) -> int:
        task_ids = [
            task_id for task_id, reservation in self._in_flight.items()
            if reservation.get("worker_id") == worker_id
        ]
        return self._reclaim_reservations(
            task_ids,
            queue=queue,
            reason="worker_disconnected",
        )

    def reclaim_expired_reservations(
        self,
        now: Optional[float] = None,
        queue: Optional[str] = None,
    ) -> int:
        current_time = self._time_fn() if now is None else now
        task_ids = [
            task_id for task_id, reservation in self._in_flight.items()
            if reservation["lease_expires_at"] <= current_time
        ]
        return self._reclaim_reservations(
            task_ids,
            queue=queue,
            reason="reservation_expired",
        )

    def _reclaim_reservations(
        self,
        task_ids: List[str],
        queue: Optional[str],
        reason: str,
    ) -> int:
        reclaimed = 0
        for task_id in task_ids:
            reservation = self._in_flight.pop(task_id, None)
            if not reservation:
                continue
            target_queue = queue or reservation["queue"]
            self._push_task(
                reservation["task"],
                target_queue,
                reservation["priority"],
            )
            reclaimed += 1
        if reclaimed:
            self._record_audit(
                "scheduler.reservations_reclaimed",
                count=reclaimed,
                reason=reason,
            )
        return reclaimed

    def _matches_reservation(
        self,
        reservation: Optional[Dict],
        reservation_id: Optional[str],
    ) -> bool:
        if not reservation:
            return False
        if reservation_id is None:
            return True
        return reservation["reservation_id"] == reservation_id

# 2019-04-25T08:37:12 update

# 2019-06-04T16:40:00 update

# 2019-07-11T12:01:28 update

# 2019-08-02T12:20:21 update

# 2019-08-23T10:38:50 update

# 2019-10-31T13:55:52 update

# 2019-11-04T20:12:32 update

# 2019-12-13T12:22:36 update

# 2020-02-01T10:32:37 update

# 2020-02-26T09:44:38 update

# 2020-03-09T19:00:55 update

# 2020-05-01T18:40:34 update

# 2020-05-12T15:10:31 update

# 2020-06-30T13:24:19 update

# 2020-09-22T16:00:45 update

# 2020-10-20T10:52:48 update

# 2020-10-21T12:18:08 update

# 2020-11-06T12:35:01 update

# 2020-12-09T08:09:33 update

# 2021-01-07T08:20:36 update

# 2021-10-02T15:23:16 update

# 2021-10-06T16:14:57 update

# 2021-10-06T09:27:41 update

# 2021-11-19T08:37:40 update

# 2022-03-01T16:39:54 update

# 2022-05-26T13:43:07 update

# 2022-06-02T10:50:58 update

# 2022-06-14T10:46:48 update

# 2022-07-31T16:44:34 update

# 2022-08-30T18:20:12 update

# 2022-11-04T14:47:03 update

# 2022-12-06T10:36:49 update

# 2022-12-22T13:21:12 update

# 2022-12-26T12:24:50 update

# 2023-03-09T08:09:55 update

# 2023-05-01T10:07:37 update

# 2023-06-08T14:32:15 update

# 2023-07-14T17:24:18 update

# 2023-12-14T08:38:31 update

# 2024-02-20T13:43:58 update

# 2024-03-24T08:52:42 update

# 2024-03-28T15:27:17 update

# 2024-03-29T18:10:33 update

# 2024-04-15T20:18:31 update

# 2024-05-27T13:11:52 update

# 2024-05-27T16:42:56 update

# 2024-06-20T13:03:45 update

# 2024-06-28T12:32:58 update

# 2024-07-10T14:10:16 update

# 2024-07-26T14:18:59 update

# 2024-08-12T08:21:05 update

# 2024-08-21T16:58:40 update

# 2024-09-27T19:54:30 update

# 2024-10-21T13:47:42 update

# 2024-11-11T09:19:27 update

# 2024-12-24T08:23:41 update

# 2025-02-14T10:35:15 update

# 2025-03-31T18:09:40 update

# 2025-06-21T17:32:49 update

# 2025-07-21T16:52:28 update

# 2025-08-20T19:45:16 update

# 2025-11-04T18:54:24 update

# 2025-12-09T20:17:36 update

# 2026-01-12T15:42:32 update

# 2026-01-23T14:41:20 update

# 2026-03-18T14:43:07 update

# 2026-04-13T11:43:19 update
