"""Finding top-level windows by title on X11.

With a window manager that follows EWMH, ``_NET_CLIENT_LIST_STACKING`` (or
``_NET_CLIENT_LIST``) lists the application windows. Without one (bare Xvfb) or with an
older window manager, the root's children are walked: a child with ``WM_STATE`` is a
client window, otherwise it is a frame whose client is searched among its descendants.

The rectangle returned is the client area (inside the decorations) in root coordinates:
what scripts click into is the application's content, which keeps window-relative
coordinates stable when the theme or the window manager changes.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from Xlib import X, Xatom
from Xlib import error as xerror
from Xlib.display import Display
from Xlib.protocol import event as protocol_event
from Xlib.xobject.drawable import Window

from j5_macro.backends.base import Rect, WindowInfo

_MAX_DEPTH = 4


def find_window(display: Display, title: str) -> Rect | None:
    """The client area of the first visible top-level window whose title contains
    ``title`` (topmost first when the window manager reports stacking order)."""
    root = display.screen().root
    for window in _client_windows(display, root):
        try:
            if window.get_attributes().map_state != X.IsViewable:
                continue
            name = window_title(display, window)
            if name is None or title not in name:
                continue
            geometry = window.get_geometry()
            origin = root.translate_coords(window, 0, 0)
            return Rect(int(origin.x), int(origin.y), int(geometry.width),
                        int(geometry.height))
        except (xerror.BadWindow, xerror.BadDrawable, xerror.BadMatch):
            continue  # the window went away while we looked at it
    return None


def activate_window(display: Display, title: str) -> bool:
    """Ask the window manager (EWMH ``_NET_ACTIVE_WINDOW``, source indication 2: a
    pager, which window managers honour more readily than an application's request) to
    activate the first visible window whose title contains ``title``. False without
    such a window; True means the request was sent."""
    root = display.screen().root
    for window in _client_windows(display, root):
        try:
            if window.get_attributes().map_state != X.IsViewable:
                continue
            name = window_title(display, window)
            if name is None or title not in name:
                continue
            event = protocol_event.ClientMessage(
                window=window, client_type=display.get_atom("_NET_ACTIVE_WINDOW"),
                data=(32, [2, X.CurrentTime, 0, 0, 0]))
            root.send_event(event, event_mask=X.SubstructureRedirectMask
                            | X.SubstructureNotifyMask)
            display.sync()
            return True
        except (xerror.BadWindow, xerror.BadDrawable, xerror.BadMatch):
            continue  # the window went away while we looked at it
    return False


_STATIC_GRAVITY = 10
"""``_NET_MOVERESIZE_WINDOW`` gravity: the position is that of the client's top-left."""
_MOVERESIZE_FIELDS = 0xF << 8
"""x, y, width and height are all given."""
_SOURCE_PAGER = 2 << 12


def place_window(display: Display, title: str, rect: Rect) -> bool:
    """Give the first visible window whose title contains ``title`` the client area
    ``rect``: an EWMH ``_NET_MOVERESIZE_WINDOW`` request to the window manager (with
    static gravity, so the position is the client's, not its frame's), or, with no
    window manager to ask, the change itself. False without such a window; True means the
    request was made."""
    root = display.screen().root
    for window in _client_windows(display, root):
        try:
            if window.get_attributes().map_state != X.IsViewable:
                continue
            name = window_title(display, window)
            if name is None or title not in name:
                continue
            if _has_window_manager(display, root):
                flags = _STATIC_GRAVITY | _MOVERESIZE_FIELDS | _SOURCE_PAGER
                event = protocol_event.ClientMessage(
                    window=window, client_type=display.get_atom("_NET_MOVERESIZE_WINDOW"),
                    data=(32, [flags, rect.x, rect.y, rect.width, rect.height]))
                root.send_event(event, event_mask=X.SubstructureRedirectMask
                                | X.SubstructureNotifyMask)
            else:
                window.configure(x=rect.x, y=rect.y, width=rect.width, height=rect.height)
            display.sync()
            return True
        except (xerror.BadWindow, xerror.BadDrawable, xerror.BadMatch):
            continue  # the window went away while we looked at it
    return False


def _has_window_manager(display: Display, root: Window) -> bool:
    """Whether an EWMH window manager runs (``_NET_SUPPORTING_WM_CHECK`` on the root)."""
    atom = display.get_atom("_NET_SUPPORTING_WM_CHECK", only_if_exists=True)
    return atom != X.NONE and root.get_full_property(atom, X.AnyPropertyType) is not None


def window_active(display: Display, title: str) -> bool:
    """Whether ``_NET_ACTIVE_WINDOW`` of the root is a window whose title contains
    ``title``."""
    root = display.screen().root
    atom = display.get_atom("_NET_ACTIVE_WINDOW", only_if_exists=True)
    if atom == X.NONE:
        return False
    prop = root.get_full_property(atom, X.AnyPropertyType)
    if prop is None or prop.format != 32 or not len(prop.value):
        return False
    wid = int(prop.value[0])
    if wid == 0:
        return False
    try:
        name = window_title(display, display.create_resource_object("window", wid))
    except (xerror.BadWindow, xerror.BadDrawable, xerror.BadMatch):
        return False
    return name is not None and title in name


def list_windows(display: Display) -> list[WindowInfo]:
    """Every visible top-level window with a title, topmost first (when the window
    manager reports stacking order), with its client area in root coordinates."""
    root = display.screen().root
    found: list[WindowInfo] = []
    for window in _client_windows(display, root):
        try:
            if window.get_attributes().map_state != X.IsViewable:
                continue
            name = window_title(display, window)
            if not name:
                continue
            geometry = window.get_geometry()
            origin = root.translate_coords(window, 0, 0)
            found.append(WindowInfo(name, Rect(int(origin.x), int(origin.y),
                                               int(geometry.width), int(geometry.height))))
        except (xerror.BadWindow, xerror.BadDrawable, xerror.BadMatch):
            continue  # the window went away while we looked at it
    return found


def window_title(display: Display, window: Window) -> str | None:
    """``_NET_WM_NAME`` (UTF-8) or else ``WM_NAME``."""
    net_wm_name = display.get_atom("_NET_WM_NAME")
    text = _text_property(window, net_wm_name)
    if text:
        return text
    return _text_property(window, Xatom.WM_NAME)


def _text_property(window: Window, atom: int) -> str | None:
    prop = window.get_full_property(atom, X.AnyPropertyType)
    if prop is None or prop.format != 8:
        return None
    value: Any = prop.value
    raw = value.encode("latin-1") if isinstance(value, str) else bytes(value)
    raw = raw.rstrip(b"\0")
    display = window.display
    utf8 = display.get_atom("UTF8_STRING")
    if prop.property_type == utf8:
        return raw.decode("utf-8", errors="replace")
    if prop.property_type == Xatom.STRING:
        return raw.decode("latin-1")
    # COMPOUND_TEXT and others: ASCII-compatible; UTF-8 is the best plain decoding.
    return raw.decode("utf-8", errors="replace")


def _client_windows(display: Display, root: Window) -> Iterator[Window]:
    for list_name in ("_NET_CLIENT_LIST_STACKING", "_NET_CLIENT_LIST"):
        ids = _window_list(display, root, list_name)
        if ids:
            if list_name == "_NET_CLIENT_LIST_STACKING":
                ids = list(reversed(ids))  # topmost first
            for wid in ids:
                yield display.create_resource_object("window", wid)
            return
    wm_state = display.get_atom("WM_STATE")
    try:
        children = root.query_tree().children
    except xerror.XError:
        return
    for child in reversed(children):  # topmost first
        client = _find_client(child, wm_state, 0)
        yield client if client is not None else child


def _window_list(display: Display, root: Window, name: str) -> list[int]:
    atom = display.get_atom(name, only_if_exists=True)
    if atom == X.NONE:
        return []
    prop = root.get_full_property(atom, X.AnyPropertyType)
    if prop is None or prop.format != 32:
        return []
    return [int(wid) for wid in prop.value]


def _find_client(window: Window, wm_state: int, depth: int) -> Window | None:
    """The window carrying ``WM_STATE`` at or under ``window`` (a frame), if any."""
    try:
        if window.get_full_property(wm_state, X.AnyPropertyType) is not None:
            return window
        if depth >= _MAX_DEPTH:
            return None
        for child in window.query_tree().children:
            found = _find_client(child, wm_state, depth + 1)
            if found is not None:
                return found
    except (xerror.BadWindow, xerror.BadDrawable):
        return None
    return None
