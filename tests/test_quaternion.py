import numpy as np
from core.panels import quaternion_from_basis


def test_quaternion_identity() -> None:
    basis = np.eye(3)
    w, x, y, z = quaternion_from_basis(basis)
    q = np.array([w, x, y, z])
    assert np.isclose(np.linalg.norm(q), 1.0)
    # identity should be near (1,0,0,0) up to sign
    assert np.isclose(abs(w), 1.0, atol=1e-6)
