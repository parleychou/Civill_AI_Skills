# -*- coding: utf-8 -*-
import argparse
import sqlite3


def main():
    parser = argparse.ArgumentParser(description="Inspect selected tables from a YDB/SQLite database")
    parser.add_argument("db_path")
    parser.add_argument("tables", nargs="+")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()

    db = sqlite3.connect(args.db_path)
    try:
        cur = db.cursor()
        for table in args.tables:
            print("TABLE", table)
            print("COLUMNS", cur.execute(f"PRAGMA table_info({table})").fetchall())
            print("ROWS", cur.execute(f"SELECT * FROM {table} LIMIT {int(args.limit)}").fetchall())
    finally:
        db.close()


if __name__ == "__main__":
    main()
