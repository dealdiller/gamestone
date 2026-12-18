from alembic import context
from sqlalchemy import text

from app.db.base_setup import Base, engine

if context.is_offline_mode():
    context.configure(dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(78190124)"))
        context.configure(connection=connection, target_metadata=Base.metadata)
        context.run_migrations()
