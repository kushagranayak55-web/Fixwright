class CycleError(Exception):
    """Raised when packages cannot be ordered because of circular dependencies."""

    def __init__(self, nodes):
        self.nodes = sorted(nodes)
        super().__init__("circular dependency among: " + ", ".join(self.nodes))
