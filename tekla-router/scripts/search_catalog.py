# -*- coding: utf-8 -*-
"""Search Tekla API documentation in read-only SQLite mode and return compact directory candidates."""

import argparse

from _tekla_db import (
    KIND_LABELS,
    add_directory_arguments,
    add_version_argument,
    connect_db,
    directory_window,
    fts_tokens,
    print_directory_meta,
    resolve_query_version,
    run_cli,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("query", help="API name or English documentation keywords")
    add_version_argument(parser)
    add_directory_arguments(parser, include_contains=False)
    parser.set_defaults(limit=10)
    args = parser.parse_args()
    limit, offset = directory_window(args.limit, args.offset)
    tokens = fts_tokens(args.query)

    conn = connect_db()
    try:
        year, bit = resolve_query_version(conn, args.version)
        token_clauses = " AND ".join(
            "(s.name LIKE ? OR s.symbol_key LIKE ? OR coalesce(r.summary, '') LIKE ?)"
            for _ in tokens
        )
        token_params = []
        for t in tokens:
            pat = f"%{t}%"
            token_params.extend([pat, pat, pat])

        query_lower = args.query.strip().lower()
        matches = conn.execute(
            f"""
            SELECT s.id, s.parent_id, s.kind, s.name, s.symbol_key,
                   parent.symbol_key AS parent_key,
                   CASE
                       WHEN lower(s.name) = ? THEN 0
                       WHEN lower(s.name) LIKE ? THEN 1
                       WHEN lower(s.symbol_key) LIKE ? THEN 2
                       ELSE 3
                   END AS rank
            FROM symbols s
            JOIN revisions r ON r.symbol_id = s.id
            LEFT JOIN symbols parent ON parent.id = s.parent_id
            WHERE (r.version_mask & ?) != 0 AND {token_clauses}
            ORDER BY rank, length(s.name), s.symbol_key
            """,
            (query_lower, f"{query_lower}%", f"%{query_lower}%", bit, *token_params),
        ).fetchall()

        active_group_counts = {
            (
                int(row["parent_id"]) if row["parent_id"] is not None else None,
                int(row["kind"]),
                row["name"].casefold(),
            ): int(row["candidate_count"])
            for row in conn.execute(
                """
                SELECT s.parent_id, s.kind, s.name, count(*) AS candidate_count
                FROM symbols s
                WHERE EXISTS (
                    SELECT 1 FROM revisions r
                    WHERE r.symbol_id = s.id AND (r.version_mask & ?) != 0
                )
                GROUP BY s.parent_id, s.kind, s.name COLLATE NOCASE
                """,
                (bit,),
            )
        }
    finally:
        conn.close()

    groups: dict[tuple[int | None, int, str], dict[str, object]] = {}
    for row in matches:
        key = (
            int(row["parent_id"]) if row["parent_id"] is not None else None,
            int(row["kind"]),
            row["name"].casefold(),
        )
        if key not in groups:
            groups[key] = {
                "kind": int(row["kind"]),
                "name": row["name"],
                "symbol_key": row["symbol_key"],
                "parent_key": row["parent_key"],
                "candidate_count": active_group_counts.get(key, 1),
            }

    grouped_rows = list(groups.values())
    total = len(grouped_rows)
    page = grouped_rows[offset : offset + limit]
    print(f"Search directory for {args.query!r}")
    print_directory_meta(year=year, total=total, offset=offset, count=len(page))
    for row in page:
        kind = int(row["kind"])
        count = int(row["candidate_count"])
        parent = f" parent={row['parent_key']}" if row["parent_key"] else ""
        if count == 1:
            print(f"- {row['name']} ({KIND_LABELS[kind]}) [{row['symbol_key']}]{parent}")
        else:
            print(f"- {row['name']} ({KIND_LABELS[kind]}, overloads={count}){parent}")


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
