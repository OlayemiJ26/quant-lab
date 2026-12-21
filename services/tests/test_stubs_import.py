import importlib

import pytest

STUBS = ["ingest", "bar_builder", "kdb_handler", "archiver", "loaders"]


@pytest.mark.parametrize("name", STUBS)
def test_stub_packages_import(name: str) -> None:
    module = importlib.import_module(f"qlab_services.{name}")
    assert module.__doc__
