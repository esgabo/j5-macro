"""Bringing windows to the front: the ``activate_window`` step and the ``activate``
option of a ``window: {title: ...}`` target (docs/contract.md, "Script format and step
registry": windows).

j5 reads the screen and sends real input, so its target window must be on top. Both ways
ask the window manager to activate the window and then poll until it is the active
window or the timeout (5 s by default; the step's common ``timeout`` replaces it) ends
the wait with ``window_not_found`` (no such window) or ``window_not_active`` (the window
manager did not grant it). Dry runs send nothing: the step looks the window up once and
describes what it would do; the option does nothing.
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
        return _dry(ctx, params, title)
    window = ctx.vision.activate_window(title, timeout=_timeout(ctx, params))
    return _report(window)


def _report(window: WindowInfo) -> dict[str, Any]:
    return {"window": window.title, "bbox": rect_list(window.rect)}


def _dry(ctx: StepContext, params: Mapping[str, Any], title: str) -> dict[str, Any]:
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
    description = (f"would bring the window whose title contains {title!r} to the front"
                   f"{found}")
    ctx.log("info", description)
    return {**report, "description": description}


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
