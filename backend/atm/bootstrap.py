"""First administrator. Run `python -m atm.bootstrap USERNAME` to create one or reset its password."""

import getpass
import logging
import sys

from sqlalchemy import select

from atm import sessions
from atm.config import get_settings
from atm.db import session_scope
from atm.models import Role, User
from atm.security import hash_password

log = logging.getLogger(__name__)


def ensure_admin() -> None:
    """Create the administrator named in the environment, only while there are no users at all."""
    settings = get_settings()
    if not settings.admin_username or not settings.admin_password:
        return
    with session_scope() as db:
        if db.scalar(select(User.id).limit(1)):
            return
        password = hash_password(settings.admin_password.get_secret_value())
        db.add(User(username=settings.admin_username, password_hash=password, role=Role.ADMIN))
        log.info("administrator %s created", settings.admin_username)


def main() -> None:
    username = sys.argv[1]
    password = getpass.getpass("Nuova password (almeno 12 caratteri): ")
    if len(password) < 12:
        raise SystemExit("Password troppo corta")
    with session_scope() as db:
        user = db.scalar(select(User).where(User.username == username))
        if user is None:
            user = User(username=username)
            db.add(user)
        user.password_hash, user.role, user.active = hash_password(password), Role.ADMIN, True
        db.flush()
        sessions.revoke_all(db, user_id=user.id)
    print(f"Amministratore {username} pronto.")


if __name__ == "__main__":
    main()
