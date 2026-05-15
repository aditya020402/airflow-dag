"""
Shared utilities for the DAG runner.
"""
import time
from typing import List


class TaskResult:
    def __init__(self, task_id: str):
        self.task_id = task_id
        self.status = "PENDING"
        self.attempts = 0
        self.logs: List[str] = []
        self.error: str | None = None
        self.start_time: float | None = None
        self.end_time: float | None = None

    def duration_seconds(self) -> float | None:
        if self.start_time and self.end_time:
            return round(self.end_time - self.start_time, 2)
        return None

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "attempts": self.attempts,
            "logs": self.logs,
            "error": self.error,
            "duration_seconds": self.duration_seconds(),
        }


def topo_sort(steps: List[dict]) -> List[str]:
    """
    Kahn's algorithm — returns step_ids in dependency order.
    Raises ValueError on cycle.
    """
    step_ids = {s["step_id"] for s in steps}
    in_degree = {s["step_id"]: 0 for s in steps}

    for step in steps:
        for dep in step.get("depends_on", []):
            if dep in in_degree:
                in_degree[step["step_id"]] += 1

    queue = [sid for sid, deg in in_degree.items() if deg == 0]
    order: List[str] = []

    while queue:
        node = queue.pop(0)
        order.append(node)
        for step in steps:
            if node in step.get("depends_on", []):
                in_degree[step["step_id"]] -= 1
                if in_degree[step["step_id"]] == 0:
                    queue.append(step["step_id"])

    if len(order) != len(steps):
        raise ValueError("Circular dependency detected in step graph")

    return order


