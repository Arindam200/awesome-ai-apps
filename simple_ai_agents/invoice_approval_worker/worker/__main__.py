"""Explicit setup or one approved calculation. Run from the package's parent."""

import argparse
import sqlite3

from .jobs import Jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "work"))
    parser.add_argument("database")
    args = parser.parse_args()
    try:
        jobs = Jobs(args.database)
    except ValueError as error:
        raise SystemExit(str(error)) from None

    if args.command == "init":
        try:
            jobs.init()
        except FileExistsError:
            raise SystemExit(
                "Path already exists. Nothing changed. Use init only for a new queue."
            ) from None
        except OSError:
            raise SystemExit(
                "Cannot create the queue. Check the parent directory and write access."
            ) from None
        except sqlite3.Error:
            raise SystemExit(
                "Queue setup did not finish. Keep the file and check the directory "
                "and disk before proceeding."
            ) from None
        print("Created the queue.")
        return

    try:
        saved = jobs.work_one()
        blocked = not saved and jobs.has_other_pending()
    except sqlite3.Error as error:
        if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN:
            raise SystemExit(
                "Cannot open the queue. Check the app's original absolute path and permissions. "
                "Do not run init to recover existing jobs."
            ) from None
        raise SystemExit(
            "Could not confirm the result. Check the original queue and the saved "
            "receipt before running more work. Do not run init to recover existing jobs."
        ) from None
    if saved:
        print("Saved a result.")
    elif blocked:
        raise SystemExit(
            "Approved work is pending under another calculation revision. "
            "Run work on this queue from the original reviewed release. "
            "Keep the exact bytes of calculation.py, including line endings. "
            "Do not run init, edit the queue or approve the work again."
        )
    else:
        print("No pending jobs for this calculation revision.")


if __name__ == "__main__":
    main()
