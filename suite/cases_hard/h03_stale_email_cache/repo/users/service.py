from users.emails import normalize


class UserService:
    def __init__(self, store, cache):
        self.store = store
        self.cache = cache

    def find_by_email(self, email):
        key = "email:" + normalize(email)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        user = self.store.get_by_email(email)
        if user is not None:
            self.cache.set(key, user)
        return user

    def update_email(self, user_id, new_email):
        user = self.store.set_email(user_id, new_email)
        self.cache.delete("user:" + str(user_id))
        return user
