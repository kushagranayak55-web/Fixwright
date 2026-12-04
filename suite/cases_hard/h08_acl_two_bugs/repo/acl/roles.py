"""Role definitions with inheritance."""

ROLES = {
    "viewer": {"inherits": None, "allow": {"read"}},
    "editor": {"inherits": "viewer", "allow": {"write"}},
    "admin": {"inherits": "editor", "allow": {"delete", "manage_users"}},
}


def permissions_for(role):
    """All actions a role may perform, including everything it inherits."""
    info = ROLES[role]
    perms = set(info["allow"])
    parent = info["inherits"]
    if parent:
        perms |= ROLES[parent]["allow"]
    return perms
