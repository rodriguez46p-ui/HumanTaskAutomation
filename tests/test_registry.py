import pytest

from automation_agent.backends import Capability, default_registry
from automation_agent.backends.mock import MockBackend


def test_default_registry_always_has_mock_backend_available():
    registry = default_registry()
    names = [info.name for info in registry.available()]
    assert "mock" in names


def test_select_prefers_explicit_name():
    registry = default_registry()
    backend = registry.select(prefer="mock")
    assert isinstance(backend, MockBackend)


def test_select_filters_by_capability():
    registry = default_registry()
    # Mock backend declares OPEN_APP + OPEN_URL so this should succeed.
    backend = registry.select(prefer="mock", require=[Capability.OPEN_APP])
    assert isinstance(backend, MockBackend)


def test_select_raises_when_required_capability_missing():
    registry = default_registry()
    # OCR isn't in any default backend's mandatory caps, including mock.
    with pytest.raises(LookupError):
        registry.select(prefer="mock", require=[Capability.OCR])


def test_select_raises_when_preferred_backend_unknown():
    registry = default_registry()
    with pytest.raises(LookupError):
        registry.select(prefer="does_not_exist")
