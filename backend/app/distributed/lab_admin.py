"""Grant local lab access from an explicitly designated development container."""

import argparse
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import build_engine
from app.models import LabOperator, User
from app.services.lab import designated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("grant", "revoke"))
    parser.add_argument("user_id", type=UUID)
    options = parser.parse_args()
    settings = Settings()
    if not settings.lab_enabled:
        parser.error("This service does not have lab mode enabled.")
    engine = build_engine(settings.sqlalchemy_url())
    with Session(engine) as db, db.begin():
        if not designated(db, settings) or db.get(User, options.user_id) is None:
            parser.error("Use an existing account on the designated flowforge_lab database.")
        operator = db.get(LabOperator, options.user_id)
        if options.operation == "grant" and operator is None:
            db.add(LabOperator(user_id=options.user_id))
        if options.operation == "revoke" and operator is not None:
            db.delete(operator)
    engine.dispose()


if __name__ == "__main__":
    main()
