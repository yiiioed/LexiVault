from argon2 import PasswordHasher


def password_hasher():
    return PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
