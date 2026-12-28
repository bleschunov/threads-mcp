"""Per-user preferences, read without touching credentials."""

import os
import tomllib
from pathlib import Path
from typing import Literal, Self

from platformdirs import user_config_path
from pydantic import BaseModel, ConfigDict, Field, field_validator

from threads_mcp.errors import Problem


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Logging(Preferences):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "WARNING"


class Media(Preferences):
    allowed_media_dirs: list[Path] = Field(default_factory=list)
    tunnel_timeout: float = Field(default=300, gt=0, strict=True)

    @field_validator("allowed_media_dirs")
    @classmethod
    def absolute_dirs(cls, paths: list[Path]) -> list[Path]:
        expanded = [path.expanduser() for path in paths]
        if not all(path.is_absolute() for path in expanded):
            raise ValueError("Use absolute paths for allowed_media_dirs")
        return expanded


class API(Preferences):
    timeout: float = Field(default=30, gt=0, strict=True)
    max_retries: int = Field(default=3, ge=0, le=3, strict=True)


class Settings(Preferences):
    directory: Path
    logging: Logging = Field(default_factory=Logging)
    media: Media = Field(default_factory=Media)
    api: API = Field(default_factory=API)

    @classmethod
    def load(cls) -> Self:
        directory = Path(
            os.environ.get("THREADS_MCP_CONFIG_DIR")
            or user_config_path("threads-mcp", appauthor=False)
        )
        try:
            with (directory / "config.toml").open("rb") as file:
                preferences = tomllib.load(file)
            if "directory" in preferences:
                raise ValueError
            return cls(directory=directory, **preferences)
        except FileNotFoundError:
            return cls(directory=directory)
        except (ValueError, RuntimeError, OSError):
            raise Problem(
                "invalid_config", "Check config.toml syntax, permissions and preference values."
            ) from None
