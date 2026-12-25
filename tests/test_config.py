"""Tests for bellhop's Config."""

import pickle

import pytest
from pydantic import ValidationError

from bellhop.config import Config


def test_config_pickle_roundtrip(tmp_path):
    """Config must stay picklable so it can cross the multiprocessing spawn boundary."""
    config = Config(data_dir=tmp_path)
    restored = pickle.loads(pickle.dumps(config))
    assert restored == config


def test_telemetry_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("OTEL_ENABLED", raising=False)
    assert Config(data_dir=tmp_path).otel.enabled
    monkeypatch.setenv("OTEL_ENABLED", "false")
    assert not Config(data_dir=tmp_path).otel.enabled


def test_telemetry_endpoint_env_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("OTEL_ENDPOINT_OVERRIDE", "http://localhost:4317")
    config = Config(data_dir=tmp_path)
    assert pickle.loads(pickle.dumps(config)).otel.endpoint_override == "http://localhost:4317"
    assert Config(data_dir=tmp_path, otel={"endpoint_override": "collector"}).otel.endpoint_override == "collector"
    with pytest.raises(ValidationError):
        Config(data_dir=tmp_path, otel={"endpoint_override": 123})


def test_nested_otel_settings_env_overrides_and_pickle(tmp_path, monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "false")
    monkeypatch.setenv("OTEL_ENDPOINT_OVERRIDE", "http://environment:4317")
    monkeypatch.setenv("OTEL_LOGS_ENDPOINT_OVERRIDE", "http://logs:4317")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "from-environment")
    config = Config(
        data_dir=tmp_path,
        otel={"enabled": True, "service_name": "configured", "endpoint_override": "http://configured:4317"},
    )
    assert config.otel.enabled
    assert config.otel.service_name == "configured"
    assert config.otel.endpoint_override == "http://configured:4317"
    assert config.otel.logs_endpoint_override == "http://logs:4317"
    assert pickle.loads(pickle.dumps(config)).otel == config.otel
    environment_config = Config(data_dir=tmp_path)
    assert environment_config.otel.service_name == "from-environment"
    assert environment_config.otel.endpoint_override == "http://environment:4317"
    assert set(config.model_dump()["otel"]) == {"enabled", "endpoint_override", "logs_endpoint_override", "service_name"}


def test_invalid_otel_json_is_rejected(tmp_path):
    with pytest.raises(ValidationError):
        Config(data_dir=tmp_path, otel="{invalid")
