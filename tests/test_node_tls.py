import asyncio
import ssl
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from app.utils.crypto import create_secure_context, generate_certificate


def test_node_server_verification(tmp_path):
    client = generate_certificate()
    cert, key = tmp_path / "client.pem", tmp_path / "client.key"
    cert.write_text(client["cert"])
    key.write_text(client["key"])

    def context(ca):
        return create_secure_context(str(cert), str(key), ca)

    legacy = context(None)
    assert legacy.verify_mode == ssl.CERT_NONE
    with pytest.raises(FileNotFoundError):
        context(str(tmp_path / "missing.pem"))
    with pytest.raises(OSError):
        context("")

    server_key = generate_certificate()["key"]
    private = serialization.load_pem_private_key(server_key.encode(), None)
    now = datetime.now(timezone.utc)
    name = x509.Name(
        [x509.NameAttribute(x509.NameOID.COMMON_NAME, "node.test")]
    )
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("node.test")]), False
        )
        .sign(private, hashes.SHA256())
    )
    trusted = tmp_path / "server.pem"
    trusted.write_bytes(server_cert.public_bytes(serialization.Encoding.PEM))
    server_keyfile = tmp_path / "server.key"
    server_keyfile.write_text(server_key)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(trusted, server_keyfile)
    server.load_verify_locations(cafile=str(cert))
    server.verify_mode = ssl.CERT_REQUIRED

    async def check():
        listener = await asyncio.start_server(
            lambda reader, writer: writer.close(), "127.0.0.1", 0, ssl=server
        )
        async with listener:
            address = listener.sockets[0].getsockname()

            async def connect(ctx, hostname):
                _, writer = await asyncio.open_connection(
                    *address, ssl=ctx, server_hostname=hostname
                )
                writer.close()
                await writer.wait_closed()

            verified = context(str(trusted))
            await connect(verified, "node.test")
            with pytest.raises(ssl.SSLCertVerificationError):
                await connect(verified, "other.test")
            with pytest.raises(ssl.SSLCertVerificationError):
                await connect(context(str(cert)), "node.test")
            await connect(legacy, "other.test")

    asyncio.run(asyncio.wait_for(check(), timeout=10))
