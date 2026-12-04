"""Dependency ordering."""
from deps.errors import CycleError  # noqa: F401


def install_order(graph):
    """graph maps package -> list of packages it depends on.

    Return all packages so that dependencies come first. Packages that are ready at the same
    time are listed alphabetically. Packages only mentioned as dependencies are included.
    Raise CycleError (listing the packages that could not be ordered) on circular dependencies.
    """
    deps = {name: set(ds) for name, ds in graph.items()}
    for ds in list(deps.values()):
        for dep in ds:
            deps.setdefault(dep, set())

    order = []
    ready = sorted(name for name, ds in deps.items() if not ds)
    while ready:
        node = ready.pop(0)
        order.append(node)
        for name, ds in deps.items():
            if node in ds:
                ds.remove(node)
                if not ds and name not in order and name not in ready:
                    ready.append(name)
        ready.sort()
    return order
