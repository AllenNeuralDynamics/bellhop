import json
from pathlib import Path

from platformdirs import site_data_dir
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

from bellhop.telemetry import OpenTelemetryConfig


class Config(BaseSettings, validate_default=True):
    data_dir: Path = site_data_dir("bellhop", "AllenInstitute", ensure_exists=True)
    database_file: Path | None = None
    dropbox_dir: Path | None = None
    job_templates_dir: Path | None = None

    api_port: int = 8312

    serve_ui: bool = True
    ui_port: int = 8311
    otel: OpenTelemetryConfig = Field(default_factory=OpenTelemetryConfig)

    env_vars_to_show: list[str] = [
        "COMPUTERNAME",
        "AIBS_COMP_ID",
        "BELLHOP_INSTANCE_ID",
    ]  # To identify the location where the API is running

    @field_validator("otel", mode="before")
    @classmethod
    def parse_otel_json(cls, value: object) -> object:
        return json.loads(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def set_defaults_if_not_provided(self) -> "Config":
        if self.database_file is None:
            self.database_file = self.data_dir / "bellhop_jobs.sqlite"
        if self.dropbox_dir is None:
            self.dropbox_dir = self.data_dir / "dropbox"
        if self.job_templates_dir is None:
            self.job_templates_dir = self.data_dir / "job_templates"
        return self
