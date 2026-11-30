"""Exception hierarchy for ai_infra."""


class InfraError(Exception):
    """Base class for all ai_infra errors."""


class DuplicateNodeError(InfraError):
    """A node with the same name is already in the cluster."""


class UnknownWorkloadError(InfraError):
    """A workload id was referenced that the scheduler does not track."""
