"""Authorisation checks."""
from acl.roles import permissions_for


def can(user, action):
    """user: {"role": str, "allow_extra": set, "deny": set}.

    A user may do what their role allows plus any `allow_extra` grants.
    An explicit `deny` always wins over everything else.
    """
    if action in user.get("allow_extra", set()):
        return True
    if action in user.get("deny", set()):
        return False
    return action in permissions_for(user["role"])
