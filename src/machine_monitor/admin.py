"""Manage devices and operators from the command line. There is no admin page to attack.

    uv run python -m machine_monitor.admin add-device "Compressor 7"
    uv run python -m machine_monitor.admin add-operator "Asha" --device 7

It works on the database in DATABASE_URL, with the SECRET_KEY the service uses.
"""

import argparse

from machine_monitor.database import make_engine
from machine_monitor.keys import add_device, add_operator
from machine_monitor.settings import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage devices and operators")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("add-device", help="add a device and print its key").add_argument("name")
    person = commands.add_parser("add-operator", help="add a person and print their key")
    person.add_argument("name")
    person.add_argument("--device", type=int, help="only this device, instead of all of them")
    args = parser.parse_args()
    settings = Settings()
    with make_engine(settings.database_url).begin() as conn:
        if args.command == "add-device":
            number, key = add_device(conn, settings.secret_key, args.name)
            print(f"Added device {number}.")
        else:
            key = add_operator(conn, settings.secret_key, args.name, args.device)
            print(f"Added {args.name}.")
    print(f"The key, shown only this once:\n{key}")


if __name__ == "__main__":
    main()
