# main.py
# Industrial Machine Maintenance Tracker
# Course: 711524BCS304 | Student: DAVID EDWARD C
from __future__ import annotations

from dataclasses import dataclass, field
from collections import deque
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple


# ---------------------------
# Domain models
# ---------------------------

@dataclass
class ComponentNode:
    """Tree node representing a machine component."""
    name: str
    children: Dict[str, "ComponentNode"] = field(default_factory=dict)

    def add_child(self, child_name: str) -> "ComponentNode":
        if child_name not in self.children:
            self.children[child_name] = ComponentNode(child_name)
        return self.children[child_name]

    def get_path(self, path: List[str]) -> Optional["ComponentNode"]:
        """Navigate to node by path: [child1, child2, ...]."""
        node = self
        for p in path:
            node = node.children.get(p)
            if node is None:
                return None
        return node

    def ensure_path(self, path: List[str]) -> "ComponentNode":
        """Create missing nodes along path and return final node."""
        node = self
        for p in path:
            node = node.add_child(p)
        return node

    def to_lines(self, prefix: str = "") -> List[str]:
        """Pretty-print the component tree."""
        lines = [f"{prefix}- {self.name}"]
        for child in sorted(self.children.values(), key=lambda c: c.name):
            lines.extend(child.to_lines(prefix + "  "))
        return lines


@dataclass
class Machine:
    machine_id: str
    name: str
    status: str = "OK"  # OK | MAINTENANCE | ERROR
    components_root: ComponentNode = field(default_factory=lambda: ComponentNode("root"))


@dataclass
class MaintenanceTask:
    task_id: str
    machine_id: str
    title: str
    priority: int  # 1 (highest) ... larger is lower priority
    due_date: Optional[datetime] = None
    notes: str = ""


@dataclass
class RollbackAction:
    """Captures how to undo a previous mutating operation."""
    description: str
    undo_fn: callable


# ---------------------------
# Tracker (core)
# ---------------------------

class MaintenanceTracker:
    def __init__(self) -> None:
        # Hash table of machines
        self.machines: Dict[str, Machine] = {}
        # FIFO queue of maintenance tasks
        self.maintenance_queue: deque[MaintenanceTask] = deque()
        # Stack of rollback actions
        self.error_stack: List[RollbackAction] = []
        # Undirected connection graph (adjacency list)
        self.graph: Dict[str, Set[str]] = {}

    # --- Machine management ---

    def add_machine(self, machine_id: str, name: str) -> None:
        if machine_id in self.machines:
            raise ValueError(f"Machine {machine_id} already exists.")
        machine = Machine(machine_id=machine_id, name=name)
        self.machines[machine_id] = machine

        def undo():
            # Remove machine and any edges connected to it
            self.machines.pop(machine_id, None)
            self.graph.pop(machine_id, None)
            for nbrs in self.graph.values():
                nbrs.discard(machine_id)

        self.error_stack.append(RollbackAction(
            description=f"Add machine {machine_id}",
            undo_fn=undo
        ))
        print(f"[OK] Machine added: {machine_id} ({name})")

    def set_machine_status(self, machine_id: str, status: str) -> None:
        m = self.require_machine(machine_id)
        prev = m.status
        m.status = status

        def undo():
            m.status = prev

        self.error_stack.append(RollbackAction(
            description=f"Set status {machine_id} -> {status}",
            undo_fn=undo
        ))
        print(f"[OK] Status set: {machine_id} = {status}")

    def require_machine(self, machine_id: str) -> Machine:
        m = self.machines.get(machine_id)
        if not m:
            raise KeyError(f"Machine {machine_id} not found.")
        return m

    # --- Component tree management ---

    def add_component_path(self, machine_id: str, path: List[str]) -> None:
        """
        Ensure a path exists under the machine's component tree.
        Example path: ["Hydraulics", "Pump", "Seal"]
        """
        m = self.require_machine(machine_id)
        before_snapshot = self.snapshot_tree(m.components_root)
        m.components_root.ensure_path(path)

        def undo():
            # Restore previous snapshot
            m.components_root = self.restore_tree(before_snapshot)

        self.error_stack.append(RollbackAction(
            description=f"Add component path {machine_id}:{'/'.join(path)}",
            undo_fn=undo
        ))
        print(f"[OK] Component path ensured: {machine_id}:{'/'.join(path)}")

    def snapshot_tree(self, root: ComponentNode) -> Dict:
        """Serialize tree to a plain dict for rollback."""
        def rec(node: ComponentNode) -> Dict:
            return {"name": node.name,
                    "children": {k: rec(v) for k, v in node.children.items()}}
        return rec(root)

    def restore_tree(self, snap: Dict) -> ComponentNode:
        def rec(obj: Dict) -> ComponentNode:
            node = ComponentNode(obj["name"])
            for k, v in obj["children"].items():
                node.children[k] = rec(v)
            return node
        return rec(snap)

    # --- Graph management ---

    def connect_machines(self, a: str, b: str) -> None:
        self.require_machine(a)
        self.require_machine(b)
        self.graph.setdefault(a, set())
        self.graph.setdefault(b, set())
        # Prevent duplicate edges
        if b in self.graph[a]:
            print(f"[SKIP] Machines already connected: {a} <-> {b}")
            return
        self.graph[a].add(b)
        self.graph[b].add(a)

        def undo():
            self.graph[a].discard(b)
            self.graph[b].discard(a)

        self.error_stack.append(RollbackAction(
            description=f"Connect {a} <-> {b}",
            undo_fn=undo
        ))
        print(f"[OK] Connected machines: {a} <-> {b}")

    # --- Maintenance queue ---

    def schedule_task(self, task: MaintenanceTask) -> None:
        """
        Enqueue task. For simplicity, we insert normally, then
        stably sort the queue by priority and due_date (if present).
        """
        self.maintenance_queue.append(task)
        self._sort_queue()

        def undo():
            # Remove by task_id
            self._remove_task_by_id(task.task_id)

        self.error_stack.append(RollbackAction(
            description=f"Schedule task {task.task_id} on {task.machine_id}",
            undo_fn=undo
        ))
        print(f"[OK] Task scheduled: {task.task_id} -> {task.machine_id}")

    def _sort_queue(self) -> None:
        def sort_key(t: MaintenanceTask):
            # Lower priority value = higher priority
            due = t.due_date.timestamp() if t.due_date else float("inf")
            return (t.priority, due)
        self.maintenance_queue = deque(sorted(self.maintenance_queue, key=sort_key))

    def _remove_task_by_id(self, task_id: str) -> None:
        new_q = deque()
        removed = False
        while self.maintenance_queue:
            t = self.maintenance_queue.popleft()
            if t.task_id == task_id and not removed:
                removed = True
                continue
            new_q.append(t)
        self.maintenance_queue = new_q

    def process_next_task(self) -> Optional[MaintenanceTask]:
        if not self.maintenance_queue:
            print("[INFO] No tasks in queue.")
            return None
        task = self.maintenance_queue.popleft()
        m = self.require_machine(task.machine_id)
        prev_status = m.status
        m.status = "MAINTENANCE"

        def undo_status():
            m.status = prev_status

        self.error_stack.append(RollbackAction(
            description=f"Process task {task.task_id} on {task.machine_id}",
            undo_fn=undo_status
        ))
        print(f"[RUN] Processing task {task.task_id} on {task.machine_id} ({task.title})")
        return task

    # --- Errors and rollback ---

    def record_error(self, machine_id: str, message: str) -> None:
        m = self.require_machine(machine_id)
        prev_status = m.status
        m.status = "ERROR"

        def undo():
            m.status = prev_status

        self.error_stack.append(RollbackAction(
            description=f"Error on {machine_id}: {message}",
            undo_fn=undo
        ))
        print(f"[ERR] {machine_id}: {message}")

    def rollback_last(self) -> Optional[str]:
        if not self.error_stack:
            print("[INFO] Nothing to rollback.")
            return None
        action = self.error_stack.pop()
        try:
            action.undo_fn()
            print(f"[UNDO] {action.description}")
            return action.description
        except Exception as ex:
            print(f"[FAIL] Rollback failed: {action.description} ({ex})")
            return None

    # --- Diagnostics / listing ---

    def list_machines(self) -> List[Tuple[str, str, str]]:
        return [(m.machine_id, m.name, m.status) for m in self.machines.values()]

    def list_connections(self) -> List[Tuple[str, str]]:
        edges = []
        for a, nbrs in self.graph.items():
            for b in nbrs:
                if a < b:  # avoid duplicates
                    edges.append((a, b))
        return edges

    def list_tasks(self) -> List[MaintenanceTask]:
        return list(self.maintenance_queue)

    def show_components(self, machine_id: str) -> str:
        m = self.require_machine(machine_id)
        return "\n".join(m.components_root.to_lines())


# ---------------------------
# Demo CLI
# ---------------------------

def demo_data(tracker: MaintenanceTracker) -> None:
    # Machines
    tracker.add_machine("M-1001", "Hydraulic Press")
    tracker.add_machine("M-2001", "CNC Lathe")
    tracker.add_machine("M-3001", "Conveyor Belt")

    # Components
    tracker.add_component_path("M-1001", ["Hydraulics", "Pump", "Seal"])
    tracker.add_component_path("M-1001", ["Hydraulics", "Valve"])
    tracker.add_component_path("M-2001", ["Spindle", "Bearings"])
    tracker.add_component_path("M-3001", ["Motor", "Drive", "Pulley"])

    # Connections (graph)
    tracker.connect_machines("M-1001", "M-2001")
    tracker.connect_machines("M-2001", "M-3001")

    # Tasks
    tracker.schedule_task(MaintenanceTask(
        task_id="T-001",
        machine_id="M-1001",
        title="Replace hydraulic seal",
        priority=1,
        due_date=datetime(2026, 1, 5),
        notes="Use high-temp compatible seal."
    ))
    tracker.schedule_task(MaintenanceTask(
        task_id="T-002",
        machine_id="M-2001",
        title="Grease spindle bearings",
        priority=2,
        due_date=datetime(2026, 1, 3),
        notes="Check for play."
    ))
    tracker.schedule_task(MaintenanceTask(
        task_id="T-003",
        machine_id="M-3001",
        title="Inspect motor alignment",
        priority=1,
        notes="Realign if deviation > 2mm."
    ))


def main():
    tracker = MaintenanceTracker()
    demo_data(tracker)

    menu = """
Industrial Machine Maintenance Tracker
1) List machines
2) Show machine components
3) List connections
4) List tasks
5) Process next task
6) Add machine
7) Add component path
8) Connect machines
9) Record error
10) Rollback last
0) Exit
Choose: """
    while True:
        try:
            choice = input(menu).strip()
        except EOFError:
            break

        if choice == "1":
            for mid, name, status in tracker.list_machines():
                print(f"{mid:<8} | {name:<20} | {status}")
        elif choice == "2":
            mid = input("Machine ID: ").strip()
            try:
                print(tracker.show_components(mid))
            except Exception as ex:
                print(f"[ERR] {ex}")
        elif choice == "3":
            for a, b in tracker.list_connections():
                print(f"{a} <-> {b}")
        elif choice == "4":
            tasks = tracker.list_tasks()
            for t in tasks:
                due = t.due_date.strftime("%Y-%m-%d") if t.due_date else "-"
                print(f"{t.task_id} | {t.machine_id} | P{t.priority} | Due:{due} | {t.title}")
        elif choice == "5":
            tracker.process_next_task()
        elif choice == "6":
            mid = input("New machine ID: ").strip()
            name = input("Name: ").strip()
            try:
                tracker.add_machine(mid, name)
            except Exception as ex:
                print(f"[ERR] {ex}")
        elif choice == "7":
            mid = input("Machine ID: ").strip()
            path_str = input("Component path (e.g., A/B/C): ").strip()
            path = [p for p in path_str.split("/") if p]
            try:
                tracker.add_component_path(mid, path)
            except Exception as ex:
                print(f"[ERR] {ex}")
        elif choice == "8":
            a = input("Machine A: ").strip()
            b = input("Machine B: ").strip()
            try:
                tracker.connect_machines(a, b)
            except Exception as ex:
                print(f"[ERR] {ex}")
        elif choice == "9":
            mid = input("Machine ID: ").strip()
            msg = input("Error message: ").strip()
            try:
                tracker.record_error(mid, msg)
            except Exception as ex:
                print(f"[ERR] {ex}")
        elif choice == "10":
            tracker.rollback_last()
        elif choice == "0":
            print("Bye.")
            break
        else:
            print("[INFO] Invalid choice.")


if __name__ == "__main__":
    main()