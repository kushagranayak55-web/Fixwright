from acl.check import can
from acl.roles import permissions_for


def test_admin_has_everything():
    assert permissions_for("admin") == {"read", "write", "delete", "manage_users"}


def test_deny_beats_role_permission():
    assert can({"role": "admin", "deny": {"delete"}}, "delete") is False
    assert can({"role": "admin", "deny": {"delete"}}, "read") is True


def test_viewer_limits():
    assert can({"role": "viewer"}, "delete") is False
    assert can({"role": "viewer"}, "manage_users") is False


def test_unknown_action_false():
    assert can({"role": "admin"}, "fly") is False


def test_deny_and_extra_on_different_actions():
    user = {"role": "viewer", "allow_extra": {"write"}, "deny": {"read"}}
    assert can(user, "write") is True
    assert can(user, "read") is False
