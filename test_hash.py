import bcrypt
hash_in_db = b"$2b$12$K.z890F0B1W0cCYzYm7CgO77e8U3G3tKz8mY9jD0tLq1Xn.1fG/O."
print(bcrypt.checkpw(b"admin123", hash_in_db))
