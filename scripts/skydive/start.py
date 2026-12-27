"""Start the local RUABench console, or use --check to inspect network and paths."""

import runpy
import sys

if __name__ == "__main__":
    if sys.version_info < (3, 9):
        sys.exit("Please install Python 3.9 or later.")
    module = f"{__package__}.app.server.console" if __package__ else "app.server.console"
    try:
        runpy.run_module(module, run_name="__main__")
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"Could not start the console. {exc}", file=sys.stderr)
        sys.exit(1)
