from users.cache import Cache
from users.service import UserService
from users.store import UserStore


def make():
    store = UserStore()
    store.add(1, "alice@example.com")
    return UserService(store, Cache())


def test_find_by_email():
    assert make().find_by_email("alice@example.com")["id"] == 1


def test_old_email_no_longer_found():
    svc = make()
    svc.find_by_email("alice@example.com")  # warms the cache
    svc.update_email(1, "alice@new.com")
    assert svc.find_by_email("alice@example.com") is None


def test_new_email_found():
    svc = make()
    svc.find_by_email("alice@example.com")
    svc.update_email(1, "alice@new.com")
    assert svc.find_by_email("alice@new.com")["id"] == 1
