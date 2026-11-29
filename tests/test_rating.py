"""Loading the trained models."""
import pickle
import warnings

import pytest

from autostepper import rating


class VersionWarning(UserWarning):
    """Shaped like scikit-learn's ``InconsistentVersionWarning``."""

    def __init__(self, original, current):
        super().__init__(f"trained with {original}, loaded with {current}")
        self.original_sklearn_version = original
        self.current_sklearn_version = current


class Model:
    """Warns as it is unpickled, as a scikit-learn model does when the versions differ."""

    def __init__(self, original, current):
        self.versions = (original, current)

    def __setstate__(self, state):
        self.__dict__.update(state)
        warnings.warn(VersionWarning(*self.versions))


@pytest.mark.parametrize("original, current, shown", [
    ("1.9.0", "1.9.1", False),   # a patch release: the same trees (the other PC of robot_live, 2026-11-29)
    ("1.9.1", "1.10.0", True),
    ("1.9.0", "2.0.0", True),
    (None, None, True),          # any other warning goes through
])
def test_a_model_warns_only_when_the_minor_version_of_scikit_learn_changed(tmp_path, original, current, shown):
    path = tmp_path / "model.pkl"
    path.write_bytes(pickle.dumps(Model(original, current)))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        model = rating.load_model(path)
    assert model.versions == (original, current)
    assert any(isinstance(caught_warning.message, VersionWarning) for caught_warning in caught) == shown
