"""The database is one shared SQLite connection; worker threads and the event loop all read and write it."""
import threading

from app.db import Database


def test_many_threads_can_read_and_write_one_database(tmp_path):
    db = Database(tmp_path / "t.db")
    db.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL)")
    for i in range(50):
        db.execute("INSERT INTO t (name) VALUES (?)", (f"row {i}",))
    errors: list[Exception] = []

    def work(n: int):
        try:
            for i in range(100):
                assert db.row("SELECT name FROM t WHERE id = ?", (1 + i % 50,)) is not None
                assert len(db.rows("SELECT * FROM t")) >= 50
                if i % 20 == 0:
                    db.execute("INSERT INTO t (name) VALUES (?)", (f"thread {n} {i}",))
        except Exception as e:                  # InterfaceError, ProgrammingError, a missing row
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(db.rows("SELECT * FROM t")) == 50 + 12 * 5
    db.close()
