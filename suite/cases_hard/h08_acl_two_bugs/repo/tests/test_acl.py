from acl.check import can
from acl.roles import permissions_for


def test_admin_inherits_read():
    assert can({"role": "admin"}, "read") is True


def test_editor_inherits_read():
    assert can({"role": "editor"}, "read") is True


def test_viewer_cannot_write():
    assert can({"role": "viewer"}, "write") is False


def test_deny_beats_grant():
    user = {"role": "viewer", "allow_extra": {"write"}, "deny": {"write"}}
    assert can(user, "write") is False


def test_extra_grant_works():
    assert can({"role": "viewer", "allow_extra": {"write"}}, "write") is True


def test_permissions_for_editor():
    assert permissions_for("editor") == {"read", "write"}
