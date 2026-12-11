from datetime import datetime
from typing import Union

import jinja2

from app.config.env import CUSTOM_TEMPLATES_DIRECTORY
from .filters import CUSTOM_FILTERS

template_directories = ["app/templates"]
if CUSTOM_TEMPLATES_DIRECTORY:
    # User's templates have priority over default templates
    template_directories.insert(0, CUSTOM_TEMPLATES_DIRECTORY)

# This env renders the home and subscription HTML pages (including custom
# ones with any file name), so escape by default: subscription links carry
# admin-set host remarks and addresses that must not inject markup or script.
# Plain script/data files pulled in with {% include %} are left as they are.
env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(template_directories),
    autoescape=jinja2.select_autoescape(
        disabled_extensions=("js", "css", "json", "txt", "yml", "yaml"),
        default_for_string=True,
        default=True,
    ),
)
env.filters.update(CUSTOM_FILTERS)
env.globals["now"] = datetime.utcnow


def render_template(template: str, context: Union[dict, None] = None) -> str:
    return env.get_template(template).render(context or {})
