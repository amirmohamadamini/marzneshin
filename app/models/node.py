from enum import StrEnum, IntEnum

from pydantic import (
    ConfigDict,
    BaseModel,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from app.utils.proxy import is_masked, mask_proxy_url, validate_proxy_url


class BackendConfigFormat(IntEnum):
    PLAIN = 0
    JSON = 1
    YAML = 2


class BackendConfig(BaseModel):
    config: str
    format: BackendConfigFormat


class BackendStats(BaseModel):
    running: bool


class Backend(BaseModel):
    name: str
    backend_type: str
    version: str | None
    running: bool


class NodeStatus(StrEnum):
    healthy = "healthy"
    unhealthy = "unhealthy"
    disabled = "disabled"


class NodeConnectionBackend(StrEnum):
    grpcio = "grpcio"
    grpclib = "grpclib"


class NodeSettings(BaseModel):
    min_node_version: str = "v0.2.0"
    certificate: str


class Node(BaseModel):
    id: int | None = Field(None)
    name: str
    address: str
    port: int = 53042
    connection_backend: NodeConnectionBackend = Field(
        default=NodeConnectionBackend.grpclib
    )
    usage_coefficient: float = Field(ge=0, default=1.0)
    proxy_url: str | None = Field(
        None,
        max_length=512,
        description="Optional socks5://, socks4:// or http:// proxy "
        "used by the panel to reach this node (grpclib only)",
    )
    model_config = ConfigDict(from_attributes=True)

    # Every response embedding a node (nodes, inbounds) hides the password.
    @field_serializer("proxy_url")
    def hide_proxy_password(self, value: str | None) -> str | None:
        return mask_proxy_url(value)


def check_proxy_url(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return validate_proxy_url(value)


def check_proxy_backend(proxy_url, connection_backend):
    if proxy_url and connection_backend == NodeConnectionBackend.grpcio:
        raise ValueError("a proxy needs the grpclib connection backend")


def check_new_proxy_url(value: str | None) -> str | None:
    value = check_proxy_url(value)
    if is_masked(value):
        raise ValueError("enter the proxy password instead of ***")
    return value


class NodeCreate(Node):
    _check_proxy = field_validator("proxy_url")(check_new_proxy_url)

    @model_validator(mode="after")
    def proxy_backend(self):
        check_proxy_backend(self.proxy_url, self.connection_backend)
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "DE node",
                "address": "192.168.1.1",
                "port": 53042,
                "usage_coefficient": 1,
            }
        }
    )


class NodeModify(Node):
    name: str | None = Field(None)
    address: str | None = Field(None)
    port: int | None = Field(None)
    connection_backend: NodeConnectionBackend | None = Field(None)
    status: NodeStatus | None = Field(None)
    usage_coefficient: float | None = Field(None, ge=0)
    # Omit to keep the current proxy; send null or "" to remove it.
    _check_proxy = field_validator("proxy_url")(check_proxy_url)
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "DE node",
                "address": "192.168.1.1",
                "port": 53042,
                "status": "disabled",
                "usage_coefficient": 1.0,
            }
        }
    )


class NodeResponse(Node):
    xray_version: str | None = None
    status: NodeStatus
    message: str | None = None
    model_config = ConfigDict(from_attributes=True)
    inbound_ids: list[int] | None = None
    backends: list[Backend]


class NodeUsageResponse(BaseModel):
    node_id: int | None = None
    node_name: str
    uplink: int
    downlink: int


class NodesUsageResponse(BaseModel):
    usages: list[NodeUsageResponse]
