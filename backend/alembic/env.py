from alembic import context
from sqlalchemy import create_engine, pool

from app.config import Settings
from app.models import Base
from app.knowledge import models as knowledge_models
from app.telephony import models as telephony_models

settings = Settings()
dsn = (settings.migration_database_url or settings.database_url).get_secret_value()


if context.is_offline_mode():
    context.configure(url=dsn, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(dsn, poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
