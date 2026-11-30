"""AI Infrastructure Platform: resource-aware admission control and placement."""

import logging

from ai_infra.errors import DuplicateNodeError, InfraError, UnknownWorkloadError
from ai_infra.model import Node, Placement, PlacementStatus, Priority, Workload
from ai_infra.resources import Resources
from ai_infra.scheduler import Scheduler
from ai_infra.spec import ClusterPlan

__version__ = "0.1.0"

# Library etiquette: emit nothing unless the host application configures logging.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "ClusterPlan",
    "DuplicateNodeError",
    "InfraError",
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
