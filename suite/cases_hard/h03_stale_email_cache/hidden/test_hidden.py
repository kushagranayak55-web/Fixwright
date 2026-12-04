from users.cache import Cache
from users.service import UserService
from users.store import UserStore


def make():
    store = UserStore()
    store.add(1, "Bob@Example.com")
    store.add(2, "carol@example.com")
    return UserService(store, Cache())


def test_case_insensitive_old_email_cleared():
    svc = make()
    svc.find_by_email("bob@example.com")
    svc.update_email(1, "Bobby@Example.com")
    assert svc.find_by_email("BOB@EXAMPLE.COM") is None
    assert svc.find_by_email("bobby@example.COM")["id"] == 1


def test_other_users_unaffected():
    svc = make()
    svc.find_by_email("carol@example.com")
    svc.update_email(1, "bob@new.com")
    assert svc.find_by_email("carol@example.com")["id"] == 2


def test_update_to_same_email():
    svc = make()
    svc.find_by_email("bob@example.com")
    svc.update_email(1, "bob@example.com")
    assert svc.find_by_email("bob@example.com")["id"] == 1


def test_two_updates_in_a_row():
    svc = make()
    svc.find_by_email("bob@example.com")
    svc.update_email(1, "b1@x.com")
    svc.find_by_email("b1@x.com")
    svc.update_email(1, "b2@x.com")
    assert svc.find_by_email("b1@x.com") is None
    assert svc.find_by_email("b2@x.com")["id"] == 1
