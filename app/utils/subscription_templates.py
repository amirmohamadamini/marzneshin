"""Subscription templates kept in the panel, with per-host overrides.

Templates are data only: JSON for Xray and sing-box, YAML for Clash. They are
parsed with ``json.loads`` or ``yaml.safe_load`` and never rendered with
Jinja, so nothing an admin types can run code on the panel.

Lookup order for each client format:
    1. the template of the User-Agent rule that matched
    2. the host's own Xray template
    3. the panel default saved in the database
    4. the file named in ``.env`` (``*_SUBSCRIPTION_TEMPLATE``)
    5. the file bundled with the panel (or v2share for Clash)

A host's sing-box or Clash override patches its own outbound whichever
template is used.
"""

import copy
import json
import logging
import random
from functools import lru_cache
from importlib import resources

import yaml
from v2share import ClashConfig, ClashMetaConfig, SingBoxConfig, XrayConfig
from v2share.data import V2Data

from app.config.env import (
    CLASH_SUBSCRIPTION_TEMPLATE,
    SINGBOX_SUBSCRIPTION_TEMPLATE,
    XRAY_SUBSCRIPTION_TEMPLATE,
)
from app.models.subscription_template import (
    OVERRIDE_MAX_BYTES,
    TEMPLATE_MAX_BYTES,
    LintIssue,
    LintResult,
    TemplateFormat,
)

logger = logging.getLogger("marzneshin")

# Names of the attributes put on V2Data objects to carry host choices into
# the renderers below.
XRAY_TEMPLATE_ATTR = "_panel_xray_template"
SING_BOX_OVERRIDE_ATTR = "_panel_sing_box_override"
CLASH_OVERRIDE_ATTR = "_panel_clash_override"

# Fields a host override must not touch: credentials are per user, and the
# name or tag is what shared selectors, groups and chains point at.
LOCKED_OVERRIDE_KEYS = {
    TemplateFormat.sing_box: frozenset(
        {"type", "tag", "detour", "uuid", "password"}
    ),
    TemplateFormat.clash: frozenset(
        {"name", "type", "uuid", "password", "dialer-proxy"}
    ),
}


# --------------------------------------------------------------- built-ins


def _builtin_path(fmt: TemplateFormat):
    if fmt == TemplateFormat.xray:
        return XRAY_SUBSCRIPTION_TEMPLATE, (
            resources.files("app.templates") / "xray.json"
        )
    if fmt == TemplateFormat.sing_box:
        return SINGBOX_SUBSCRIPTION_TEMPLATE, (
            resources.files("app.templates") / "sing-box.json"
        )
    return CLASH_SUBSCRIPTION_TEMPLATE, (
        resources.files("v2share.templates") / "clash.yml"
    )


@lru_cache(maxsize=None)
def builtin_template(fmt: TemplateFormat) -> tuple[str, str]:
    """Return ``(source, content)`` of the template used without a panel
    default: the ``.env`` file when set, otherwise the bundled one."""
    env_path, bundled = _builtin_path(fmt)
    if env_path:
        with open(env_path) as f:
            return "env", f.read()
    with open(bundled) as f:
        return "bundled", f.read()


# ----------------------------------------------------------------- linting


def _parse(fmt: TemplateFormat, content: str):
    """Parse a template, returning ``(data, issues)``."""
    if fmt == TemplateFormat.clash:
        try:
            for event in yaml.parse(content, Loader=yaml.SafeLoader):
                if isinstance(event, yaml.AliasEvent) or getattr(
                    event, "anchor", None
                ):
                    mark = event.start_mark
                    return None, [
                        LintIssue(
                            message="YAML anchors and aliases are not allowed",
                            line=mark.line + 1,
                            column=mark.column + 1,
                        )
                    ]
            return yaml.safe_load(content), []
        except yaml.MarkedYAMLError as e:
            mark = e.problem_mark or e.context_mark
            return None, [
                LintIssue(
                    message=f"YAML syntax error: {e.problem or e}",
                    line=mark.line + 1 if mark else None,
                    column=mark.column + 1 if mark else None,
                )
            ]
        except yaml.YAMLError as e:
            return None, [LintIssue(message=f"YAML error: {e}")]
    try:
        return json.loads(content), []
    except json.JSONDecodeError as e:
        return None, [
            LintIssue(
                message=f"JSON syntax error: {e.msg}",
                line=e.lineno,
                column=e.colno,
            )
        ]


def _structure_issues(fmt: TemplateFormat, data) -> list[LintIssue]:
    issues = []

    def err(msg, path=None):
        issues.append(LintIssue(message=msg, path=path))

    def warn(msg, path=None):
        issues.append(LintIssue(severity="warning", message=msg, path=path))

    if not isinstance(data, dict):
        err("The template must be an object at the top level")
        return issues

    if fmt == TemplateFormat.xray:
        if not isinstance(data.get("outbounds"), list):
            err('"outbounds" must be a list', "outbounds")
        else:
            for i, o in enumerate(data["outbounds"]):
                if not isinstance(o, dict):
                    err("Each outbound must be an object", f"outbounds[{i}]")
        for key, kind in (
            ("inbounds", list),
            ("routing", dict),
            ("dns", dict),
            ("log", dict),
            ("policy", dict),
        ):
            if key in data and not isinstance(data[key], kind):
                err(f'"{key}" must be a {kind.__name__}', key)
        if "remarks" in data:
            warn('"remarks" is replaced by each host\'s remark', "remarks")

    elif fmt == TemplateFormat.sing_box:
        outbounds = data.get("outbounds")
        if not isinstance(outbounds, list):
            err('"outbounds" must be a list', "outbounds")
        else:
            for i, o in enumerate(outbounds):
                if not isinstance(o, dict):
                    err("Each outbound must be an object", f"outbounds[{i}]")
                    continue
                for k in ("type", "tag"):
                    if not isinstance(o.get(k), str):
                        err(f'Outbound needs a "{k}"', f"outbounds[{i}].{k}")
            if not any(
                isinstance(o, dict) and o.get("type") == "selector"
                for o in outbounds
            ):
                warn(
                    "No selector outbound: clients get no proxy to pick from",
                    "outbounds",
                )
        for key, kind in (("inbounds", list), ("route", dict), ("dns", dict)):
            if key in data and not isinstance(data[key], kind):
                err(f'"{key}" must be a {kind.__name__}', key)

    else:
        groups = data.get("proxy-groups")
        if not isinstance(groups, list) or not groups:
            err('"proxy-groups" must be a non-empty list', "proxy-groups")
        elif not all(isinstance(g, dict) for g in groups):
            err("Each proxy group must be an object", "proxy-groups")
        if "proxies" in data:
            warn('"proxies" is replaced by the user\'s hosts', "proxies")
        if data.get("rules"):
            warn('"rules" is cleared when the subscription is built', "rules")

    return issues


def _sample_config() -> V2Data:
    return V2Data(
        "vmess",
        "sample",
        "example.com",
        443,
        transport_type="ws",
        tls="tls",
        sni="example.com",
        path="/",
        uuid="00000000-0000-0000-0000-000000000000",
    )


def lint_template(fmt: TemplateFormat, content: str) -> LintResult:
    if len(content.encode()) > TEMPLATE_MAX_BYTES:
        return LintResult(
            valid=False,
            issues=[
                LintIssue(
                    message=f"Template is larger than {TEMPLATE_MAX_BYTES} bytes"
                )
            ],
        )
    data, issues = _parse(fmt, content)
    if data is not None or not issues:
        issues += _structure_issues(fmt, data)
    if not any(i.severity == "error" for i in issues):
        try:
            handler = make_handler(
                "xray" if fmt == TemplateFormat.xray else fmt.value, content
            )
            handler.add_proxies([_sample_config()])
            handler.render()
        except Exception as e:  # noqa: BLE001 - reported to the admin
            issues.append(
                LintIssue(message=f"Template failed a test render: {e!r}")
            )
    return LintResult(
        valid=not any(i.severity == "error" for i in issues), issues=issues
    )


def lint_override(fmt: TemplateFormat, override) -> LintResult:
    if override is None:
        return LintResult(valid=True)
    if fmt == TemplateFormat.xray:
        return LintResult(
            valid=False,
            issues=[
                LintIssue(
                    message="Xray hosts pick a template, not an override"
                )
            ],
        )
    if not isinstance(override, dict):
        return LintResult(
            valid=False,
            issues=[LintIssue(message="The override must be an object")],
        )
    issues = []
    if len(json.dumps(override).encode()) > OVERRIDE_MAX_BYTES:
        issues.append(
            LintIssue(
                message=f"Override is larger than {OVERRIDE_MAX_BYTES} bytes"
            )
        )
    for key in sorted(set(override) & LOCKED_OVERRIDE_KEYS[fmt]):
        issues.append(
            LintIssue(
                message=f'"{key}" is set by the panel and cannot be overridden',
                path=key,
            )
        )
    return LintResult(valid=not issues, issues=issues)


# ---------------------------------------------------------------- merging


def merge_override(base: dict, override: dict) -> dict:
    """Deep-merge ``override`` into a copy of ``base``. Objects merge key by
    key, any other value replaces, and ``null`` removes the key."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_override(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _apply(node: dict, override, fmt: TemplateFormat) -> dict:
    if not override:
        return node
    locked = LOCKED_OVERRIDE_KEYS[fmt]
    safe = {k: v for k, v in override.items() if k not in locked}
    return merge_override(node, safe)


# -------------------------------------------------------------- renderers


# Defaults of the old "mux" object, where a negative number turns a pool off.
LEGACY_MUX_CONCURRENCY = 8


def _multiplex(mux: dict) -> dict | None:
    """Translate the old outbound ``mux`` object to ``settings.multiplex``."""
    tcp = mux.get("concurrency") or LEGACY_MUX_CONCURRENCY
    # Without its own value, UDP shared the TCP limit.
    udp = mux.get("xudpConcurrency") or tcp
    tcp, udp = max(tcp, 0), max(udp, 0)
    if not mux.get("enabled") or not (tcp or udp):
        return None
    result = {"maxInnerConns": tcp, "xudpMaxInnerConns": udp}
    if mux.get("xudpProxyUDP443"):
        result["xudpProxyUDP443"] = mux["xudpProxyUDP443"]
    return result


def flatten_outbound(outbound: dict) -> dict:
    """Move the server of a generated outbound directly into ``settings``.

    Xray removed ``settings.vnext`` and ``settings.servers`` after 26.11.9.
    The old ``mux`` object stays next to its replacement: newer cores ignore
    the first and older ones the second.
    """
    settings = outbound.get("settings", {})
    if "vnext" in settings:
        server = dict(settings["vnext"][0])
        user = server.pop("users")[0]
        flat = {**server, **user}
        if multiplex := _multiplex(outbound.get("mux") or {}):
            flat["multiplex"] = multiplex
    elif "servers" in settings:
        flat = settings["servers"][0]
    else:
        return outbound
    return {**outbound, "settings": flat}


class PanelXrayConfig(XrayConfig):
    """Xray renderer taking template text, with a template per host."""

    flat = False

    def __init__(self, template: str, swallow_errors=True):
        self.config = []
        self._configs = []
        self._swallow_errors = swallow_errors
        self._template = template

    def render(self, sort: bool = True, shuffle: bool = False):
        if shuffle is True:
            configs = random.sample(self._configs, len(self._configs))
        elif sort is True:
            configs = sorted(self._configs, key=lambda c: c.weight)
        else:
            configs = self._configs

        default = json.loads(self._template)
        xray_configs = []
        for data in configs:
            template = default
            if own := getattr(data, XRAY_TEMPLATE_ATTR, None):
                try:
                    template = json.loads(own)
                except ValueError:
                    logger.warning(
                        "Host template for %r is invalid, using default",
                        data.remark,
                    )
            template = copy.deepcopy(template)
            outbounds = self.create_outbounds(data)
            if self.flat:
                outbounds = [flatten_outbound(o) for o in outbounds]
            xray_configs.append(
                {
                    **template,
                    "remarks": data.remark,
                    "outbounds": outbounds + template.get("outbounds", []),
                }
            )
        return json.dumps(xray_configs, indent=4)


class PanelSingBoxConfig(SingBoxConfig):
    def __init__(self, template: str, swallow_errors=True):
        self._template_data = template
        self._outbounds = []
        self._swallow_errors = swallow_errors
        self._configs = []

    def create_outbound(self, config: V2Data):
        return _apply(
            SingBoxConfig.create_outbound(config),
            getattr(config, SING_BOX_OVERRIDE_ATTR, None),
            TemplateFormat.sing_box,
        )


class _PanelClash:
    """Template text and host overrides for both Clash renderers."""

    def __init__(self, template: str, swallow_errors=True):
        self.template_data = template
        self._swallow_errors = swallow_errors
        self._configs = []

    def _get_node(self, config: V2Data):
        return _apply(
            super()._get_node(config),
            getattr(config, CLASH_OVERRIDE_ATTR, None),
            TemplateFormat.clash,
        )


class PanelClashConfig(_PanelClash, ClashConfig):
    pass


class PanelClashMetaConfig(_PanelClash, ClashMetaConfig):
    pass


HANDLERS = {
    "xray": (PanelXrayConfig, TemplateFormat.xray),
    "sing-box": (PanelSingBoxConfig, TemplateFormat.sing_box),
    "clash": (PanelClashConfig, TemplateFormat.clash),
    "clash-meta": (PanelClashMetaConfig, TemplateFormat.clash),
}


def template_format_for(config_format: str) -> TemplateFormat | None:
    entry = HANDLERS.get(config_format)
    return entry[1] if entry else None


def make_handler(config_format: str, template: str):
    return HANDLERS[config_format][0](template)


# ----------------------------------------------------------------- lookup


def default_template(db, fmt: TemplateFormat) -> str:
    """The panel default for a format, else the ``.env`` or bundled one."""
    from app.db.models import SubscriptionTemplate

    row = (
        db.query(SubscriptionTemplate.content)
        .filter(
            SubscriptionTemplate.format == fmt.value,
            SubscriptionTemplate.is_default.is_(True),
        )
        # Older data may hold two defaults: use the newest one.
        .order_by(SubscriptionTemplate.id.desc())
        .first()
    )
    if row is not None:
        _, issues = _parse(fmt, row[0])
        if not issues:
            return row[0]
        logger.warning("Default %s template is invalid, using built-in", fmt)
    return builtin_template(fmt)[1]


def rule_template(db, fmt: TemplateFormat, template_id) -> str | None:
    """The template a User-Agent rule names, or None to use the usual
    lookup: no template set, or it is gone, invalid or of another format."""
    from app.db.models import SubscriptionTemplate

    if template_id is None:
        return None
    row = (
        db.query(SubscriptionTemplate.content)
        .filter(
            SubscriptionTemplate.id == template_id,
            SubscriptionTemplate.format == fmt.value,
        )
        .first()
    )
    if row is None or _parse(fmt, row[0])[1]:
        logger.warning(
            "Template %s of a User-Agent rule is missing or invalid, "
            "using the default",
            template_id,
        )
        return None
    return row[0]


def template_contents(db, ids) -> dict[int, str]:
    from app.db.models import SubscriptionTemplate

    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(
        db.query(SubscriptionTemplate.id, SubscriptionTemplate.content)
        .filter(
            SubscriptionTemplate.id.in_(ids),
            SubscriptionTemplate.format == TemplateFormat.xray.value,
        )
        .all()
    )
