"""`python -m rewind_tree` is the same as the command `rewind-tree`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
