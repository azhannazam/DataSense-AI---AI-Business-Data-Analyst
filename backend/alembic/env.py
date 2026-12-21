from alembic import context

from app.config import get_config
from app.db import make_engine

config = context.config


def run() -> None:
    engine = config.attributes.get("engine") or make_engine(get_config().db_path)
    with engine.connect() as connection:
        context.configure(connection=connection, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


run()
