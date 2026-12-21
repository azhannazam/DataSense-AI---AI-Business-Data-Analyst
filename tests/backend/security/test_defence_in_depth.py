"""With the guard bypassed, the engine itself still refuses (specification 12.2 layers 3 to 6)."""

import time

import duckdb
import pytest
from sqlalchemy.exc import IntegrityError

from app.db import write_session
from app.engine.base import _GUARD_KEY, QueryCancelled, QueryError, QueryTimeout, SafeSQL
from app.engine.duckdb_engine import engine
from app.models import AnalysisSession, Dataset, Question, SqlAttempt


def bypass(text):
    return SafeSQL(text, _GUARD_KEY)


@pytest.fixture
def path(data_dir):
    file = data_dir / "engine.duckdb"
    with duckdb.connect(str(file)) as con:
        con.execute("CREATE TABLE sales AS SELECT i AS id, i % 4 AS region FROM range(1000) t(i)")
    return file


@pytest.mark.parametrize("sql", [
    "DELETE FROM sales", "UPDATE sales SET region = 1", "INSERT INTO sales VALUES (1, 2)", "DROP TABLE sales",
    "CREATE TABLE x AS SELECT 1", "ALTER TABLE sales ADD COLUMN x INT",
])
def test_writes_fail(path, sql):
    before = path.read_bytes()
    with pytest.raises(QueryError):
        engine.run(path, bypass(sql), 10, 5)
    assert path.read_bytes() == before
    assert engine.internal(path, "SELECT count(*) FROM sales").column(0)[0].as_py() == 1000


def test_files_and_network_are_unreachable(path, tmp_path):
    secret = tmp_path / "secret.csv"
    secret.write_text("a,b\n1,TOPSECRET\n")
    for sql in (f"SELECT * FROM read_csv('{secret.as_posix()}')", f"SELECT * FROM '{secret.as_posix()}'",
                f"SELECT * FROM read_text('{secret.as_posix()}')", "SELECT * FROM glob('*')",
                "SELECT * FROM read_csv('http://127.0.0.1:9/x.csv')", "INSTALL httpfs", "LOAD httpfs",
                f"COPY sales TO '{(tmp_path / 'out.csv').as_posix()}'", f"ATTACH '{(tmp_path / 'o.db').as_posix()}' AS o"):
        with pytest.raises(QueryError) as error:
            engine.run(path, bypass(sql), 10, 5)
        assert "TOPSECRET" not in error.value.short and str(tmp_path) not in error.value.short
    assert not (tmp_path / "out.csv").exists() and not (tmp_path / "o.db").exists()


@pytest.mark.parametrize("sql", ["SET enable_external_access = true", "SET memory_limit = '50GB'", "SET threads = 64",
                                 "SET lock_configuration = false", "RESET enable_external_access"])
def test_configuration_is_locked(path, sql):
    with pytest.raises(QueryError):
        engine.run(path, bypass(sql), 10, 5)


def test_python_variables_are_not_readable(path):
    hidden = duckdb.from_query("SELECT 1 AS leak").arrow()  # noqa: F841 - DuckDB could find it by name
    with pytest.raises(QueryError):
        engine.run(path, bypass("SELECT * FROM hidden"), 10, 5)


SLOW = "SELECT count(*) FROM sales a, sales b, sales c, sales d WHERE a.id + b.id + c.id + d.id = -1"


def test_a_slow_query_is_interrupted(path):
    started = time.perf_counter()
    with pytest.raises(QueryTimeout):
        engine.run(path, bypass(SLOW), 10, 0.5)
    assert time.perf_counter() - started < 5


def test_a_query_can_be_cancelled(path):
    import threading

    with pytest.raises(QueryCancelled):
        engine.run(path, bypass(SLOW), 10, 20, on_start=lambda cancel: threading.Timer(0.3, cancel).start())


def test_memory_is_capped(path):
    with pytest.raises(QueryError):
        engine.run(path, bypass("SELECT list(a.id * 1000000 + b.id * 1000 + c.id) FROM sales a, sales b, sales c"), 10, 20)


def test_only_safe_sql_objects_are_accepted(path):
    with pytest.raises(TypeError):
        engine.run(path, "SELECT 1", 10, 5)


def test_the_database_refuses_an_executed_but_rejected_attempt(admin):
    with write_session() as db:
        dataset = Dataset(owner_id=1, name="d", original_filename="d.csv", file_type="CSV", sha256="x" * 64,
                          file_size_bytes=1, stored_path="x")
        db.add(dataset)
        db.flush()
        session = AnalysisSession(user_id=1, dataset_id=dataset.id)
        db.add(session)
        db.flush()
        question = Question(session_id=session.id, dataset_id=dataset.id, user_id=1, text="q")
        db.add(question)
        db.flush()
        db.add(SqlAttempt(question_id=question.id, attempt_no=1, origin="LLM", guard_status="REJECTED",
                          exec_status="SUCCEEDED"))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


# --- limits that must hold when DuckDB does not react (found by QA in Phase 3)


def chained(links):
    return "SELECT 1 AS a0" + "".join(f", a{i}+a{i} AS a{i + 1}" for i in range(links))


def grown(width):
    step = "x" * width
    return "SELECT length(" + "replace(" * 3 + "'x'" + f", 'x', '{step}')" * 3 + ") AS n"


def test_a_query_that_ignores_the_interrupt_is_ended(path):
    started = time.perf_counter()
    with pytest.raises(QueryTimeout):
        engine.run(path, bypass(chained(24)), 10, 1)
    assert time.perf_counter() - started < 10
    assert engine.run(path, bypass("SELECT 1 AS one"), 10, 5).table.to_pylist() == [{"one": 1}]


def test_memory_outside_duckdb_is_capped_and_the_application_does_not_grow(path):
    import psutil

    before = psutil.Process().memory_info().rss
    started = time.perf_counter()
    with pytest.raises(QueryError):
        engine.run(path, bypass(grown(1300)), 10, 20)
    assert time.perf_counter() - started < 25
    assert psutil.Process().memory_info().rss - before < 200 * 1024 * 1024


def test_stubborn_queries_do_not_block_the_next_ones(path):
    import threading

    def stubborn():
        with pytest.raises(QueryTimeout):
            engine.run(path, bypass(chained(24)), 10, 1)

    threads = [threading.Thread(target=stubborn) for _ in range(2)]
    for t in threads:
        t.start()
    time.sleep(0.3)
    assert engine.internal(path, "SELECT count(*) FROM sales").column(0)[0].as_py() == 1000  # the data browser
    assert engine.run(path, bypass("SELECT 1 AS one"), 10, 5).table.num_rows == 1
    for t in threads:
        t.join()


def test_the_query_process_does_not_inherit_secrets(path, monkeypatch):
    import psutil

    monkeypatch.setenv("SECRET_KEY", "do-not-pass-on")
    engine.close()
    engine.run(path, bypass("SELECT 1 AS one"), 10, 5)
    assert "SECRET_KEY" not in psutil.Process(engine._pool._idle[0]._process.pid).environ()


def test_an_enormous_result_is_refused(path):
    wide = ", ".join(f"repeat('x', 1900) AS t{i}" for i in range(20))
    with pytest.raises(QueryError, match="too large"):
        engine.run(path, bypass(f"SELECT {wide} FROM sales"), 10_000, 20)


def test_a_huge_text_is_cut(path):
    """Found by QA: six rows of 25 MB each kept the application busy for 47 seconds and grew its database."""
    table = engine.run(path, bypass("SELECT repeat('é', 20000000) AS t, 'short' AS s, NULL::VARCHAR AS n FROM sales LIMIT 2"), 10, 20).table
    assert [len(v) for v in table["t"].to_pylist()] == [2001, 2001] and table["t"][0].as_py().endswith("é…")
    assert table["s"].to_pylist() == ["short"] * 2 and table["n"].to_pylist() == [None] * 2
