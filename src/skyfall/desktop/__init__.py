"""Optional Windows workspace. Keep CLI and server imports independent of Qt."""

import sys


def launch() -> int:
    if sys.platform != "win32":
        print("The desktop command is for Windows. On macOS, build the Swift app with make app.", file=sys.stderr)
        return 2
    try:
        from .window import main
    except ImportError as exc:
        print(
            f'Windows desktop needs Qt ({exc}). Run python -m pip install -e ".[desktop]" in the checkout.',
            file=sys.stderr,
        )
        return 2
    return main()
