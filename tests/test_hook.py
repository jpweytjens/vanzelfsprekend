import io
import warnings

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pytest

import vanzelfsprekend as vzs
from vanzelfsprekend.hook import MAX_REDRAWS, add_applier, get_state


def _boom(ax):
    raise RuntimeError("boom")


def test_draw_time_failure_warns_once_and_does_not_propagate():
    fig, ax = plt.subplots()
    ax.plot([0, 1, 2], [0, 1, 4])
    vzs.range_frame(ax)
    add_applier(ax, "boom", _boom)  # a concern whose applier fails on draw

    with pytest.warns(UserWarning, match="draw-time") as record:  # noqa: PT031
        fig.canvas.draw()  # first draw: warns, does not raise
        fig.canvas.draw()  # second draw: silent

    assert len(record) == 1
    assert get_state(ax)["draw_warned"] is True
    plt.close(fig)


def _rendered(fig):
    buffer = io.BytesIO()
    fig.savefig(buffer, format="rgba")
    return np.frombuffer(buffer.getvalue(), dtype=np.uint8).copy()


def _three_labelled_panels(fig, axes):
    x = np.linspace(0, 4 * np.pi, 200)
    for ax in axes:
        ax.plot(x, 8.7 * np.sin(x))
        vzs.apply(ax)
        vzs.secondary_frame(ax, (np.rad2deg, np.deg2rad))
        vzs.xlabel(ax, "phase (deg)", where="top")
        vzs.ylabel(ax, "voltage (V)")


def test_first_save_of_several_panels_is_already_settled():
    # Each panel's furniture is placed in the draw hook, which asks for one
    # redraw. Every panel has to be placed before that redraw, or the first
    # save shows the later panels where they stood before the draw.
    fig, axes = plt.subplots(1, 3, figsize=(12, 3))
    _three_labelled_panels(fig, axes)
    first = _rendered(fig)
    second = _rendered(fig)
    assert np.array_equal(first, second)
    plt.close(fig)


def test_first_save_settles_panels_in_subfigures_and_insets():
    fig = plt.figure(figsize=(12, 3))
    left, right = fig.subfigures(1, 2)
    axes = [left.subplots(), right.subplots()]
    axes.append(axes[1].inset_axes([0.6, 0.6, 0.35, 0.35]))
    _three_labelled_panels(fig, axes)
    first = _rendered(fig)
    second = _rendered(fig)
    assert np.array_equal(first, second)
    plt.close(fig)


def test_a_failing_panel_does_not_stop_the_others_settling():
    fig, (broken, sound) = plt.subplots(1, 2)
    for ax in (broken, sound):
        ax.plot([0, 1], [0, 1])
        vzs.apply(ax)

    ran = []
    add_applier(broken, "boom", _boom)
    add_applier(sound, "spy", lambda ax: bool(ran.append(ax)))
    with pytest.warns(UserWarning, match="draw-time frame update failed"):
        fig.canvas.draw()
    assert sound in ran
    plt.close(fig)


def _redraws_until_quiet(fig, limit=50):
    """Count the redraws the hook asks for, served one by one as a window does."""
    queued = []
    fig.canvas.draw_idle = lambda *args, **kwargs: queued.append(True)
    fig.canvas.draw()
    for count in range(limit):
        if not queued:
            return count
        queued.clear()
        fig.canvas.draw()
    return None


@pytest.mark.parametrize("layout", ["constrained", "compressed", "tight"])
@pytest.mark.filterwarnings("ignore:constrained_layout not applied")
def test_hook_goes_quiet_under_a_layout_engine(layout):
    # A layout engine resizes the axes around the furniture on every draw,
    # and the furniture is then placed against the resized axes. The two
    # must stop once the corrections are too small to see, or a window
    # redraws for ever.
    fig, axes = plt.subplots(2, 3, figsize=(10.6, 5.4), layout=layout)
    x = np.linspace(0, 4 * np.pi, 400)
    for ax in axes.flat:
        ax.plot(x, 8.7 * np.sin(x))
        vzs.apply(ax)
        vzs.secondary_frame(ax, (np.rad2deg, np.deg2rad))
        vzs.xlabel(ax, "phase (deg)", where="top")
        vzs.xlabel(ax, "phase (rad)")
        # long enough to set the left margin the engine reserves
        vzs.ylabel(ax, "resistor voltage (V)")
    assert _redraws_until_quiet(fig) is not None
    plt.close(fig)


@pytest.mark.parametrize("place", ["above", "beside"])
def test_an_invisible_shift_of_the_axes_asks_for_no_redraw(place):
    # Rounding noise in the axes box, as a layout engine leaves on every
    # draw, moves each label's computed place by far less than a pixel.
    fig, ax = plt.subplots()
    ax.plot([0, 1, 2], [0, 1, 4])
    vzs.apply(ax)
    vzs.secondary_frame(ax, (np.rad2deg, np.deg2rad))
    vzs.xlabel(ax, "degrees", where="top")
    vzs.xlabel(ax, "radians")
    vzs.ylabel(ax, "a long y label (unit)", place=place)
    assert _redraws_until_quiet(fig) is not None
    box = ax.get_position()
    ax.set_position([box.x0, box.y0, box.width * (1 + 1e-9), box.height * (1 + 1e-9)])
    assert _redraws_until_quiet(fig) == 0
    plt.close(fig)


def test_redraws_stop_at_the_cap_and_warn_once():
    # An updater that never reports itself settled must not keep a window
    # redrawing for ever, whatever the reason it never settles.
    fig, ax = plt.subplots()
    ax.plot([0, 1, 2], [0, 1, 4])
    vzs.apply(ax)
    add_applier(ax, "restless", lambda _ax: True)
    with pytest.warns(UserWarning, match="did not settle") as record:  # noqa: PT031
        assert _redraws_until_quiet(fig) == MAX_REDRAWS
        # a later draw from outside gets the full allowance again, silently
        assert _redraws_until_quiet(fig) == MAX_REDRAWS
    assert len(record) == 1
    plt.close(fig)


def test_a_figure_that_settles_keeps_its_full_allowance():
    # Only redraws in a row count: one quiet draw resets the tally.
    fig, ax = plt.subplots()
    ax.plot([0, 1, 2], [0, 1, 4])
    vzs.apply(ax)
    pending = []
    add_applier(ax, "sometimes", lambda _ax: bool(pending and pending.pop()))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for _ in range(3 * MAX_REDRAWS):
            pending.append(True)
            assert _redraws_until_quiet(fig) == 1
    plt.close(fig)
