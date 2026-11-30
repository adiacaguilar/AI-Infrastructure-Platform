"""AI Infrastructure Platform: resource-aware admission control and placement."""

import logging

from ai_infra.controller import Controller, ControllerEvent
from ai_infra.errors import DuplicateNodeError, InfraError, UnknownWorkloadError
from ai_infra.executors import (
    DryRunExecutor,
    ExecState,
    ExecutionError,
    Executor,
    LocalProcessExecutor,
)
from ai_infra.model import (
    Gang,
    GangPlacement,
    Node,
    Placement,
    PlacementStatus,
    Priority,
    Workload,
)
from ai_infra.resources import Resources
from ai_infra.scheduler import Scheduler
from ai_infra.spec import ClusterPlan

__version__ = "0.3.0"

# Library etiquette: emit nothing unless the host application configures logging.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "ClusterPlan",
    "Controller",
    "ControllerEvent",
    "DryRunExecutor",
    "DuplicateNodeError",
    "ExecState",
    "ExecutionError",
    "Executor",
    "Gang",
    "GangPlacement",
    "InfraError",
    "LocalProcessExecutor",
    "Node",
    "Placement",
    "PlacementStatus",
    "Priority",
    "Resources",
    "Scheduler",
    "UnknownWorkloadError",
    "Workload",
    "__version__",
]
