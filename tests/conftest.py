"""공통 pytest fixture."""

from __future__ import annotations


def pytest_configure(config):
    """커스텀 마커 등록."""
    config.addinivalue_line(
        "markers", "integration: 실제 외부 API 호출 (네트워크 필요)"
    )
