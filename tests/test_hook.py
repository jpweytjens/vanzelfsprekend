import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pytest

import vanzelfsprekend as vzs
from vanzelfsprekend.hook import add_applier, get_state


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
