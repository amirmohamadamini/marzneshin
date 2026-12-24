from enum import StrEnum
from typing import Pattern

from pydantic import BaseModel, Field


class ConfigTypes(StrEnum):
    links = "links"
    base64_links = "base64-links"
    xray = "xray"
    sing_box = "sing-box"
    clash = "clash"
    clash_meta = "clash-meta"
    template = "template"
    block = "block"


class XrayFormat(StrEnum):
    """How Xray outbounds are written: ``classic`` nests the server under
    ``settings.vnext`` or ``settings.servers``, which Xray removed after
    26.11.9; ``flat`` needs Xray 25.10.15 or newer."""

    classic = "classic"
    flat = "flat"


class SubscriptionRule(BaseModel):
    pattern: Pattern
    result: ConfigTypes
    # Match only clients whose User-Agent names this version or a newer one.
    min_version: str | None = Field(
        None, max_length=32, pattern=r"^[0-9]{1,9}(\.[0-9]{1,9}){0,3}$"
    )
    # A saved template of the result's format; None uses the usual lookup.
    template_id: int | None = None
    # Only used when the result is xray.
    xray_format: XrayFormat = XrayFormat.classic


class SubscriptionSettings(BaseModel):
    template_on_acceptance: bool
    profile_title: str
    support_link: str
    update_interval: int
    shuffle_configs: bool = False
    placeholder_if_disabled: bool = True
    placeholder_remark: str = "disabled"
    rules: list[SubscriptionRule]


class TelegramSettings(BaseModel):
    token: str
    admin_id: list[int]
    channel_id: int | None


class Settings(BaseModel):
    subscription: SubscriptionSettings
    telegram: TelegramSettings | None
