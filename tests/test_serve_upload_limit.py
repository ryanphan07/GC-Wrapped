"""The public serve container refuses every file upload, and gets no swap."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest

COMPOSE = Path(__file__).resolve().parents[1] / "docker-compose.yml"
FLAG = "--server.maxUploadSize="


def _services() -> dict[str, str]:
    """The compose file's services by name, each as its own block of text."""
    text = COMPOSE.read_text(encoding="utf-8")
    body = re.split(r"(?m)^services:\n", text)[1]
    body = re.split(r"(?m)^(?=[a-z])", body)[0]  # up to the next top-level key
    parts = re.split(r"(?m)^  ([a-z0-9_-]+):\n", body)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_only_serve_refuses_uploads_and_gets_no_swap() -> None:
    services = _services()
    lines = {n: [line.strip() for line in block.splitlines()] for n, block in services.items()}
    for wanted in (f"- {FLAG}0", "mem_limit: 1g", "memswap_limit: 1g"):
        assert [name for name, block in lines.items() if wanted in block] == ["serve"], wanted


def _shipped_limit() -> int:
    (value,) = re.findall(rf"- {re.escape(FLAG)}(\d+)", _services()["serve"])
    return int(value)


class _Runtime:
    """Stands in for Streamlit's runtime: every session is open."""

    def is_active_session(self, session_id: str) -> bool:
        return True


@pytest.fixture
def options() -> Iterator[None]:
    pytest.importorskip("streamlit")
    from streamlit import config

    names = ("server.maxUploadSize", "server.enableXsrfProtection")
    before = {name: config.get_option(name) for name in names}
    # XSRF is a separate check: a stranger gets a token with the page, so it stops no upload here.
    config.set_option("server.enableXsrfProtection", False)
    try:
        yield
    finally:
        for name, value in before.items():
            config.set_option(name, value)


def _upload(limit: int, *, streamed: bool) -> tuple[int, int]:
    """Send one file to Streamlit's real upload route: the status, and the bytes then held."""
    from streamlit import config
    from streamlit.runtime import Runtime
    from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
    from streamlit.web.server.starlette.starlette_routes import create_upload_routes

    applications = pytest.importorskip("starlette.applications")
    testclient = pytest.importorskip("starlette.testclient")

    config.set_option("server.maxUploadSize", limit)
    manager = MemoryUploadedFileManager("/_stcore/upload_file")
    routes = create_upload_routes(cast(Runtime, _Runtime()), manager, None)
    body = (
        b'--x\r\nContent-Disposition: form-data; name="f"; filename="f.bin"\r\n'
        b"Content-Type: application/octet-stream\r\n\r\n" + b"a" * 900_000 + b"\r\n--x--\r\n"
    )
    content = (body[i : i + 65536] for i in range(0, len(body), 65536)) if streamed else body
    with testclient.TestClient(applications.Starlette(routes=routes)) as client:
        response = client.put(
            "/_stcore/upload_file/session/file",
            content=content,
            headers={"Content-Type": "multipart/form-data; boundary=x"},
        )
    assert ("content-length" in response.request.headers) is not streamed
    held = sum(len(f.data) for files in manager.file_storage.values() for f in files.values())
    return response.status_code, held


@pytest.mark.integration
@pytest.mark.parametrize("streamed", [False, True])
def test_shipped_limit_stores_nothing(options: None, streamed: bool) -> None:
    assert _upload(_shipped_limit(), streamed=streamed) == (413, 0)


@pytest.mark.integration
def test_control_a_limit_of_one_accepts_the_same_file(options: None) -> None:
    assert _upload(1, streamed=False) == (204, 900_000)
