import re
from collections import defaultdict

from fastapi import APIRouter
from fastapi import Header, HTTPException, Path, Request, Response
from starlette.responses import HTMLResponse

from app.db import crud
from app.db.models import Settings
from app.dependencies import DBDep, SubUserDep, StartDateDep, EndDateDep
from app.models.settings import (
    SubscriptionRule,
    SubscriptionSettings,
    XrayFormat,
)
from app.models.system import TrafficUsageSeries
from app.models.user import UserResponse
from app.utils.share import (
    encode_title,
    generate_subscription,
    generate_subscription_template,
)

router = APIRouter(prefix="/sub", tags=["Subscription"])


config_mimetype = defaultdict(
    lambda: "text/plain",
    {
        "links": "text/plain",
        "base64-links": "text/plain",
        "sing-box": "application/json",
        "xray": "application/json",
        "clash": "text/yaml",
        "clash-meta": "text/yaml",
        "template": "text/html",
        "block": "text/plain",
    },
)


def render_subscription(
    db_user,
    user,
    settings,
    client,
    rule: SubscriptionRule | None = None,
    **options,
) -> str:
    """The subscription body for a client format, base64-links included.
    ``rule`` is the User-Agent rule that chose the format, if one did."""
    options.setdefault("shuffle", settings.shuffle_configs)
    if rule is not None:
        options["rule_template_id"] = rule.template_id
        options["flat_xray"] = rule.xray_format == XrayFormat.flat
    return generate_subscription(
        user=db_user,
        config_format="links" if client == "base64-links" else client,
        as_base64=client == "base64-links",
        use_placeholder=not user.is_active
        and settings.placeholder_if_disabled,
        placeholder_remark=settings.placeholder_remark,
        **options,
    )


# "v2rayNG/2.4.8", "clash-verge/v2.0.1", "Some App 1.2". A digit inside a
# name, as in "v2rayNG", is not a version.
VERSION = re.compile(r"[/\s]v?([0-9]{1,9}(?:\.[0-9]{1,9}){0,3})")


def _version_key(version: str) -> tuple[int, ...]:
    parts = [int(part) for part in version.split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def rule_matches(rule: SubscriptionRule, user_agent: str) -> bool:
    match = re.match(rule.pattern, user_agent)
    if match is None:
        return False
    if rule.min_version is None:
        return True
    # Take the version of the app the pattern names: the first one that
    # ends at or after the matched text. A pattern may match part of it.
    versions = list(VERSION.finditer(user_agent))
    if not versions:
        return False
    found = next((v for v in versions if v.end() >= match.end()), versions[0])
    return _version_key(found.group(1)) >= _version_key(rule.min_version)


def resolve_client(
    settings: SubscriptionSettings, user_agent: str, accept: str
) -> tuple[str | None, SubscriptionRule | None]:
    """Pick what a subscription link returns, as (client, matched rule).

    A browser (an Accept header containing text/html) gets the HTML page
    when template_on_acceptance is on, before any rule is checked. Else the
    first User-Agent rule that matches decides; with no match the client is
    None and the link answers with a JSON null.
    """
    if settings.template_on_acceptance and "text/html" in accept:
        return "template", None
    for rule in settings.rules:
        if rule_matches(rule, user_agent):
            return rule.result.value, rule
    return None, None


def subscription_headers(
    user: UserResponse, settings: SubscriptionSettings, page_url: str
) -> dict[str, str]:
    headers = {
        "content-disposition": f'attachment; filename="{user.username}"',
        "profile-web-page-url": page_url,
        "profile-title": encode_title(settings.profile_title),
        "profile-update-interval": str(settings.update_interval),
        "subscription-userinfo": "; ".join(
            f"{key}={val}"
            for key, val in get_subscription_user_info(user).items()
        ),
    }
    if settings.support_link:
        headers["support-url"] = settings.support_link
    return headers


def get_subscription_user_info(user: UserResponse) -> dict:
    return {
        "upload": 0,
        "download": user.used_traffic,
        "total": user.data_limit or 0,
        "expire": (
            int(user.expire_date.timestamp())
            if user.expire_strategy == "fixed_date"
            else 0
        ),
    }


@router.get("/{username}/{key}")
def user_subscription(
    db_user: SubUserDep,
    request: Request,
    db: DBDep,
    user_agent: str = Header(default=""),
):
    """
    Subscription link, result format depends on subscription settings
    """

    user: UserResponse = UserResponse.model_validate(db_user)

    crud.update_user_sub(db, db_user, user_agent)

    subscription_settings = SubscriptionSettings.model_validate(
        db.query(Settings.subscription).first()[0]
    )

    client, rule = resolve_client(
        subscription_settings,
        user_agent,
        request.headers.get("Accept", ""),
    )
    if client == "template":
        return HTMLResponse(
            generate_subscription_template(
                db_user,
                subscription_settings,
                include_hosts=user.is_active,
            )
        )
    if client == "block":
        raise HTTPException(404)
    if client is None:
        return None

    conf = render_subscription(
        db_user,
        user,
        subscription_settings,
        client,
        rule,
        include_hosts=user.is_active,
    )
    return Response(
        content=conf,
        media_type=config_mimetype[client],
        headers=subscription_headers(
            user, subscription_settings, str(request.url)
        ),
    )


@router.get(
    "/{username}/{key}/info",
    response_model=UserResponse,
    # Panel-only details: anyone with the link can read this response.
    response_model_exclude={"note", "owner_username", "sub_last_user_agent"},
)
def user_subscription_info(db_user: SubUserDep):
    return db_user


@router.get("/{username}/{key}/usage", response_model=TrafficUsageSeries)
def user_get_usage(
    db_user: SubUserDep,
    db: DBDep,
    start_date: StartDateDep,
    end_date: EndDateDep,
):
    per_day = (end_date - start_date).total_seconds() > 3 * 86400
    return crud.get_user_total_usage(
        db, db_user, start_date, end_date, per_day=per_day
    )


@router.get("/{username}/{key}/{client_type}")
def user_subscription_with_client_type(
    db: DBDep,
    db_user: SubUserDep,
    request: Request,
    client_type: str = Path(
        regex="^(sing-box|clash-meta|clash|xray|v2ray|links)$"
    ),
):
    """
    Subscription by client type; v2ray, xray, sing-box, clash and clash-meta formats supported
    """

    user: UserResponse = UserResponse.model_validate(db_user)

    subscription_settings = SubscriptionSettings.model_validate(
        db.query(Settings.subscription).first()[0]
    )

    client = "base64-links" if client_type == "v2ray" else client_type
    return Response(
        content=render_subscription(
            db_user,
            user,
            subscription_settings,
            client,
            include_hosts=user.is_active,
        ),
        media_type=config_mimetype[client],
        headers=subscription_headers(
            user, subscription_settings, str(request.url)
        ),
    )
