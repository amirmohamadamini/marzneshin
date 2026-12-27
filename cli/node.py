import typer

from app.db import GetDB, crud
from app.models.node import NodeConnectionBackend
from app.utils.system import is_loopback

from . import utils

app = typer.Typer(no_args_is_help=True)

# The port that Marznode listens on unless SERVICE_PORT is set.
LOCAL_NODE_PORT = 53042


@app.command(name="certificate")
def certificate():
    """
    Prints the certificate that the panel shows to nodes

    Nodes need it in SSL_CLIENT_CERT_FILE to accept only this panel.
    """
    with GetDB() as db:
        typer.echo(crud.get_tls_certificate(db).certificate.strip())


@app.command(name="use-tls")
def use_tls():
    """
    Connects to the node on this host with mutual TLS

    `marzneshin node-tls` runs this together with the changes to the node.
    Restart the panel afterwards.
    """
    with GetDB() as db:
        nodes = [
            node
            for node in crud.get_nodes(db)
            if is_loopback(node.address) and node.port == LOCAL_NODE_PORT
        ]
        if not nodes:
            utils.error(f"No node on this host with port {LOCAL_NODE_PORT}!")
        for node in nodes:
            node.connection_backend = NodeConnectionBackend.grpclib
        db.commit()
    utils.success("The panel will use mutual TLS after a restart.")
