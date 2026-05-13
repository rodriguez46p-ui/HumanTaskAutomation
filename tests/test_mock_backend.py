from automation_agent.backends.base import BackendError, MouseButton
from automation_agent.backends.mock import MockBackend


def test_mock_records_every_primitive():
    b = MockBackend()
    b.move_mouse(10, 20)
    b.click(10, 20)
    b.click(30, 40, button=MouseButton.RIGHT, clicks=2)
    b.type_text("hello")
    b.press_key("Enter")
    b.hotkey("ctrl", "s")
    b.scroll(3)

    names = [c.method for c in b.calls]
    assert names == ["move_mouse", "click", "click", "type_text", "press_key", "hotkey", "scroll"]
    # Check the second click captured the right-button and clicks=2 kwargs.
    second_click = b.calls[2]
    assert second_click.kwargs["button"] == "right"
    assert second_click.kwargs["clicks"] == 2


def test_screenshot_returns_png_bytes():
    b = MockBackend()
    png = b.screenshot()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_queued_screenshots_are_served_in_order():
    b = MockBackend()
    b.queue_screenshot(b"FAKE1")
    b.queue_screenshot(b"FAKE2")
    assert b.screenshot() == b"FAKE1"
    assert b.screenshot() == b"FAKE2"
    # Falls back to generated PNG once the queue is drained.
    assert b.screenshot().startswith(b"\x89PNG")


def test_queue_failure_raises_on_next_call_only():
    b = MockBackend()
    b.queue_failure("click", BackendError("simulated"))
    try:
        b.click(0, 0)
        raise AssertionError("expected BackendError")
    except BackendError:
        pass
    # Second click should succeed - failure was one-shot.
    b.click(0, 0)
