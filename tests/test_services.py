from pathlib import Path
from types import SimpleNamespace

from alembic import command
from alembic.config import Config
from fastapi_pagination import Page, Params, set_page, set_params
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.db.models import Inbound, Service, User
from app.models.service import ServiceResponse
from app.routes.service import get_services, services_available


def test_service_page_batches_ids_and_respects_access():
    engine = create_engine("sqlite://")
    config = Config(attributes={"connection": engine})
    migrations = (
        Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"
    )
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")
    admin = SimpleNamespace(
        id=42, is_sudo=True, all_services_access=False, service_ids=[]
    )
    with Session(engine) as db:
        assert not services_available(db, admin)
        services = [Service(id=i, name=f"plan-{i}") for i in range(1, 11)]
        services[0].users = [
            User(id=1, username="active"),
            User(id=2, username="removed", removed=True),
        ]
        services[0].inbounds = [Inbound(id=3, tag="test", config="{}")]
        db.add_all(services)
        db.commit()

    queries = []
    event.listen(
        engine, "before_cursor_execute", lambda *args: queries.append(args[2])
    )
    with (
        Session(engine) as db,
        set_page(Page[ServiceResponse]),
        set_params(Params(page=1, size=10)),
    ):
        page = get_services(db, admin, name=None)
        assert page.total == 10
        assert len(queries) == 4
        by_id = {item.id: item for item in page.items}
        assert by_id[1].user_ids == [1]
        assert by_id[1].inbound_ids == [3]
        assert not by_id[2].user_ids
        assert services_available(db, admin)

        admin.is_sudo = False
        assert not services_available(db, admin)
        assert get_services(db, admin, name=None).items == []
        admin.service_ids = [2]
        assert services_available(db, admin)
        assert get_services(db, admin, name="plan-1").total == 0
        assert get_services(db, admin, name=None).items == [by_id[2]]
        admin.all_services_access = True
        assert get_services(db, admin, name=None).total == 10
    engine.dispose()
