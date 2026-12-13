"""PRD-01 edit E2: Paper A has no tests for these copied modules, so check that they import
under the new package name and expose what PRD-07 and PRD-10 use."""

import importlib

import pytest


@pytest.mark.parametrize("name,attr", [
    ("paperc.datacard", "main"),
    ("paperc.tablescheck", "main"),
    ("paperc.budget", "check_batch"),
    ("paperc.runmeta", "write"),
])
def test_imports(name, attr):
    assert hasattr(importlib.import_module(name), attr)
