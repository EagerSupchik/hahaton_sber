"""Create a local password account with the two demonstration scenarios."""

import argparse
import secrets

from app.config import Settings
from app.store import Conflict, Store
from app.workspace import WorkspaceStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", action="store_true", help="Use the public local test credentials from README.")
    parser.add_argument("--email", help="Optional email for a new account. The default email is unique.")
    parser.add_argument("--name", default="Тестовый ученик", help="Display name.")
    args = parser.parse_args()
    if args.preset and args.email:
        parser.error("--preset and --email cannot be combined")
    email = "test@example.test" if args.preset else args.email or f"test-{secrets.token_hex(6)}@example.test"
    password = "ShagDemo-2026!" if args.preset else secrets.token_urlsafe(18)
    try:
        WorkspaceStore(Store(Settings.from_env().db_path)).create_test_account(args.name, email, password)
    except (Conflict, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Логин: {email}\nПароль: {password}")


if __name__ == "__main__":
    main()
