"""Ergonomic zones: where in an app a control lives, independent of screen size.

The position is only used for this decision and is never stored.
"""

from __future__ import annotations

ZONES = (
    "top_menubar_or_ribbon",
    "left_browser_or_tree",
    "center_primary_workspace",
    "right_inspector_or_properties",
    "bottom_timeline_or_terminal",
    "floating_modal_or_dropdown",
)
SHORT = {
    "top_menubar_or_ribbon": "Ribbon",
    "left_browser_or_tree": "Browser",
    "center_primary_workspace": "Workspace",
    "right_inspector_or_properties": "Inspector",
    "bottom_timeline_or_terminal": "Timeline",
    "floating_modal_or_dropdown": "Popup",
}
_TOP_TYPES = {"MenuBarControl", "ToolBarControl", "TabItemControl", "TitleBarControl"}
_LEFT_TYPES = {"TreeControl", "TreeItemControl"}
_POPUP_TYPES = {"MenuControl", "ToolTipControl"}


def classify(
    rx: float,
    ry: float,
    *,
    control_type: str = "",
    popup: bool = False,
    ancestors: tuple[str, ...] = (),
) -> str:
    """rx, ry: the point inside the app window, 0..1 from its top-left corner."""
    path = " ".join(ancestors).lower()
    if popup or control_type in _POPUP_TYPES or "popup" in path or "dropdown" in path:
        return "floating_modal_or_dropdown"
    if ry < 0.12 or "ribbon" in path or (control_type in _TOP_TYPES and ry < 0.3):
        return "top_menubar_or_ribbon"
    if ry > 0.86 or any(
        w in path
        for w in ("timeline", "terminal", "status bar", "statusbar", "console")
    ):
        return "bottom_timeline_or_terminal"
    if rx < 0.2 or control_type in _LEFT_TYPES:
        return "left_browser_or_tree"
    if rx > 0.8 or any(w in path for w in ("properties", "inspector")):
        return "right_inspector_or_properties"
    return "center_primary_workspace"


def zone_box(zone: str, win: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """The part of a window (left, top, right, bottom) a zone covers, with some overlap,
    for searching at run time. A popup can be anywhere: the whole window."""
    l, t, r, b = win
    w, h = r - l, b - t
    frac = {
        "top_menubar_or_ribbon": (0, 0, 1, 0.32),
        "left_browser_or_tree": (0, 0.05, 0.32, 1),
        "center_primary_workspace": (0.12, 0.08, 0.88, 0.92),
        "right_inspector_or_properties": (0.68, 0.05, 1, 1),
        "bottom_timeline_or_terminal": (0, 0.7, 1, 1),
    }.get(zone, (0, 0, 1, 1))
    return (
        int(l + frac[0] * w),
        int(t + frac[1] * h),
        int(l + frac[2] * w),
        int(t + frac[3] * h),
    )


def badge(zone: str, label: str, clicks: int = 1, gesture: str = "click") -> str:
    """The live HUD badge, e.g. "[Ribbon: Create > Extrude] • 2x"."""
    tail = (
        f" • {clicks}x"
        if gesture == "click" and clicks > 1
        else ""
        if gesture == "click"
        else f" • {gesture}"
    )
    return f"[{SHORT.get(zone, 'Workspace')}: {label or '?'}]{tail}"
