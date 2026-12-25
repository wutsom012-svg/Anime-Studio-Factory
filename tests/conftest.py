# -*- coding: utf-8 -*-
"""Pytest hook to register the opt-in --live CLI flag without requiring pytest in unittest CI."""
from __future__ import annotations

import os


def pytest_addoption(parser) -> None:
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="Run live network tests against public APIs (disabled by default in CI).",
    )


def pytest_configure(config) -> None:
    if config.getoption("--live"):
        os.environ["ASF_LIVE_API_TESTS"] = "1"
