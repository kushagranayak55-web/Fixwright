from users.emails import normalize


class UserStore:
    def __init__(self):
        self._users = {}

    def add(self, user_id, email):
        self._users[user_id] = {"id": user_id, "email": email}
        return dict(self._users[user_id])

    def get(self, user_id):
        user = self._users.get(user_id)
        return dict(user) if user else None

    def get_by_email(self, email):
        wanted = normalize(email)
        for user in self._users.values():
            if normalize(user["email"]) == wanted:
                return dict(user)
        return None

    def set_email(self, user_id, new_email):
        self._users[user_id]["email"] = new_email
        return dict(self._users[user_id])
