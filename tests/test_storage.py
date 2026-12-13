from pathlib import Path

from read_with_me.storage import Storage


def test_deleting_a_book_cascades_to_rows_that_reference_it(tmp_path: Path) -> None:
    storage = Storage(tmp_path)
    try:
        # Stand-in for the chats/messages/artifacts tables later tickets add: they
        # declare book_id ... ON DELETE CASCADE and rely on Storage's connection
        # enforcing foreign keys (SQLite leaves them off unless asked).
        conn = storage._conn
        conn.execute(
            "CREATE TABLE notes (id INTEGER PRIMARY KEY, "
            "book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE)"
        )
        doomed = storage.add_book(title="Doomed", filename="d.pdf", page_count=1, has_text_layer=True)
        kept = storage.add_book(title="Kept", filename="k.pdf", page_count=1, has_text_layer=True)
        conn.executemany("INSERT INTO notes (book_id) VALUES (?)", [(doomed.id,), (kept.id,)])

        assert storage.delete_book(doomed.id) is True

        rows = conn.execute("SELECT book_id FROM notes").fetchall()
        assert rows == [(kept.id,)]
        assert storage.delete_book(doomed.id) is False
    finally:
        storage.close()
