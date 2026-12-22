from alembic import context

from app import models  # noqa: F401  (jadvallarni ro'yxatga oladi)
from app.db import Base, engine

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()