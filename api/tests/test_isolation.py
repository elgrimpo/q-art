"""Collect only. These subprocesses never run a provider test."""
import os
import subprocess
import sys

import pytest


def collect(*args, **overrides):
    return subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", *args],
        env={**os.environ, "PYTEST_ADDOPTS": "", "CI": "", "QART_TEST_MONGO_PORT": "",
             "QART_TEST_RUNWARE_KEY": "fixture", "MONGO_URL": "", "QART_ORIGINAL_BUCKET": "",
             "QART_PREVIEW_BUCKET": "", **overrides},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30,
    )


def test_paid_render_absent_by_default_and_refused_if_selected_directly():
    result = collect()
    assert result.returncode == 0
    assert "test_e2e_generate.py" not in result.stdout
    direct = collect("api/tests/e2e/test_e2e_generate.py")
    assert direct.returncode != 0 and "requires --run-paid-generation" in direct.stdout


@pytest.mark.parametrize("unsafe", [
    {"MONGO_URL": "mongodb://example.invalid"},
    {"QART_ORIGINAL_BUCKET": "external"},
    {"CI": "true"},
    {"QART_TEST_MONGO_PORT": "27017"},
])
def test_paid_render_rejects_unsafe_targets_before_collection(unsafe):
    result = collect("api/tests/e2e", "--run-paid-generation", "-m", "runware", **unsafe)
    assert result.returncode != 0
    assert "requires a clean local test environment" in result.stdout
    assert "test_e2e_generate.py::" not in result.stdout
