"""Rebuild the SQLite search index and rule tags from immutable raw .eml.gz files."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from amayadori_messages.config import get_settings  # noqa: E402
from amayadori_messages.db import Database  # noqa: E402
from amayadori_messages.repository import MessageRepository  # noqa: E402
from amayadori_messages.storage import BlobStore  # noqa: E402


def main() -> int:
    settings = get_settings()
    repo = MessageRepository(Database(settings.db_path), BlobStore(settings.raw_dir, settings.attachments_dir))
    stats = repo.reindex_all()
    print(f"Reindex complete: {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
