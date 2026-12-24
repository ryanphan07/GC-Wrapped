"""`python -m gcwrapped.serve.check`, run inside the serve container: can a page load read its data
and record its visit, as gcw_serve with the container's own password?

Prints one word, `ok` or `failed`, and exits 0 either way. No exception text: it can hold a host or
a user name.
"""

from gcwrapped.config import ServeSettings
from gcwrapped.serve import access


def main() -> None:
    try:
        access.check(ServeSettings().serve_database_url())
    except Exception:
        print("failed")
    else:
        print("ok")


if __name__ == "__main__":
    main()
