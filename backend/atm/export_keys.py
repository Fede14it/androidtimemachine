"""Print the password of every repository: `python -m atm.export_keys`.

With them, restic alone can read the backups if this server and its database are gone. Keep them offline.
"""

from sqlalchemy import select

from atm.db import session_scope
from atm.models import Device, Repository
from atm.security import decrypt_secret


def main() -> None:
    with session_scope() as db:
        rows = db.execute(select(Device.name, Repository).join(Repository.device).order_by(Device.name))
        for name, repository in rows:
            print(f"{name}\t{repository.path}\t{decrypt_secret(repository.password_encrypted)}")


if __name__ == "__main__":
    main()
