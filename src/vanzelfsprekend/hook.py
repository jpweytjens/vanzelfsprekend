"""Per-axes state and the shared draw-hook backbone.

One draw hook per Axes dispatches to a registry of appliers, each a
callable ``applier(ax) -> bool`` returning whether it changed anything
this call. Concerns (the range frame, the labels, later marks) register
their applier by name; the hook ORs the results and requests a single
redraw when anything changed. The hooks of one figure act as one: a draw
runs every hooked axes' appliers before that redraw is requested, and at
most `MAX_REDRAWS` are requested in a row. This module knows nothing about
frames or labels.
"""

import traceback
import warnings
from collections.abc import Callable

from matplotlib.axes import Axes
from matplotlib.backend_bases import Event
from matplotlib.figure import Figure

_STATE_ATTR = "_vanzelfsprekend_state"
_REDRAWS_ATTR = "_vanzelfsprekend_redraws"

MAX_REDRAWS = 5
"""Redraws in a row the hook may ask for before it stops and warns.

Furniture is placed against drawn text, so a change can call for another
draw, and a layout engine answers each placement by resizing the axes. The
figures measured settle in two; the cap is what guarantees an end.
"""


def get_state(ax: Axes) -> dict | None:
    """Return the vanzelfsprekend state dict for `ax`, or `None`."""
    return getattr(ax, _STATE_ATTR, None)


def ensure_state(ax: Axes) -> dict:
    """Return `ax`'s vanzelfsprekend state, creating it and the draw hook once."""
    state = getattr(ax, _STATE_ATTR, None)
    if state is None:
        cid = ax.figure.canvas.mpl_connect("draw_event", _make_on_draw(ax))
        state = {"cid": cid, "appliers": {}}
        setattr(ax, _STATE_ATTR, state)
    return state


def add_applier(ax: Axes, name: str, fn: Callable[[Axes], bool]) -> None:
    """Register (or replace) the applier stored under `name`."""
    ensure_state(ax)["appliers"][name] = fn


def run_appliers(ax: Axes) -> bool:
    """Run every registered applier once now.

    Returns whether any applier reported a change. Does not swallow
    exceptions: errors surface on the enabling call so bugs are visible.
    """
    state = get_state(ax)
    if state is None:
        return False
    changed = False
    for fn in list(state["appliers"].values()):
        changed = fn(ax) or changed
    return changed


def drawing(ax: Axes) -> bool:
    """Whether `ax`'s appliers are running inside a draw, not at a call.

    An entry point runs the appliers once at the call, before the caller
    has finished setting the axes up; a check that only a finished figure
    can fail, such as a mark still missing, waits for a draw.
    """
    state = get_state(ax)
    return bool(state is not None and state.get("drawing"))


def _hooked_axes(figure: Figure) -> list[Axes]:
    """Every axes on `figure` carrying vanzelfsprekend state, in figure order.

    Walks into child axes, so an inset that was framed is found too.
    """
    found = []
    pending = list(figure.axes)
    while pending:
        ax = pending.pop(0)
        if get_state(ax) is not None:
            found.append(ax)
        # the stubs type child axes as the private base `Axes` descends from
        pending.extend(ax.child_axes)  # ty: ignore[invalid-argument-type]
    return found


def _run_in_draw(ax: Axes) -> bool:
    """Run `ax`'s appliers inside a draw, warning once instead of raising."""
    state = get_state(ax)
    if state is not None:
        state["drawing"] = True
    try:
        return run_appliers(ax)
    except Exception:
        if state is not None and not state.get("draw_warned"):
            state["draw_warned"] = True
            warnings.warn(
                "vanzelfsprekend: a draw-time frame update failed; the "
                "frame may be stale. Traceback:\n" + traceback.format_exc(),
                stacklevel=2,
            )
        return False
    finally:
        if state is not None:
            state["drawing"] = False


def _make_on_draw(ax: Axes) -> Callable[[Event], None]:
    # `Event`, not `DrawEvent`: matplotlib 3.10's `mpl_connect` stub takes a
    # plain `Callable[[Event], Any]`, so a `DrawEvent` handler is rejected
    # under contravariance. The body only needs `Event.canvas`.
    def _on_draw(event: Event) -> None:
        # The one redraw has to come after every axes on the figure has
        # updated: a backend that redraws at once (Agg, so every save)
        # would otherwise render the axes whose hooks have yet to run as
        # they stood. So the first hooked axes updates them all, and the
        # other axes' hooks stand down.
        hooked = _hooked_axes(event.canvas.figure)
        if not hooked or hooked[0] is not ax:
            return
        changed = False
        for member in hooked:
            changed = _run_in_draw(member) or changed
        figure = event.canvas.figure
        tally = figure.__dict__.setdefault(_REDRAWS_ATTR, {"row": 0, "warned": False})
        if not changed:
            tally["row"] = 0
            return
        if tally["row"] >= MAX_REDRAWS:
            # start over, so a later draw from outside is settled again
            tally["row"] = 0
            if not tally["warned"]:
                tally["warned"] = True
                warnings.warn(
                    f"vanzelfsprekend: the figure did not settle after "
                    f"{MAX_REDRAWS} redraws in a row, so the hook stopped "
                    "asking; the frame may be a step stale.",
                    stacklevel=2,
                )
            return
        tally["row"] += 1
        event.canvas.draw_idle()

    return _on_draw


def disconnect(ax: Axes) -> None:
    """Disconnect `ax`'s draw hook."""
    state = get_state(ax)
    if state is not None:
        ax.figure.canvas.mpl_disconnect(state["cid"])


def clear_state(ax: Axes) -> None:
    """Delete `ax`'s vanzelfsprekend state attribute if present."""
    if hasattr(ax, _STATE_ATTR):
        delattr(ax, _STATE_ATTR)
