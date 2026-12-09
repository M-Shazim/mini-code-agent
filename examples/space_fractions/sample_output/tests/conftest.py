"""Shared test fixtures."""

from __future__ import annotations

import pytest

from spacefractions.components import build_components


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path


@pytest.fixture
def components(data_dir):
    return build_components(data_dir=data_dir, admin_password="test-admin")
