import sqlite3

MAX_RETRIES = 1


def get_connection():
    return sqlite3.connect("shop.db")


def with_retry(operation):
    for attempt in range(MAX_RETRIES):
        try:
            return operation(get_connection())
        except sqlite3.OperationalError:
            if attempt == MAX_RETRIES - 1:
                raise
