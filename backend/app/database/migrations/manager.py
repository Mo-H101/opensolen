import logging

from app.database.database import get_connection
from app.database.migrations.v001_initial import migrate as migrate_v001
from app.database.migrations.v002_regeneration import migrate as migrate_v002
from app.database.migrations.v003_knowledge import migrate as migrate_v003
from app.database.migrations.v004_file_hash import migrate as migrate_v004
from app.database.migrations.v005_files import migrate as migrate_v005
from app.database.migrations.v006_knowledge_file_id import migrate as migrate_v006
from app.database.migrations.v007_knowledge_source_refactor import (
    migrate as migrate_v007,
)
from app.database.migrations.v009_tools_and_meta import (
    migrate as migrate_v009,
)
from app.database.migrations.v010_notebooks_and_retention import (
    migrate as migrate_v010,
)
from app.database.migrations.v011_tasks import migrate as migrate_v011
from app.database.migrations.v012_indexes import migrate as migrate_v012
from app.database.migrations.v013_fts5_search import migrate as migrate_v013
from app.database.migrations.v014_message_images import migrate as migrate_v014
from app.database.migrations.v015_message_branching import migrate as migrate_v015
from app.database.migrations.v016_message_metadata import migrate as migrate_v016
from app.database.migrations.v017_incognito_and_memory_suppression import (
    migrate as migrate_v017,
)
from app.database.migrations.v018_conversation_browser_state import (
    migrate as migrate_v018,
)

logger = logging.getLogger("opensolen.migrations")

MIGRATIONS = [
    (1, migrate_v001),
    (2, migrate_v002),
    (3, migrate_v003),
    (4, migrate_v004),
    (5, migrate_v005),
    (6, migrate_v006),
    (7, migrate_v007),
    (9, migrate_v009),
    (10, migrate_v010),
    (11, migrate_v011),
    (12, migrate_v012),
    (13, migrate_v013),
    (14, migrate_v014),
    (15, migrate_v015),
    (16, migrate_v016),
    (17, migrate_v017),
    (18, migrate_v018),
]

LATEST_DATABASE_VERSION = MIGRATIONS[-1][0]


def get_database_version(cursor) -> int:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER NOT NULL
        )
        """
    )

    cursor.execute(
        """
        SELECT version
        FROM schema_version
        LIMIT 1
        """
    )

    row = cursor.fetchone()

    if row is None:
        cursor.execute(
            """
            INSERT INTO schema_version (version)
            VALUES (0)
            """
        )
        return 0

    return row["version"]


def set_database_version(cursor, version: int) -> None:
    cursor.execute(
        """
        UPDATE schema_version
        SET version = ?
        """,
        (version,),
    )


def migrate() -> None:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        current_version = get_database_version(cursor)

        if current_version >= LATEST_DATABASE_VERSION:
            logger.info("Database is already up to date (v%03d).", current_version)
            return

        for version, migration in MIGRATIONS:
            if current_version < version:
                logger.info("Applying migration v%03d...", version)
                migration(cursor)
                set_database_version(cursor, version)
                logger.info("Migration v%03d applied.", version)

        conn.commit()
        logger.info("Database migration completed (v%03d).", LATEST_DATABASE_VERSION)
    finally:
        conn.close()
