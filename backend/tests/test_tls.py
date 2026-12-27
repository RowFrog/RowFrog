"""One TLS setup per process (rowfrog/tls.py): the same one httpx builds by itself, built once,
and never changed afterwards, since every club and lake connection of a run uses it."""

import re
import ssl
from pathlib import Path

import httpx

from rowfrog import tls

BACKEND = Path(__file__).resolve().parents[1]


def test_it_checks_certificates_and_host_names():
    context = tls.context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_it_trusts_the_same_authorities_as_httpx_by_itself():
    ours, theirs = tls.context(), httpx.create_ssl_context()
    assert ours.cert_store_stats() == theirs.cert_store_stats()
    assert sorted(map(repr, ours.get_ca_certs())) == sorted(map(repr, theirs.get_ca_certs()))
    assert (ours.minimum_version, ours.options) == (theirs.minimum_version, theirs.options)


def test_it_is_built_once_per_process():
    assert tls.context() is tls.context()


def test_the_club_and_lake_clients_use_it():
    api = (BACKEND / "rowfrog" / "api.py").read_text(encoding="utf-8")
    assert api.count("httpx.AsyncClient(verify=tls.context())") == 2
    assert "httpx.AsyncClient()" not in api


def test_no_code_changes_the_shared_setup():
    """Changing it (no certificate check, other authorities, other ciphers) would change every
    connection of a run, so only tls.py may build it and nothing may set anything on it."""
    changes = re.compile(r"tls\.context\(\)\s*\.\s*(\w+)\s*(=|\()")
    found = []
    for path in [*(BACKEND / "rowfrog").rglob("*.py"), *(BACKEND.parent / "scripts").rglob("*.py")]:
        for match in changes.finditer(path.read_text(encoding="utf-8")):
            found.append(f"{path.name}: {match.group(0)}")
    assert found == []

