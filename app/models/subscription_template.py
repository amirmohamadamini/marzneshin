from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

TEMPLATE_MAX_BYTES = 64 * 1024
OVERRIDE_MAX_BYTES = 16 * 1024


class TemplateFormat(StrEnum):
    xray = "xray"
    sing_box = "sing-box"
    clash = "clash"


class PreviewClient(StrEnum):
    auto = "auto"
    links = "links"
    base64_links = "base64-links"
    xray = "xray"
    sing_box = "sing-box"
    clash = "clash"
    clash_meta = "clash-meta"


class LintIssue(BaseModel):
    severity: str = "error"
    message: str
    line: int | None = None
    column: int | None = None
    path: str | None = None


class LintResult(BaseModel):
    valid: bool
    issues: list[LintIssue] = Field(default_factory=list)


class SubscriptionTemplateBase(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    format: TemplateFormat
    content: str = Field(max_length=TEMPLATE_MAX_BYTES)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be empty")
        return v


class SubscriptionTemplateCreate(SubscriptionTemplateBase):
    is_default: bool = False


class SubscriptionTemplateModify(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=64)
    content: str | None = Field(None, max_length=TEMPLATE_MAX_BYTES)
    is_default: bool | None = None


class SubscriptionTemplateResponse(SubscriptionTemplateBase):
    id: int
    is_default: bool
    created_at: datetime
    updated_at: datetime
    host_ids: list[int] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class SubscriptionTemplateSummary(BaseModel):
    id: int
    name: str
    format: TemplateFormat
    is_default: bool
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BuiltinTemplate(BaseModel):
    format: TemplateFormat
    source: str
    content: str


class TemplateLintRequest(BaseModel):
    format: TemplateFormat
    content: str = Field(max_length=TEMPLATE_MAX_BYTES)


class OverrideLintRequest(BaseModel):
    format: TemplateFormat
    override: dict | None = None


class TemplateDraft(BaseModel):
    # The saved template being edited, so a rule that uses it gets the draft.
    template_id: int | None = None
    format: TemplateFormat
    content: str = Field(max_length=TEMPLATE_MAX_BYTES)


class HostDraft(BaseModel):
    host_id: int
    xray_template_id: int | None = None
    sing_box_override: dict | None = None
    clash_override: dict | None = None


class PreviewRequest(BaseModel):
    username: str
    client: PreviewClient = PreviewClient.auto
    user_agent: str = Field("", max_length=512)
    # The Accept header the client sends. With client "auto" and
    # template_on_acceptance on, text/html gets the HTML page, as on the
    # live link. An explicit client ignores it, like /sub/.../{client}.
    accept: str = Field("", max_length=512)
    draft: TemplateDraft | None = None
    host: HostDraft | None = None


class PreviewResponse(BaseModel):
    client: str
    # The HTTP status the live link answers with (404 for blocked clients).
    status_code: int = 200
    matched_rule: str | None = None
    # What the matched rule adds: its version floor, the name of its template
    # when that template was used, and how Xray outbounds are written.
    min_version: str | None = None
    rule_template: str | None = None
    xray_format: str | None = None
    media_type: str
    headers: dict[str, str]
    body: str | None
    note: str | None = None


class HostGenerated(BaseModel):
    xray: str | None
    sing_box: dict | None
    clash: dict | None
    clash_meta: dict | None
