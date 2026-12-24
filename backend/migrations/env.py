import sys
from contextlib import nullcontext
from pathlib import Path

from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import engine, settings
from app.models import Base


if context.is_offline_mode():
    context.configure(url=settings.database_url, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
else:
    # Migration tests supply a connection scoped to a temporary schema.
    supplied = context.config.attributes.get("connection")
    with (nullcontext(supplied) if supplied is not None else engine.connect()) as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()
