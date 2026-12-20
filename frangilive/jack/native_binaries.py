import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[2]


def native_root() -> Path:
    """
    The folder holding `native/`: the repository when run from source (`make -C native` builds the binaries
    there), the bundle folder when frozen by PyInstaller (the release adds them with
    `--add-binary 'native/<binary>:native'`).
    """
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return _SOURCE_ROOT


def native_binary(name: str) -> Path:
    return native_root() / "native" / name
