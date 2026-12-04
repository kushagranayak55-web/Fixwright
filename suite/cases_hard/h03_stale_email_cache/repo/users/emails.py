def normalize(email):
    """Emails are case-insensitive and ignore surrounding spaces."""
    return email.strip().lower()
