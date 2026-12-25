import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError, InvalidRequestError
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm.exc import StaleDataError

from app.db import crud
from app.db.models import (
    InboundHost as DBInboundHost,
    Settings,
    SubscriptionTemplate,
)
from app.dependencies import DBDep, sudo_admin
from app.models.proxy import REMOVED_PROTOCOLS
from app.models.settings import SubscriptionSettings
from app.models.subscription_template import (
    BuiltinTemplate,
    HostGenerated,
    LintResult,
    OverrideLintRequest,
    PreviewClient,
    PreviewRequest,
    PreviewResponse,
    SubscriptionTemplateCreate,
    SubscriptionTemplateModify,
    SubscriptionTemplateResponse,
    SubscriptionTemplateSummary,
    TemplateFormat,
    TemplateLintRequest,
)
from app.models.user import UserResponse
from app.routes.subscription import (
    config_mimetype,
    render_subscription,
    resolve_client,
    subscription_headers,
)
from app.utils.share import (
    create_config,
    generate_subscription_template,
    setup_format_variables,
)
from app.utils.subscription_templates import (
    PanelClashConfig,
    PanelClashMetaConfig,
    PanelSingBoxConfig,
    PanelXrayConfig,
    builtin_template,
    lint_override,
    lint_template,
    template_format_for,
)

router = APIRouter(
    prefix="/subscription-templates",
    dependencies=[Depends(sudo_admin)],
    tags=["Subscription templates"],
)

NOT_FOUND = "Template not found"


def _response(db, template: SubscriptionTemplate):
    out = SubscriptionTemplateResponse.model_validate(template)
    out.host_ids = [
        i
        for (i,) in db.query(DBInboundHost.id).filter(
            DBInboundHost.xray_template_id == template.id
        )
    ]
    return out


def _require_valid(fmt: TemplateFormat, content: str):
    result = lint_template(fmt, content)
    if not result.valid:
        raise HTTPException(status_code=422, detail=result.model_dump())


def _clear_other_defaults(db, template: SubscriptionTemplate):
    db.query(SubscriptionTemplate).filter(
        SubscriptionTemplate.format == template.format,
        SubscriptionTemplate.id != template.id,
    ).update({SubscriptionTemplate.is_default: False})


def _lock_defaults(db):
    """Serialize default changes by locking the single settings row
    (PostgreSQL, MySQL and MariaDB): a lock on template rows would not stop
    two requests that both add the first default of a format. SQLite
    already allows one writer at a time."""
    if db.query(Settings.id).with_for_update().first() is None:
        raise RuntimeError("The settings row is missing")


def _reload(db, template: SubscriptionTemplate):
    """Read the saved row back; 404 if another request deleted it since."""
    try:
        db.refresh(template)
    except InvalidRequestError:
        raise HTTPException(status_code=404, detail=NOT_FOUND)


def _commit(db, template: SubscriptionTemplate, make_default: bool):
    """Save a template. When this request makes it the default, unset the
    other defaults of its format in the same transaction."""
    try:
        if make_default:
            _lock_defaults(db)
            # Write the flag even if the loaded row already said True:
            # that value may be stale.
            flag_modified(template, "is_default")
            db.flush()
            _clear_other_defaults(db, template)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="A template with this name already exists"
        )
    except StaleDataError:
        # Another request deleted the template after it was read.
        db.rollback()
        raise HTTPException(status_code=404, detail=NOT_FOUND)


@router.get("", response_model=list[SubscriptionTemplateSummary])
def list_templates(db: DBDep, format: TemplateFormat | None = Query(None)):
    query = db.query(SubscriptionTemplate)
    if format:
        query = query.filter(SubscriptionTemplate.format == format.value)
    return query.order_by(SubscriptionTemplate.name).all()


@router.post("", response_model=SubscriptionTemplateResponse)
def create_template(new: SubscriptionTemplateCreate, db: DBDep):
    _require_valid(new.format, new.content)
    template = SubscriptionTemplate(
        name=new.name,
        format=new.format.value,
        content=new.content,
        is_default=new.is_default,
    )
    db.add(template)
    _commit(db, template, new.is_default)
    _reload(db, template)
    return _response(db, template)


@router.get("/builtin/{format}", response_model=BuiltinTemplate)
def get_builtin(format: TemplateFormat):
    source, content = builtin_template(format)
    return BuiltinTemplate(format=format, source=source, content=content)


@router.post("/lint", response_model=LintResult)
def lint(request: TemplateLintRequest):
    return lint_template(request.format, request.content)


@router.post("/lint-override", response_model=LintResult)
def lint_host_override(request: OverrideLintRequest):
    return lint_override(request.format, request.override)


@router.post("/preview", response_model=PreviewResponse)
def preview(request: PreviewRequest, db: DBDep):
    """Show exactly what a client would receive from a user's subscription
    link. Unsaved drafts can be previewed; nothing is stored and the user's
    last-update time is left alone."""
    db_user = crud.get_user(db, request.username)
    if not db_user or db_user.removed:
        raise HTTPException(status_code=404, detail="User not found")
    if request.draft:
        _require_valid(request.draft.format, request.draft.content)
    host_draft = None
    if request.host:
        if not crud.get_host(db, request.host.host_id):
            raise HTTPException(status_code=404, detail="Host not found")
        for fmt, value in (
            (TemplateFormat.sing_box, request.host.sing_box_override),
            (TemplateFormat.clash, request.host.clash_override),
        ):
            result = lint_override(fmt, value)
            if not result.valid:
                raise HTTPException(
                    status_code=422, detail=result.model_dump()
                )
        check_xray_template(db, request.host.xray_template_id)
        host_draft = request.host.model_dump()

    settings = SubscriptionSettings.model_validate(
        db.query(Settings.subscription).first()[0]
    )
    user = UserResponse.model_validate(db_user)

    # Same choice, headers and media types as the live link
    # (app/routes/subscription.py). The preview never records a
    # subscription update and never shuffles, so repeated previews match.
    client, rule, matched = request.client.value, None, None
    if request.client == PreviewClient.auto:
        client, rule = resolve_client(
            settings, request.user_agent, request.accept
        )
        matched = rule.pattern.pattern if rule else None
        if client is None:
            return PreviewResponse(
                client="none",
                media_type="application/json",
                headers={},
                body="null",
                note="No User-Agent rule matches, so this client gets a "
                "JSON null instead of a subscription.",
            )
        if client == "block":
            return PreviewResponse(
                client=client,
                status_code=404,
                matched_rule=matched,
                min_version=rule.min_version,
                media_type="application/json",
                headers={},
                body='{"detail":"Not Found"}',
                note="This User-Agent is blocked and gets a 404.",
            )
        if client == "template":
            return PreviewResponse(
                client=client,
                matched_rule=matched,
                min_version=rule.min_version if rule else None,
                media_type=config_mimetype[client],
                headers={},
                body=generate_subscription_template(db_user, settings),
                note=(
                    None
                    if matched is not None
                    else "The Accept header asks for HTML, so the "
                    "subscription page is returned before any rule."
                ),
            )

    body = render_subscription(
        db_user,
        user,
        settings,
        client,
        rule,
        shuffle=False,
        draft_template=(request.draft.model_dump() if request.draft else None),
        host_draft=host_draft,
    )
    fmt = template_format_for(client)
    chosen = (
        db.query(SubscriptionTemplate.name)
        .filter(
            SubscriptionTemplate.id == rule.template_id,
            SubscriptionTemplate.format == fmt.value,
        )
        .scalar()
        if rule and fmt and rule.template_id is not None
        else None
    )
    notes = []
    if (
        chosen is not None
        and request.draft
        and request.draft.format == fmt
        and request.draft.template_id != rule.template_id
    ):
        notes.append(
            "The matched rule uses another saved template, so this preview "
            "does not show your draft."
        )
    if settings.shuffle_configs:
        notes.append(
            "The live link shuffles the order on each request; this "
            "preview keeps the stored order."
        )
    return PreviewResponse(
        client=client,
        matched_rule=matched,
        min_version=rule.min_version if rule else None,
        rule_template=chosen,
        xray_format=(
            rule.xray_format.value if rule and client == "xray" else None
        ),
        media_type=config_mimetype[client],
        headers=subscription_headers(user, settings, user.subscription_url),
        body=body,
        note=" ".join(notes) or None,
    )


@router.get("/hosts/{host_id}/generated", response_model=HostGenerated)
def host_generated(host_id: int, db: DBDep, username: str | None = None):
    """What the panel generates for one host in each client format, before
    any host override is applied. With no user, sample credentials are
    used."""
    host = crud.get_host(db, host_id)
    if not host:
        raise HTTPException(status_code=404, detail="Host not found")
    if username:
        db_user = crud.get_user(db, username)
        if not db_user:
            raise HTTPException(status_code=404, detail="User not found")
        key = db_user.key
        extra = UserResponse.model_validate(db_user).model_dump(
            exclude={"subscription_url", "services", "inbounds"}
        )
    else:
        key = "0" * 32
        extra = {"username": "preview", "used_traffic": 0, "is_active": True}

    chained = [c.chained_host for c in host.chain]
    # Nothing is generated for a host whose next hop was deleted.
    if None in chained or any(
        h.protocol in REMOVED_PROTOCOLS for h in [host, *chained]
    ):
        return HostGenerated(
            xray=None, sing_box=None, clash=None, clash_meta=None
        )
    data = create_config(
        host, key, setup_format_variables(extra), "preview", chained
    )

    def supported(handler):
        return (
            data.transport_type in handler.supported_transports
            and data.protocol in handler.supported_protocols
        )

    return HostGenerated(
        xray=(
            json.dumps(PanelXrayConfig.create_outbounds(data), indent=2)
            if supported(PanelXrayConfig)
            else None
        ),
        sing_box=(
            PanelSingBoxConfig("{}").create_outbound(data)
            if supported(PanelSingBoxConfig) and not chained
            else None
        ),
        clash=(
            PanelClashConfig("{}")._get_node(data)
            if supported(PanelClashConfig) and not chained
            else None
        ),
        clash_meta=(
            PanelClashMetaConfig("{}")._get_node(data)
            if supported(PanelClashMetaConfig) and not chained
            else None
        ),
    )


def check_xray_template(db, template_id: int | None):
    if template_id is None:
        return
    found = (
        db.query(SubscriptionTemplate.id)
        .filter(
            SubscriptionTemplate.id == template_id,
            SubscriptionTemplate.format == TemplateFormat.xray.value,
        )
        .first()
    )
    if not found:
        raise HTTPException(
            status_code=422, detail="xray_template_id is not an Xray template"
        )


@router.get("/{id}", response_model=SubscriptionTemplateResponse)
def get_template(id: int, db: DBDep):
    template = db.get(SubscriptionTemplate, id)
    if not template:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return _response(db, template)


@router.put("/{id}", response_model=SubscriptionTemplateResponse)
def update_template(id: int, modify: SubscriptionTemplateModify, db: DBDep):
    if modify.is_default:
        # Lock before reading, so the read sees the latest defaults.
        _lock_defaults(db)
    # Lock the row too, so a concurrent delete either finishes first (404)
    # or waits for this update.
    template = db.get(SubscriptionTemplate, id, with_for_update=True)
    if not template:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if modify.content is not None:
        _require_valid(TemplateFormat(template.format), modify.content)
        template.content = modify.content
    if modify.name is not None:
        template.name = modify.name.strip()
    if modify.is_default is not None:
        template.is_default = modify.is_default
    _commit(db, template, modify.is_default is True)
    _reload(db, template)
    return _response(db, template)


@router.delete("/{id}")
def delete_template(id: int, db: DBDep):
    # Lock the settings row first, as when saving rules, so no rule can
    # start using this template while it is being deleted.
    settings = db.query(Settings).with_for_update().first()
    template = db.get(SubscriptionTemplate, id, with_for_update=True)
    if not template:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    # Not every database enforces ON DELETE SET NULL (SQLite without the
    # foreign_keys pragma), so release the hosts explicitly.
    db.query(DBInboundHost).filter(
        DBInboundHost.xray_template_id == id
    ).update({DBInboundHost.xray_template_id: None})
    # Rules live in a JSON column: assign a new value so it is saved.
    subscription = settings.subscription
    if any(r.get("template_id") == id for r in subscription["rules"]):
        settings.subscription = {
            **subscription,
            "rules": [
                {**r, "template_id": None} if r.get("template_id") == id else r
                for r in subscription["rules"]
            ],
        }
    db.delete(template)
    db.commit()
    return {}
