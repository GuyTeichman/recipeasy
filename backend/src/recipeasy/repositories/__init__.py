"""Persistence: read and write domain values with plain sqlite3 and SQL (ADR-0002).

One module per aggregate. Each exposes plain functions that take a connection as their first
argument, take and return domain values (never `sqlite3.Row`), run every multi-statement write in
`db.transaction`, and report failures as `recipeasy.domain.errors` rather than sqlite3 exceptions.
"""
