"""EDITH — modular AI assistant backend with composable intelligence primitives."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from edith.sdk import EDITH, EdithSystem, MemoryHandle, SystemBuilder

__version__: str
__all__ = ["EDITH", "EdithSystem", "MemoryHandle", "SystemBuilder", "__version__"]

_SDK_EXPORTS = {"EDITH", "EdithSystem", "MemoryHandle", "SystemBuilder"}


def __getattr__(name: str) -> Any:
    """Load SDK exports and package version lazily for fast startup."""
    if name == "__version__":
        from importlib.metadata import PackageNotFoundError
        from importlib.metadata import version as _pkg_version

        try:
            value = _pkg_version("openjarvis")
        except PackageNotFoundError:  # pragma: no cover — uninstalled source tree
            value = "0.0.0+unknown"
        globals()["__version__"] = value
        return value

    if name not in _SDK_EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    from edith import sdk

    value = getattr(sdk, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | _SDK_EXPORTS | {"__version__"})
