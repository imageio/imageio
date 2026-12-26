import shutil

import pytest

from imageio import __main__ as cli


def test_remove_bin_accepts_concurrent_plugin_removal(tmp_path, monkeypatch):
    plugin_dir = tmp_path / "freeimage"
    plugin_dir.mkdir()
    monkeypatch.setattr(cli.util, "resource_dirs", lambda: [tmp_path])

    rmtree = shutil.rmtree

    def remove_concurrently(path):
        rmtree(path)
        rmtree(path)

    monkeypatch.setattr(cli.shutil, "rmtree", remove_concurrently)
    cli.remove_bin(["freeimage"])

    assert not plugin_dir.exists()


def test_remove_bin_reports_a_plugin_directory_that_remains(tmp_path, monkeypatch):
    plugin_dir = tmp_path / "freeimage"
    plugin_dir.mkdir()
    monkeypatch.setattr(cli.util, "resource_dirs", lambda: [tmp_path])

    def fail_to_remove(path):
        raise PermissionError(path)

    monkeypatch.setattr(cli.shutil, "rmtree", fail_to_remove)
    with pytest.raises(Exception, match="These plugins files could not be removed"):
        cli.remove_bin(["freeimage"])

    assert plugin_dir.is_dir()
