from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="MR_FRIDGE_",
        extra="ignore",
    )

    database_path: Path = Path("data/mr_fridge.db")
    host: str = "0.0.0.0"
    port: int = 8080
    web_directory: Path = Path("web")
    access_token: str | None = None
    demo_token_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    require_https: bool = False
    ssl_certfile: Path | None = None
    ssl_keyfile: Path | None = None

    serial_port: str | None = None
    serial_baud: int = Field(default=115_200, gt=0)

    camera_backend: Literal["auto", "picamera2", "mock"] = "auto"
    capture_on: Literal["door_opened", "door_closed"] = "door_closed"
    capture_delay_seconds: float = Field(default=1.2, ge=0, le=60)
    capture_directory: Path = Path("captures")
    capture_led_gpio: int | None = Field(default=None, ge=0, le=27)
    video_backend: Literal["auto", "picamera2", "phone", "esp32", "mock"] = "auto"
    recording_directory: Path = Path("recordings")
    raw_frame_retention_minutes: int = Field(default=15, ge=1, le=1440)
    storage_hard_cap_bytes: int = Field(default=512 * 1024 * 1024, ge=10 * 1024 * 1024)
    storage_enforce_interval_seconds: float = Field(default=30, ge=1, le=300)
    video_width: int = Field(default=1920, ge=320, le=3840)
    video_height: int = Field(default=1080, ge=240, le=2160)
    video_fps: int = Field(default=15, ge=1, le=30)
    video_bitrate: int = Field(default=8_000_000, ge=500_000, le=25_000_000)
    # Zero is an explicit supervised-test mode: the hub keeps the camera
    # session open until a door-close event or service shutdown.
    max_recording_seconds: int = Field(default=900, ge=0, le=3600)
    preview_interval_seconds: float = Field(default=0.5, ge=0.2, le=5)
    phone_camera_token: str | None = None
    recognition_sample_interval_seconds: float = Field(default=1.25, ge=0.25, le=10)
    recognition_frame_max_age_seconds: float = Field(default=30, ge=5, le=300)
    recognition_max_candidate_frames: int = Field(default=12, ge=3, le=60)
    recognition_frame_count: int = Field(default=3, ge=1, le=8)
    recognition_consensus_ratio: float = Field(default=0.6, ge=0.5, le=1)
    manual_test_sessions_enabled: bool = False

    vision_backend: Literal["mock", "http", "openrouter"] = "mock"
    vision_url: str = "http://localhost:8090"
    vision_api_key: str | None = None
    openrouter_vision_model: str = "google/gemini-2.5-flash"
    shelf_life_path: Path = Path("data/shelf_life.json")
    vision_labels: str = (
        "milk carton,egg,yogurt,cheese,butter,apple,orange,banana,tomato,"
        "cucumber,leafy vegetables,leftover container,juice bottle"
    )

    llm_backend: Literal["mock", "openai", "openrouter"] = "mock"
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    openai_model: str = "gpt-5.6-terra"
    openrouter_api_key: str | None = Field(
        default=None, validation_alias="OPENROUTER_API_KEY"
    )
    openrouter_model: str = "openai/gpt-5.6-luna"

    merchant_backend: Literal["mock"] = "mock"
    air_quality_enabled: bool = False
    kroger_client_id: str | None = None
    kroger_client_secret: str | None = None
    kroger_location_id: str | None = None
    instacart_api_key: str | None = None
    instacart_environment: Literal["development", "production"] = "development"
    stripe_secret_key: str | None = None
    stripe_publishable_key: str | None = None
    stripe_success_url: str = "http://127.0.0.1:8080/?stripe=success"
    stripe_cancel_url: str = "http://127.0.0.1:8080/?stripe=cancelled"
    air_alert_threshold: float = Field(default=0.58, ge=0, le=1)
    air_alert_persistence: int = Field(default=3, ge=1)
    inventory_missing_confirmations: int = Field(default=2, ge=2)
    order_min_confidence: float = Field(default=0.72, ge=0, le=1)

    @field_validator(
        "serial_port",
        "vision_api_key",
        "capture_led_gpio",
        "openai_api_key",
        "openrouter_api_key",
        "phone_camera_token",
        "kroger_client_id",
        "kroger_client_secret",
        "kroger_location_id",
        "instacart_api_key",
        "stripe_secret_key",
        "stripe_publishable_key",
        "access_token",
        "ssl_certfile",
        "ssl_keyfile",
        mode="before",
    )
    @classmethod
    def empty_string_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("vision_labels")
    @classmethod
    def at_least_one_vision_label(cls, value: str) -> str:
        if not any(label.strip() for label in value.split(",")):
            raise ValueError("at least one vision label is required")
        return value

    @model_validator(mode="after")
    def tls_files_are_configured_together(self) -> "Settings":
        if (self.ssl_certfile is None) != (self.ssl_keyfile is None):
            raise ValueError("ssl_certfile and ssl_keyfile must be configured together")
        return self

    @property
    def labels(self) -> list[str]:
        return [
            label.strip() for label in self.vision_labels.split(",") if label.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
