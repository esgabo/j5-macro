"""``activate_window`` and the ``activate`` option of a ``window`` through the
interpreter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from runtime_helpers import REGISTRY
from runtime_vision_helpers import FakeToolkit, JumpClock, VisionRun, hit, with_images

from j5_macro.backends.base import Capabilities, Rect
from j5_macro.backends.fake import FakeBackend
from j5_macro.script import load_script

NOTES = Rect(100, 200, 800, 600)
TITLE = "Untitled - Notes"


def run_with(steps: str, tmp_path: Path, fake: FakeBackend, matches: list[Any] | None = None,
             **options: Any) -> VisionRun:
    script = with_images(f"steps:\n{steps}", tmp_path, "img/x.png")
    return VisionRun(script, FakeToolkit(matches or [hit(1.0, Rect(10, 10, 20, 20))]),
                     clock=JumpClock(), backend=fake, **options)


def activations(fake: FakeBackend) -> list[Any]:
    return [c.args[0] for c in fake.calls if c.name == "activate_window"]


def test_activate_window_brings_the_window_to_the_front(tmp_path: Path) -> None:
    fake = FakeBackend(windows={"Other": Rect(0, 0, 50, 50), TITLE: NOTES})
    run = run_with("  - id: front\n    activate_window: {title: Notes}\n", tmp_path, fake)
    assert run.join().status == "completed"
    assert activations(fake) == ["Notes"]
    assert fake.active == TITLE
    done = run.recorder.of("step_finished", step_id="front")[0]["result"]
    assert done == {"window": TITLE, "bbox": [100, 200, 800, 600]}


def test_activate_window_short_form(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - activate_window: Notes\n", tmp_path, fake)
    assert run.join().status == "completed"
    assert fake.active == TITLE


def test_activate_window_fails_with_window_not_found(tmp_path: Path) -> None:
    fake = FakeBackend(windows={"Other": Rect(0, 0, 50, 50)})
    run = run_with("  - activate_window: {title: Notes, timeout: 1s}\n", tmp_path, fake)
    error = run.join().error
    assert error is not None and error.code == "window_not_found"
    assert error.details is not None and error.details["timeout"] == 1.0


def test_activate_window_fails_when_the_window_manager_refuses(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES}, refuse_activation=True)
    run = run_with("  - activate_window: {title: Notes}\n", tmp_path, fake)
    outcome = run.join()
    assert outcome.error is not None and outcome.error.code == "window_not_active"
    assert outcome.error.details is not None
    assert outcome.error.details["title"] == "Notes"
    assert outcome.error.details["timeout"] == 5.0
    assert run.clock.t == pytest.approx(5.0)


def test_activate_window_needs_the_windows_capability(tmp_path: Path) -> None:
    fake = FakeBackend(capabilities=Capabilities(
        pointer_position=True, move_abs=True, move_rel=True, char_input=True,
        screen_capture=False, windows=False))
    run = run_with("  - activate_window: Notes\n", tmp_path, fake)
    error = run.join().error
    assert error is not None and error.code == "capability_missing"


def test_activate_window_dry_run_only_looks_the_window_up(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - id: front\n    activate_window: Notes\n", tmp_path, fake, mode="dry")
    assert run.join().status == "completed"
    assert activations(fake) == []
    done = run.recorder.of("step_finished", step_id="front")[0]["result"]
    assert done["dry_run"] is True and done["window"] == TITLE
    assert "to the front" in done["description"]


def test_window_option_activates_before_the_step(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - click: {x: 5, y: 6, window: {title: Notes, activate: true}}\n",
                   tmp_path, fake)
    assert run.join().status == "completed"
    assert activations(fake) == ["Notes"]
    assert run.factory.session.named("click")  # the click still happened


def test_window_option_is_off_by_default_and_when_false(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - click: {x: 5, y: 6, window: {title: Notes}}\n"
                   "  - click: {x: 5, y: 6, window: {title: Notes, activate: false}}\n",
                   tmp_path, fake)
    assert run.join().status == "completed"
    assert activations(fake) == []


def test_window_option_works_on_image_targets_and_waits(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - wait_image_in: {image: img/x.png, window: {title: Notes, "
                   "activate: true}}\n", tmp_path, fake)
    assert run.join().status == "completed"
    assert activations(fake) == ["Notes"]


def test_window_option_fails_the_step_when_it_cannot_activate(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES}, refuse_activation=True)
    run = run_with("  - click: {x: 5, y: 6, window: {title: Notes, activate: true}}\n",
                   tmp_path, fake)
    error = run.join().error
    assert error is not None and error.code == "window_not_active"
    assert run.factory.sessions == []  # no input was sent


def test_window_option_is_ignored_in_dry_runs(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - click: {x: 5, y: 6, window: {title: Notes, activate: true}}\n",
                   tmp_path, fake, mode="dry")
    assert run.join().status == "completed"
    assert activations(fake) == []


def test_window_option_must_be_a_boolean(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - click: {x: 5, y: 6, window: {title: Notes, activate: soon}}\n",
                   tmp_path, fake)
    error = run.join().error
    assert error is not None and error.code == "validation_failed"


# --- move_window and resize_window ---------------------------------------------------


def test_move_window_moves_it_and_keeps_its_size(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - id: m\n    move_window: {title: Notes, x: 10, y: 20}\n", tmp_path, fake)
    assert run.join().status == "completed"
    assert fake.windows[TITLE] == Rect(10, 20, 800, 600)
    done = run.recorder.of("step_finished", step_id="m")[0]["result"]
    assert done == {"window": TITLE, "bbox": [10, 20, 800, 600]}


def test_resize_window_resizes_it_and_keeps_its_corner(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - id: r\n    resize_window: {title: Notes, width: 400, height: 300}\n",
                   tmp_path, fake)
    assert run.join().status == "completed"
    assert fake.windows[TITLE] == Rect(100, 200, 400, 300)


def test_move_window_fails_with_window_not_found(tmp_path: Path) -> None:
    fake = FakeBackend(windows={})
    run = run_with("  - move_window: {title: Notes, x: 1, y: 2, timeout: 1s}\n", tmp_path, fake)
    error = run.join().error
    assert error is not None and error.code == "window_not_found"


def test_move_window_fails_when_the_window_manager_keeps_the_old_place(
        tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES}, refuse_placement=True)
    run = run_with("  - move_window: {title: Notes, x: 1, y: 2}\n", tmp_path, fake)
    error = run.join().error
    assert error is not None and error.code == "window_not_placed"
    assert error.details is not None
    assert error.details["expected"] == [1, 2, 800, 600]
    assert error.details["actual"] == [100, 200, 800, 600]
    assert run.clock.t == pytest.approx(5.0)


def test_resize_window_rejects_an_empty_size_when_loading(tmp_path: Path) -> None:
    result = load_script("steps:\n  - resize_window: {title: Notes, width: 0, height: 5}\n",
                         lookup=REGISTRY.spec, check=REGISTRY.check_params)
    assert result.script is None
    assert result.errors[0].details == {"param": "width"}


def test_move_and_resize_dry_runs_only_look_the_window_up(tmp_path: Path) -> None:
    fake = FakeBackend(windows={TITLE: NOTES})
    run = run_with("  - id: m\n    move_window: {title: Notes, x: 1, y: 2}\n"
                   "  - id: r\n    resize_window: {title: Notes, width: 9, height: 8}\n",
                   tmp_path, fake, mode="dry")
    assert run.join().status == "completed"
    assert fake.windows[TITLE] == NOTES
    assert not [c for c in fake.calls if c.name == "place_window"]
    first = run.recorder.of("step_finished", step_id="m")[0]["result"]
    assert "move the window" in first["description"] and "(1, 2)" in first["description"]
    second = run.recorder.of("step_finished", step_id="r")[0]["result"]
    assert "9x8" in second["description"]
