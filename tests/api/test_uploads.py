"""Tests for secure library file uploads (SEC-57 & Decision D48)."""

from pathlib import Path

import pytest

from techradar.api.uploads import (
    MAX_UPLOAD_SIZE_BYTES,
    SecurityError,
    sanitize_upload_filename,
    save_library_upload,
)


def test_upload_name_cannot_escape(tmp_path: Path) -> None:
    """Filenames with traversal components cannot escape the upload directory."""
    traversal_inputs = [
        "../../etc/passwd.pdf",
        "/etc/shadow.txt",
        r"..\..\system32\calc.docx",
        "../../../malicious.epub",
        "nested/../../secret.mp4",
    ]

    for raw_name in traversal_inputs:
        saved = save_library_upload(raw_name, b"test content", tmp_path)
        assert saved.exists()
        assert saved.is_file()
        # Verify the saved file is strictly within tmp_path
        assert saved.resolve().is_relative_to(tmp_path.resolve())
        assert ".." not in saved.name
        assert "/" not in saved.name
        assert "\\" not in saved.name

    # Raw traversal tokens with no valid file extension are completely rejected
    invalid_traversals = ["../../", "/etc/", r"..\..", "..", "."]
    for bad in invalid_traversals:
        with pytest.raises((ValueError, SecurityError)):
            sanitize_upload_filename(bad)
        with pytest.raises((ValueError, SecurityError)):
            save_library_upload(bad, b"test content", tmp_path)


def test_upload_valid_file_saved_with_safe_permissions(tmp_path: Path) -> None:
    """Clean files are saved with mode 0o600 inside the upload directory."""
    data = b"%PDF-1.4 test document content"
    filename = "standard_document.pdf"

    saved = save_library_upload(filename, data, tmp_path)
    assert saved.exists()
    assert saved.read_bytes() == data
    assert saved.resolve().is_relative_to(tmp_path.resolve())

    # Permissions must be 0o600 (owner read/write only)
    file_mode = saved.stat().st_mode & 0o777
    assert file_mode == 0o600


def test_upload_size_limit_enforced(tmp_path: Path) -> None:
    """Uploads exceeding 300MB must raise ValueError."""
    # Size limit is exactly 300 MB
    oversized = MAX_UPLOAD_SIZE_BYTES + 1

    # Simulate oversized data without allocating huge memory if possible, or using a slice
    # In Python, bytearray can be allocated or we can mock/check length
    class FakeOversizedBytes:
        def __len__(self) -> int:
            return oversized

    # Pass object with len > 300MB
    with pytest.raises(ValueError, match="exceeds 300MB limit"):
        save_library_upload("toolarge.pdf", FakeOversizedBytes(), tmp_path)  # type: ignore[arg-type]

    # Valid payload size under 300MB succeeds
    saved = save_library_upload("small.pdf", b"small payload", tmp_path)
    assert saved.exists()


def test_disallowed_extension_rejected(tmp_path: Path) -> None:
    """Disallowed extensions like .exe, .sh, .php must be rejected."""
    bad_extensions = [
        "virus.exe",
        "script.sh",
        "backdoor.php",
        "exploit.bat",
        "source.py",
        "archive.zip",
        "package.tar.gz",
        "noextension",
    ]

    for bad in bad_extensions:
        with pytest.raises(ValueError, match="Disallowed file extension"):
            sanitize_upload_filename(bad)

        with pytest.raises(ValueError, match="Disallowed file extension"):
            save_library_upload(bad, b"payload", tmp_path)


def test_null_bytes_and_non_printable_rejected(tmp_path: Path) -> None:
    """Null bytes and non-printable characters are rejected."""
    with pytest.raises((ValueError, SecurityError), match="Null bytes"):
        sanitize_upload_filename("test\x00file.pdf")

    with pytest.raises((ValueError, SecurityError), match="Non-printable"):
        sanitize_upload_filename("test\x07bell.pdf")


def test_upload_refuses_symlink_and_existing_file(tmp_path: Path) -> None:
    """SEC-57: O_NOFOLLOW | O_CREAT | O_EXCL blocks symlinks and overwrites."""
    target = tmp_path / "target.pdf"
    target.write_bytes(b"original")
    link = tmp_path / "linked.pdf"
    link.symlink_to(target)

    with pytest.raises(SecurityError):
        save_library_upload("linked.pdf", b"overwrite", tmp_path)
    assert target.read_bytes() == b"original"

    dangling = tmp_path / "dangling.pdf"
    dangling.symlink_to(tmp_path / "nonexistent.pdf")
    with pytest.raises(SecurityError):
        save_library_upload("dangling.pdf", b"new", tmp_path)
    assert not (tmp_path / "nonexistent.pdf").exists()

    with pytest.raises(FileExistsError):
        save_library_upload("target.pdf", b"clobber", tmp_path)
    assert target.read_bytes() == b"original"


def test_upload_refuses_symlink_directory(tmp_path: Path) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "link_dir"
    link_dir.symlink_to(real_dir)
    with pytest.raises(SecurityError):
        save_library_upload("doc.pdf", b"data", link_dir)
    assert list(real_dir.iterdir()) == []


# --- HTTP route POST /v1/library/uploads (SEC-57, D48) ---------------------------------


def _upload_client(
    secrets_dir: Path,
    uploads_dir: Path,
    *,
    max_bytes: int | None = None,
    max_dir_bytes: int | None = None,
    max_per_hour: int | None = None,
):
    from starlette.testclient import TestClient

    from techradar.api import deps
    from techradar.api.main import create_app
    from techradar.api.uploads import UPLOAD_DIR_MAX_BYTES, UPLOADS_PER_HOUR, UploadLimits
    from tests.api.conftest import FakeDefer, FakeSession, api_settings, use_fakes

    app = create_app(api_settings(secrets_dir, data_dir=uploads_dir.parent))
    defer = FakeDefer()
    use_fakes(app, FakeSession(), defer)
    app.dependency_overrides[deps.get_uploads_dir] = lambda: uploads_dir
    if max_bytes is not None or max_dir_bytes is not None or max_per_hour is not None:
        limits = UploadLimits(
            max_bytes=max_bytes if max_bytes is not None else MAX_UPLOAD_SIZE_BYTES,
            max_dir_bytes=max_dir_bytes if max_dir_bytes is not None else UPLOAD_DIR_MAX_BYTES,
            max_per_hour=max_per_hour if max_per_hour is not None else UPLOADS_PER_HOUR,
        )
        app.dependency_overrides[deps.get_upload_limits] = lambda: limits
    return TestClient(app), defer


def test_http_upload_lands_in_uploads_dir_and_defers_index_sync(
    tmp_path: Path, secrets_dir: Path
) -> None:
    from urllib.parse import quote

    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    client, defer = _upload_client(secrets_dir, uploads_dir)
    payload = b"%PDF-1.7 " + b"a" * 70_000  # > 65,536 general JSON cap, < 300 MB upload cap
    r = client.post(
        "/v1/library/uploads",
        headers={
            **AUTH,
            "X-TR-Filename": quote("Indian Economy.pdf"),
            "Content-Type": "application/octet-stream",
        },
        content=payload,
    )
    assert r.status_code == 201
    body = r.json()
    assert body == {"name": "Indian Economy.pdf", "size_bytes": len(payload), "queued": True}
    saved = uploads_dir / "Indian Economy.pdf"
    assert saved.read_bytes() == payload
    assert (saved.stat().st_mode & 0o777) == 0o600
    assert defer.calls == [("techradar.worker.tasks.index_sync", {})]


def test_http_upload_does_not_loosen_body_limit_on_other_routes(
    tmp_path: Path, secrets_dir: Path
) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    client, _ = _upload_client(secrets_dir, uploads_dir)
    assert client.post("/v1/ping", headers=AUTH, content=b"x" * 70_000).status_code == 413
    assert client.post("/v1/ask", headers=AUTH, content=b"x" * 70_000).status_code == 413


def test_http_upload_traversal_name_stays_inside_uploads_dir(
    tmp_path: Path, secrets_dir: Path
) -> None:
    from urllib.parse import quote

    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    client, _ = _upload_client(secrets_dir, uploads_dir)
    r = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": quote("../../etc/passwd.pdf")},
        content=b"%PDF-1.7 safe",
    )
    assert r.status_code == 201
    assert r.json()["name"] == "etc_passwd.pdf"
    assert [p.name for p in uploads_dir.iterdir()] == ["etc_passwd.pdf"]


def test_http_upload_refuses_disallowed_type_and_leaves_nothing(
    tmp_path: Path, secrets_dir: Path
) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    uploads_dir.mkdir()
    client, defer = _upload_client(secrets_dir, uploads_dir)
    r = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": "tool.exe"},
        content=b"MZ",
    )
    assert r.status_code == 415
    assert "tool.exe" not in r.text
    assert list(uploads_dir.iterdir()) == []
    assert defer.calls == []


def test_http_upload_too_large_leaves_nothing(tmp_path: Path, secrets_dir: Path) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    uploads_dir.mkdir()
    client, defer = _upload_client(secrets_dir, uploads_dir, max_bytes=1024)
    r = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": "big.pdf"},
        content=b"x" * 2048,
    )
    assert r.status_code == 413
    assert list(uploads_dir.iterdir()) == []
    assert defer.calls == []


def test_http_upload_folder_full_507_and_leaves_nothing(tmp_path: Path, secrets_dir: Path) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    uploads_dir.mkdir()
    (uploads_dir / "existing.pdf").write_bytes(b"a" * 900)
    client, defer = _upload_client(secrets_dir, uploads_dir, max_dir_bytes=1000)
    r = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": "second.pdf"},
        content=b"b" * 200,
    )
    assert r.status_code == 507
    assert [p.name for p in uploads_dir.iterdir()] == ["existing.pdf"]
    assert defer.calls == []


def test_http_upload_rate_limit_429(tmp_path: Path, secrets_dir: Path) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    client, _ = _upload_client(secrets_dir, uploads_dir, max_per_hour=2)
    for i in range(2):
        r = client.post(
            "/v1/library/uploads",
            headers={**AUTH, "X-TR-Filename": f"doc{i}.pdf"},
            content=b"%PDF-1.7",
        )
        assert r.status_code == 201
    r3 = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": "doc3.pdf"},
        content=b"%PDF-1.7",
    )
    assert r3.status_code == 429


def test_http_upload_collision_gets_unique_name(tmp_path: Path, secrets_dir: Path) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    client, _ = _upload_client(secrets_dir, uploads_dir)
    r1 = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": "notes.pdf"},
        content=b"first",
    )
    r2 = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": "notes.pdf"},
        content=b"second",
    )
    assert r1.status_code == 201 and r1.json()["name"] == "notes.pdf"
    assert r2.status_code == 201 and r2.json()["name"] == "notes (2).pdf"
    assert (uploads_dir / "notes.pdf").read_bytes() == b"first"
    assert (uploads_dir / "notes (2).pdf").read_bytes() == b"second"


def test_http_upload_requires_auth_and_filename_and_nonempty_body(
    tmp_path: Path, secrets_dir: Path
) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    client, _ = _upload_client(secrets_dir, uploads_dir)
    assert client.post("/v1/library/uploads", content=b"%PDF").status_code == 401
    assert client.post("/v1/library/uploads", headers=AUTH, content=b"%PDF").status_code == 400
    assert (
        client.post(
            "/v1/library/uploads",
            headers={**AUTH, "X-TR-Filename": "a" * 260 + ".pdf"},
            content=b"%PDF",
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/v1/library/uploads",
            headers={**AUTH, "X-TR-Filename": "empty.pdf"},
            content=b"",
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/v1/library/uploads",
            headers={
                **AUTH,
                "X-TR-Filename": "doc.pdf",
                "Content-Type": "multipart/form-data; boundary=abc",
            },
            content=b"--abc--",
        ).status_code
        == 415
    )


def test_http_upload_body_limit_rejects_declared_oversize_content_length(
    tmp_path: Path, secrets_dir: Path
) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    uploads_dir.mkdir()
    client, _ = _upload_client(secrets_dir, uploads_dir)
    r = client.post(
        "/v1/library/uploads",
        headers={
            **AUTH,
            "X-TR-Filename": "huge.pdf",
            "Content-Length": str(MAX_UPLOAD_SIZE_BYTES + 1),
        },
        content=b"",
    )
    assert r.status_code == 413
    assert list(uploads_dir.iterdir()) == []


def test_http_upload_refuses_symlink_in_uploads_dir(tmp_path: Path, secrets_dir: Path) -> None:
    from tests.api.conftest import AUTH

    uploads_dir = tmp_path / "library-uploads"
    uploads_dir.mkdir()
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"original")
    (uploads_dir / "linked.pdf").symlink_to(outside)

    client, defer = _upload_client(secrets_dir, uploads_dir)
    r = client.post(
        "/v1/library/uploads",
        headers={**AUTH, "X-TR-Filename": "linked.pdf"},
        content=b"overwrite",
    )
    assert r.status_code == 400
    assert outside.read_bytes() == b"original"
    assert defer.calls == []
