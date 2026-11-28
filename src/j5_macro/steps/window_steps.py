"""Managing windows: the ``activate_window`` step and the ``activate`` option of a
``window: {title: ...}`` target, and the ``move_window`` and ``resize_window`` steps
(docs/contract.md, "Script format and step registry": windows).

j5 reads the screen and sends real input, so its target window must be on top. Both ways
ask the window manager to activate the window and then poll until it is the active
window or the timeout (5 s by default; the step's common ``timeout`` replaces it) ends
the wait with ``window_not_found`` (no such window) or ``window_not_active`` (the window
manager did not grant it). ``move_window`` and ``resize_window`` ask for a new client
area and poll until the window has exactly that geometry (``window_not_placed`` when the
window manager keeps another one: a minimum size, a snapped tile). Dry runs send nothing:
a step looks the window up once and describes what it would do; the option does nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from j5_macro.backends.base import WindowInfo
from j5_macro.protocol.errors import ErrorCode
from j5_macro.steps.checks import is_interpolated
from j5_macro.steps.images import dry_search, window_missing
from j5_macro.steps.positions import rect_list
from j5_macro.steps.spec import (
    ParamProblem,
    ParamSpec,
    ResultField,
    StepContext,
    StepError,
    StepSpec,
    StepType,
    parse_duration,
)

DEFAULT_ACTIVATE_TIMEOUT = "5s"


def _timeout(ctx: StepContext, params: Mapping[str, Any]) -> float:
    try:
        return parse_duration(params.get("timeout", DEFAULT_ACTIVATE_TIMEOUT)).sample(ctx.rng)
    except ValueError as exc:
        raise StepError(ErrorCode.VALIDATION_FAILED, str(exc), {"param": "timeout"}) from exc


def activate_window(ctx: StepContext, params: dict[str, Any]) -> dict[str, Any]:
    title = params["title"]
    if ctx.dry_run:
        return _dry(ctx, title, "bring the window whose title contains {title} to the front")
    window = ctx.vision.activate_window(title, timeout=_timeout(ctx, params))
    return _report(window)


def _report(window: WindowInfo) -> dict[str, Any]:
    return {"window": window.title, "bbox": rect_list(window.rect)}


def _dry(ctx: StepContext, title: str, what: str) -> dict[str, Any]:
    """One look for the window; ``what`` says what the step would do (``{title}`` is the
    quoted title)."""
    def unmet(looked: list[WindowInfo | None], when: str) -> StepError | None:
        return window_missing(title, when) if looked[0] is None else None

    looked = dry_search(ctx, f"window {title!r}",
                        lambda: [ctx.vision.find_window(title)], unmet)
    report: dict[str, Any] = {"dry_run": True}
    found = ""
    if looked is not None:
        window = looked[0]
        report["found"] = window is not None
        if window is not None:
            report.update(_report(window))
            found = f" (found {window.title!r})"
        else:
            found = " (not found)"
    report.setdefault("window", title)
    description = f"would {what.format(title=repr(title))}{found}"
    ctx.log("info", description)
    return {**report, "description": description}


def _geometry(params: Mapping[str, Any], names: tuple[str, str]) -> tuple[int, int]:
    values = []
    for name in names:
        value = params[name]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise StepError(ErrorCode.VALIDATION_FAILED, f"'{name}' must be a number",
                            {"param": name})
        values.append(round(value))
    return values[0], values[1]


def move_window(ctx: StepContext, params: dict[str, Any]) -> dict[str, Any]:
    title = params["title"]
    x, y = _geometry(params, ("x", "y"))
    if ctx.dry_run:
        return _dry(ctx, title, f"move the window whose title contains {{title}} to ({x}, {y})")
    window = ctx.vision.place_window(title, timeout=_timeout(ctx, params), position=(x, y))
    return _report(window)


def resize_window(ctx: StepContext, params: dict[str, Any]) -> dict[str, Any]:
    title = params["title"]
    width, height = _geometry(params, ("width", "height"))
    if width < 1 or height < 1:
        raise StepError(ErrorCode.VALIDATION_FAILED, "'width' and 'height' must be 1 or more",
                        {"param": "width" if width < 1 else "height"})
    if ctx.dry_run:
        return _dry(ctx, title, f"resize the window whose title contains {{title}} to "
                    f"{width}x{height}")
    window = ctx.vision.place_window(title, timeout=_timeout(ctx, params),
                                     size=(width, height))
    return _report(window)


def activate_requested(ctx: StepContext, params: Mapping[str, Any]) -> None:
    """Before a step runs: bring to the front every window its params name with
    ``activate: true`` (``window``, and the ``window`` of ``hover``, ``region``, ``from``
    and ``to``), once each, in the order they appear. Nothing in dry runs."""
    if ctx.dry_run:
        return
    done: set[str] = set()
    for title in _activations(params):
        if title not in done:
            done.add(title)
            ctx.vision.activate_window(title, timeout=_timeout(ctx, {}))


def _activations(value: Any, key: str = "") -> list[str]:
    """The titles of the ``window`` mappings with ``activate: true`` inside ``value``."""
    found: list[str] = []
    if isinstance(value, Mapping):
        if key == "window" and "activate" in value:
            activate = value["activate"]
            if not isinstance(activate, bool):
                raise StepError(ErrorCode.VALIDATION_FAILED,
                                "'window.activate' must be true or false",
                                {"param": "window.activate"})
            title = value.get("title")
            if activate and isinstance(title, str) and title:
                found.append(title)
        for name, item in value.items():
            found += _activations(item, name)
    elif isinstance(value, list):
        for item in value:
            found += _activations(item, key)
    return found


def check_activate_window(params: Mapping[str, Any]) -> list[ParamProblem]:
    title = params.get("title")
    if isinstance(title, str) and not is_interpolated(title) and not title:
        return [ParamProblem("title", "must not be empty")]
    return []


def check_resize_window(params: Mapping[str, Any]) -> list[ParamProblem]:
    problems = check_activate_window(params)
    for name in ("width", "height"):
        value = params.get(name)
        if isinstance(value, int | float) and not isinstance(value, bool) and value < 1:
            problems.append(ParamProblem(name, "must be 1 or more"))
    return problems


_TITLE = ParamSpec(name="title", type="string", required=True,
                   doc="Text the window's title contains (case-sensitive), as in a "
                       "step's window: {title: ...}.")
_PLACED_TIMEOUT = ParamSpec(
    name="timeout", type="duration", default=DEFAULT_ACTIVATE_TIMEOUT,
    doc="Give up after this long: window_not_found when no window matched, "
        "window_not_placed when the window manager did not apply the geometry; the "
        "step's common 'timeout' replaces it when set.")
_PLACED_RESULT = (
    ResultField(name="window", type="string",
                doc="The full title of the window, for window: {title: ...}."),
    ResultField(name="bbox", type="list", optional=True,
                doc="[x, y, width, height] of the window's client area after the change, "
                    "on the desktop."),
    ResultField(name="dry_run", type="boolean", optional=True,
                doc="True in dry runs, which only look the window up."),
    ResultField(name="description", type="string", optional=True,
                doc="Dry runs: what the step would do."),
    ResultField(name="found", type="boolean", optional=True,
                doc="Dry runs: whether a window matched (when the lookup could be made)."),
)

MOVE_WINDOW = StepType(StepSpec(
    name="move_window",
    doc="Move a window so that the top-left corner of its content area is at x/y on "
        "the desktop, keeping its size.",
    params=(
        _TITLE,
        ParamSpec(name="x", type="integer", required=True,
                  doc="Desktop x of the content area's left edge."),
        ParamSpec(name="y", type="integer", required=True,
                  doc="Desktop y of the content area's top edge."),
        _PLACED_TIMEOUT,
    ),
    result=_PLACED_RESULT,
), move_window)

RESIZE_WINDOW = StepType(StepSpec(
    name="resize_window",
    doc="Resize a window so that its content area is width x height pixels, keeping "
        "its top-left corner.",
    params=(
        _TITLE,
        ParamSpec(name="width", type="integer", required=True,
                  doc="Width of the content area in pixels."),
        ParamSpec(name="height", type="integer", required=True,
                  doc="Height of the content area in pixels."),
        _PLACED_TIMEOUT,
    ),
    result=_PLACED_RESULT,
), resize_window)

ACTIVATE_WINDOW = StepType(StepSpec(
    name="activate_window",
    doc="Bring the window whose title contains a text to the front and wait until it "
        "is the active window.",
    shorthand="title",
    params=(
        ParamSpec(name="title", type="string", required=True,
                  doc="Text the window's title contains (case-sensitive), as in a "
                      "step's window: {title: ...}."),
        ParamSpec(name="timeout", type="duration", default=DEFAULT_ACTIVATE_TIMEOUT,
                  doc="Give up after this long: window_not_found when no window matched, "
                      "window_not_active when the window manager did not grant it; the "
                      "step's common 'timeout' replaces it when set."),
    ),
    result=(
        ResultField(name="window", type="string",
                    doc="The full title of the window, for window: {title: ...}."),
        ResultField(name="bbox", type="list", optional=True,
                    doc="[x, y, width, height] of the window's client area, on the "
                        "desktop."),
        ResultField(name="dry_run", type="boolean", optional=True,
                    doc="True in dry runs, which only look the window up."),
        ResultField(name="description", type="string", optional=True,
                    doc="Dry runs: what the step would do."),
        ResultField(name="found", type="boolean", optional=True,
                    doc="Dry runs: whether a window matched (when the lookup could be "
                        "made)."),
    ),
), activate_window)
