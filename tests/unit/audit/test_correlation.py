from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from modules.audit.infrastructure.correlation import _current, correlation_id, correlation_scope


def test_restore_after_exception():
    assert _current.get() is None
    with pytest.raises(RuntimeError), correlation_scope() as outer:
        assert correlation_id() == outer
        with correlation_scope() as inner:
            assert inner != outer
        assert correlation_id() == outer
        raise RuntimeError
    assert _current.get() is None


def test_concurrent_contexts():
    barrier = Barrier(2)

    def worker():
        with correlation_scope() as value:
            barrier.wait(timeout=5)
            assert value == correlation_id()
            return value

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        assert futures[0].result() != futures[1].result()
    assert _current.get() is None
