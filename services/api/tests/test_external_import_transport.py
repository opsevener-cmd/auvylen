"""Transport behaviour of the external portrait import (generated fixtures only).

Production failure (2026-12-17): a ~6.1 MB v3 ZIP POST ended in the browser as a fetch
TypeError ("Upload interrupted") with no audit entry, so the request never reached the
import itself. The route used to refuse uploads (stale Owner sign-in, disabled import,
Origin/CSRF, rate, busy slot) before reading the body; Uvicorn then closes the connection
mid-upload and the status can be lost on the way back through Caddy to the browser.

These tests pin: refusals are answered only after the body is drained (bounded), a
preflight exposes the same checks without an upload, and, when a Caddy binary is
available (CADDY_BIN or PATH), the real ``infra/caddy/routes.caddy`` passes a ~6.1 MB
multipart POST through to FastAPI end to end.
"""

import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import anyio
import pytest
import uvicorn
from aevyra_api.commercial.models import now
from aevyra_api.credits.models import AccountSession
from aevyra_api.routes.studies import EARLY_DRAIN_BYTES
from sqlalchemy import update
from test_credits import ORIGIN, csrf_headers
from test_external_study_portraits import csv_package, fixture_row, seed_counts
from test_studies import BASE, create, setup
from test_studies import credits as credits

ROOT = Path(__file__).resolve().parents[3]
CHUNK = 64 * 1024


def v3_package() -> bytes:
    rows = [fixture_row("London Set", f"p{i:03}", 5 * (i - 90)) for i in range(91, 101)] + [
        fixture_row("Canada Set", f"c{i:03}", 5 * (i + 10)) for i in range(1, 38)
    ]
    contents, _ = csv_package(rows, nested=False)
    return contents


def multipart(archive: bytes) -> tuple[bytes, str]:
    boundary = "auvylen-transport-test"
    review = '{"review_reference": "generated-rights-v1", "rights_confirmed": true}'
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="review"\r\n\r\n{review}\r\n'
        f"--{boundary}\r\nContent-Disposition: form-data; "
        'name="archive"; filename="fixtures.zip"\r\nContent-Type: application/zip\r\n\r\n'
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return head + archive + tail, f"multipart/form-data; boundary={boundary}"


def stale_sign_in(credits) -> None:
    with credits.sessions.begin() as session:
        session.execute(update(AccountSession).values(created_at=now() - timedelta(hours=1)))


def prepared(credits, tmp_path) -> str:
    data = setup(credits, tmp_path)
    data.settings.study_external_import_enabled = True
    study, _ = create(credits)
    seed_counts(credits, data, study)
    return study


def asgi_post(credits, path: str, body: bytes, content_type: str, declared: int | None = None):
    """Drive the ASGI app directly and record when the response starts vs. body delivery."""
    headers = {
        **csrf_headers(credits.client),
        "content-type": content_type,
        "content-length": str(len(body) if declared is None else declared),
        "cookie": "; ".join(f"{k}={v}" for k, v in credits.client.cookies.items()),
    }
    events: list[str] = []
    pieces = [body[i : i + CHUNK] for i in range(0, len(body), CHUNK)]
    status: dict[str, int] = {}
    delivered = 0

    async def receive():
        nonlocal delivered
        if delivered < len(pieces):
            delivered += 1
            events.append("chunk")
            return {
                "type": "http.request",
                "body": pieces[delivered - 1],
                "more_body": delivered < len(pieces),
            }
        await anyio.sleep_forever()

    async def send(message):
        if message["type"] == "http.response.start":
            status["code"] = message["status"]
            events.append("start")

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": BASE + path,
        "raw_path": (BASE + path).encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
        "state": {},
    }
    anyio.run(credits.client.app, scope, receive, send)
    return status["code"], events, len(pieces)


def test_refused_upload_is_answered_after_the_body_is_drained(credits, tmp_path):
    study = prepared(credits, tmp_path)
    body, content_type = multipart(v3_package())
    assert 6_000_000 < len(body) < EARLY_DRAIN_BYTES
    stale_sign_in(credits)
    code, events, pieces = asgi_post(credits, f"/{study}/external-imports", body, content_type)
    assert code == 403
    # Every chunk was read before the response began: the status survives the proxy.
    assert events == ["chunk"] * pieces + ["start"]


def test_oversized_refusal_is_not_drained(credits, tmp_path):
    study = prepared(credits, tmp_path)
    stale_sign_in(credits)
    body, content_type = multipart(b"x" * 1024)
    code, events, _ = asgi_post(
        credits, f"/{study}/external-imports", body, content_type, declared=EARLY_DRAIN_BYTES + 1
    )
    assert code == 403 and events == ["start"]


def test_preflight_logs_its_outcome(credits, tmp_path, caplog):
    study = prepared(credits, tmp_path)
    path = BASE + f"/{study}/external-imports/preflight"
    caplog.set_level("INFO", logger="aevyra.studies.external_import")
    credits.client.post(path, json={}, headers=csrf_headers(credits.client))
    stale_sign_in(credits)
    credits.client.post(path, json={}, headers=csrf_headers(credits.client))
    events = [
        (r.getMessage(), getattr(r, "status_code", None), getattr(r, "detail", None))
        for r in caplog.records
        if r.name == "aevyra.studies.external_import"
    ]
    assert events == [
        ("study_external_import_preflight", 200, None),
        ("study_external_import_preflight", 403, "study_fresh_signin"),
    ]


def test_preflight_reports_the_upload_checks_without_a_body(credits, tmp_path):
    study = prepared(credits, tmp_path)
    path = BASE + f"/{study}/external-imports/preflight"
    ready = credits.client.post(path, json={}, headers=csrf_headers(credits.client))
    assert ready.status_code == 200, ready.text
    assert ready.json() == {"ready": True, "max_request_bytes": 200 * 1024**2, "max_files": 100}
    assert credits.client.post(path, json={}, headers=ORIGIN).status_code == 403
    stale_sign_in(credits)
    stale = credits.client.post(path, json={}, headers=csrf_headers(credits.client))
    assert (stale.status_code, stale.json()["detail"]) == (403, "study_fresh_signin")
    credits.client.app.state.settings.study_external_import_enabled = False
    disabled = credits.client.post(path, json={}, headers=csrf_headers(credits.client))
    assert disabled.json()["detail"] in {"study_external_disabled", "study_fresh_signin"}


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for(port: int) -> None:
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


@contextmanager
def caddy_in_front_of(app) -> Iterator[str]:
    binary = os.environ.get("CADDY_BIN") or shutil.which("caddy")
    if not binary:
        pytest.skip("Caddy binary unavailable; set CADDY_BIN to run the proxy transport test")
    api_port, proxy_port = free_port(), free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=api_port, lifespan="off", log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    wait_for(api_port)
    routes = (ROOT / "infra/caddy/routes.caddy").read_text()
    assert "reverse_proxy api:8000" in routes
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "routes.caddy").write_text(
            routes.replace("api:8000", f"127.0.0.1:{api_port}").replace(
                "web:3000", f"127.0.0.1:{api_port}"
            )
        )
        (folder / "Caddyfile").write_text(
            "{\n\tadmin off\n\tauto_https off\n\tstorage file_system "
            f"{folder / 'data'}\n}}\nhttp://:{proxy_port} {{\n"
            f"\timport {folder / 'routes.caddy'}\n}}\n"
        )
        environment = {**os.environ, "HOME": directory, "XDG_CONFIG_HOME": directory}
        proxy = subprocess.Popen(
            [binary, "run", "--config", str(folder / "Caddyfile"), "--adapter", "caddyfile"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
        )
        try:
            wait_for(proxy_port)
            yield f"http://127.0.0.1:{proxy_port}"
        finally:
            proxy.terminate()
            proxy.wait(10)
            server.should_exit = True
            thread.join(10)


def test_caddy_routes_a_6mb_v3_zip_to_the_import(credits, tmp_path):
    import httpx2

    study = prepared(credits, tmp_path)
    body, content_type = multipart(v3_package())
    assert len(body) > 6_000_000
    endpoint = f"{BASE}/{study}/external-imports"
    cookies = dict(credits.client.cookies.items())

    def throttled() -> Iterator[bytes]:
        for start in range(0, len(body), CHUNK):
            time.sleep(0.002)  # still sending when an early answer would be produced
            yield body[start : start + CHUNK]

    with (
        caddy_in_front_of(credits.client.app) as proxy,
        httpx2.Client(timeout=120, cookies=cookies) as http,
    ):

        def upload() -> "httpx2.Response":
            headers = {
                **csrf_headers(credits.client),
                "content-type": content_type,
                "content-length": str(len(body)),
            }
            return http.post(proxy + endpoint, content=throttled(), headers=headers)

        # Not the 1 MB default: a refused 6.1 MB POST reaches FastAPI and its status arrives.
        with credits.sessions() as session:
            fresh_created = session.query(AccountSession.created_at).first()[0]
        stale_sign_in(credits)
        refused = upload()
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"] == "study_fresh_signin"
        assert refused.headers["x-request-id"]
        assert refused.headers["x-auvylen-upload-policy"] == "external-200MiB"
        with credits.sessions.begin() as session:
            session.execute(update(AccountSession).values(created_at=fresh_created))

        first = upload()
        assert first.status_code == 200, first.text
        result = first.json()
        assert (result["imported"], result["existing"], result["rejected"]) == (47, 0, 0)
        mapped = {row["filename"]: row["photo_id"] for row in result["rows"]}
        assert len(set(mapped.values())) == 47
        replay = upload().json()
        assert (replay["imported"], replay["existing"], replay["rejected"]) == (0, 47, 0)
        view = credits.client.get(BASE + f"/{study}").json()
        assert (view["photo_count"], view["rating_count"]) == (137, 895)

        # Other study routes keep the 1 MB proxy limit (answered by Caddy, not the API).
        other = http.post(
            proxy + f"{BASE}/{study}/ai-annotations",
            content=b"x" * (1024 * 1024 + 1),
            headers={**csrf_headers(credits.client), "content-type": "application/json"},
        )
        assert other.status_code == 413 and "x-request-id" not in other.headers
