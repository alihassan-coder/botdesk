"""Does the database in DATABASE_URL_DIRECT (or DATABASE_URL) answer? For deploy.yml, before it migrates.

Its log is public: this never prints an address, a name or the database's own words, only what kind of
problem it is. Exit 1: it doesn't answer.
"""

import os
import re
import sys
import time

import psycopg

TRIES = 3


def problem(error: Exception) -> str:
    said = str(error).lower()
    if "quota" in said:
        return "its provider says the account or project is over its quota (Neon: Billing, Change plan)"
    if "password" in said or "authentication" in said:
        return "it refused the sign-in (the DATABASE_URL secrets may be old)"
    if "timeout" in said or "timed out" in said:
        return "it didn't answer in time"
    return f"it can't be reached ({type(error).__name__})"


def main() -> int:
    url = os.environ.get("DATABASE_URL_DIRECT") or os.environ.get("DATABASE_URL") or ""
    url = re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql://", url.strip())
    found = "there is no address for it"
    for attempt in range(TRIES if url else 0):
        if attempt:
            time.sleep(5)
        try:
            with psycopg.connect(url, connect_timeout=25) as connection:
                connection.execute("select 1")
            print("The database answers.")
            return 0
        except Exception as error:  # whatever it is, its words may hold the address
            found = problem(error)
    print(f"::error::Nothing was deployed or changed: the live database doesn't answer, {found}.")
    print("Run this workflow again (Actions, Deploy, Run workflow) once it does.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
