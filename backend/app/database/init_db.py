from app.database.migrations.manager import migrate


def init_db() -> None:
    migrate()
