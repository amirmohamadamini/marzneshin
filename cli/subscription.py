import os
from enum import StrEnum
from typing import Optional

import typer

from app.db import GetDB
from app.utils.share import generate_subscription

from . import utils

app = typer.Typer(no_args_is_help=True)


class ConfigFormat(StrEnum):
    v2ray = "v2ray"
    clash = "clash"
    links = "links"
    clash_meta = "clash-meta"
    xray = "xray"
    sing_box = "sing-box"


@app.command(name="get-link")
def get_link(
    username: str = typer.Option(..., *utils.FLAGS["username"], prompt=True)
):
    """
    Prints the given user's subscription link.

    Set SUBSCRIPTION_URL_PREFIX or the owner prefix for an absolute link.
    """
    with GetDB() as db:
        user = utils.get_user(db, username)
        print(user.subscription_url)


@app.command(name="get-config")
def get_config(
    username: str = typer.Option(..., *utils.FLAGS["username"], prompt=True),
    config_format: ConfigFormat = typer.Option(
        ..., *utils.FLAGS["format"], prompt=True
    ),
    output_file: Optional[str] = typer.Option(
        None,
        *utils.FLAGS["output_file"],
        help="Writes the generated config in the file if provided",
    ),
    as_base64: bool = typer.Option(
        False,
        "--base64",
        is_flag=True,
        help="Encodes output in base64 format if present",
    ),
):
    """
    Print the generated configuration or use --output to create a private file.
    """
    with GetDB() as db:
        user = utils.get_user(db, username)
        conf: str = generate_subscription(
            user=user,
            config_format=(
                "links"
                if config_format == ConfigFormat.v2ray
                else config_format.value
            ),
            as_base64=as_base64,
        )

        if output_file:
            try:
                with open(
                    output_file,
                    "x",
                    encoding="utf-8",
                    opener=lambda path, flags: os.open(path, flags, 0o600),
                ) as out_file:
                    out_file.write(conf)
            except OSError as exc:
                utils.error(f"Cannot write {output_file}: {exc.strerror}")

            utils.success(
                f'{username}\'s configuration in "{config_format.value}" format'
                f' successfully saved to "{output_file}".'
            )
        else:
            typer.echo(conf)
