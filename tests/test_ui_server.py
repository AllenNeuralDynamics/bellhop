import json
from importlib.metadata import version

import pytest
from bellhop_ui.server import _configure_reflex, _validate_frontend_version


def test_matching_frontend_version(tmp_path):
    web_dir = tmp_path / ".web"
    web_dir.mkdir()
    (web_dir / "env.json").write_text(json.dumps({"REFLEX_VERSION": version("reflex")}), encoding="utf-8")

    _validate_frontend_version(tmp_path)


@pytest.mark.parametrize("frontend_version", ["0.0.0", None])
def test_incompatible_frontend_rejected_before_configuration(tmp_path, frontend_version, monkeypatch):
    web_dir = tmp_path / ".web"
    web_dir.mkdir()
    (web_dir / "env.json").write_text(json.dumps({"REFLEX_VERSION": frontend_version}), encoding="utf-8")
    chdir_calls = []
    monkeypatch.setattr("bellhop_ui.server.os.chdir", chdir_calls.append)

    with pytest.raises(RuntimeError, match="does not match backend version.*just export_ui"):
        _configure_reflex(tmp_path)

    assert not chdir_calls


def test_missing_frontend_metadata(tmp_path):
    with pytest.raises(RuntimeError, match="Missing Reflex frontend build metadata.*just build"):
        _validate_frontend_version(tmp_path)
