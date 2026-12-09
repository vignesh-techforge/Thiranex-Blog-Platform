"""Run once:  python init_db.py   -> creates the SQLite database file and tables."""
import sqlite3

from config import Config
from database import init_db, list_tables


def main():
    try:
        init_db(Config.DATABASE_PATH)
        tables = list_tables(Config.DATABASE_PATH)
    except (sqlite3.Error, OSError) as err:
        print(f"Database error: {err}")
        return

    print(f"Database ready: {Config.DATABASE_PATH}")
    print("Tables:", ", ".join(tables))


if __name__ == "__main__":
    main()
