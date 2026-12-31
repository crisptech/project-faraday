"""A damaged or hostile file must not be able to use up the PC before its password is even checked."""

import cbor2
import pytest

from faraday.transfer.archive import read_archive
from faraday.vault import crypto
from faraday.vault.manager import VaultManager

NORMAL = {"time_cost": 5, "memory_cost": 131072, "parallelism": 4}


@pytest.fixture
def key_step(monkeypatch):
    """Stands in for Argon2, so no test really uses the memory. Collects what it was asked for."""
    asked = []
    monkeypatch.setattr(crypto.argon2.low_level, "hash_secret_raw", lambda **k: asked.append(k) or bytes(32))
    return asked


def _file(path, params):
    header = cbor2.dumps({"version": 1, "salt": "00" * 16, "kdf": "argon2id", "kdf_params": params})
    path.write_bytes(len(header).to_bytes(4, "big") + header + bytes(60))
    return str(path)


@pytest.mark.parametrize("params", [
    {**NORMAL, "memory_cost": 24 * 1024 * 1024}, {**NORMAL, "memory_cost": 2 ** 40}, {**NORMAL, "time_cost": 10 ** 6},
    {**NORMAL, "memory_cost": "131072"}, {**NORMAL, "time_cost": 5.0}, {**NORMAL, "parallelism": "4"}, [1, 2],
])
def test_a_file_that_asks_for_too_much_is_refused_before_the_key_step(tmp_path, key_step, params):
    path = _file(tmp_path / "x.vault", params)
    vm = VaultManager(path, b"pw", auto_lock_seconds=None)
    for attempt in (vm.unlock_vault, lambda: read_archive(path, b"pw")):
        with pytest.raises(ValueError, match="far more memory|damaged"):
            attempt()
    assert not key_step and vm.is_locked
    VaultManager(path, b"pw", auto_lock_seconds=None)._file_lock.acquire()  # the refused one let go of the file


def test_every_security_level_is_far_below_the_limits(key_step):
    for level in ("low", "standard", "high", "maximum"):
        params = crypto.get_argon2_params(level)
        crypto.VaultCrypto(b"pw").derive_master_key(bytes(16), **params)
        assert params["time_cost"] * 4 <= crypto.ARGON2_MAX_TIME_COST
        assert params["memory_cost"] * 4 <= crypto.ARGON2_MAX_MEMORY_COST
    assert len(key_step) == 4
