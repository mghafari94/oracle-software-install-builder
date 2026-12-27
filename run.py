import sys


def self_check(report):
    """Load everything the program only imports later (the SSH libraries) and write the outcome to a file."""
    try:
        import paramiko  # noqa: F401
        import osib.gui  # noqa: F401
        result, code = "ok", 0
    except Exception:
        import traceback
        result, code = traceback.format_exc(), 1
    with open(report, "w", encoding="utf-8") as f:
        f.write(result)
    return code


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--self-check":
        sys.exit(self_check(sys.argv[2]))
    from osib.gui import main
    sys.exit(main())
