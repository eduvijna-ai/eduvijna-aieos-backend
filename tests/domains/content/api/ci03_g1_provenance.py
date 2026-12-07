"""CI03-G1 PG18 provenance collection (runtime SQL + repo pins)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

import os

from tools.release.common import (
    EXPECTED_MIGRATION_HEAD,
    EXPECTED_OPENAPI_SHA256,
    assert_openapi_digest,
    derive_and_validate_migration_head,
    sha256_file,
)

CI03_G1_BASELINE_MIGRATION_HEAD = "a360s010005"
CI03_G1_BASELINE_OPENAPI_SHA256 = (
    "0061BCF6065FAFA184F196829A87AF98ADEDFCE6B633D45704141A5B48045D22"
)


def expected_migration_head_for_run() -> str:
    if os.environ.get("CI03_G1_BASELINE_MODE") == "1":
        return CI03_G1_BASELINE_MIGRATION_HEAD
    return EXPECTED_MIGRATION_HEAD


def expected_openapi_sha256_for_run() -> str:
    if os.environ.get("CI03_G1_BASELINE_MODE") == "1":
        return CI03_G1_BASELINE_OPENAPI_SHA256
    return EXPECTED_OPENAPI_SHA256


def openapi_digest_at_repo_root(root: Path) -> str:
    path = root / "contracts" / "openapi" / "aieos-v1.json"
    return sha256_file(path)

REPO_ROOT = Path(__file__).resolve().parents[4]


def git_head_sha(repo_root: Path | None = None) -> str:
    root = repo_root or REPO_ROOT
    return (
        subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            text=True,
        )
        .strip()
    )


def application_gate_module_path() -> str:
    import aieos.domains.content.application.http_append as mod

    path = getattr(mod, "__file__", None)
    if path is None:
        raise RuntimeError("http_append module has no __file__")
    return str(Path(path).resolve())


def collect_runtime_db_provenance(runtime_engine: Engine) -> dict[str, Any]:
    with runtime_engine.connect() as conn:
        server_version = str(
            conn.execute(text("SHOW server_version")).scalar_one()
        )
        current_user = str(conn.execute(text("SELECT current_user")).scalar_one())
        row_security_active = str(
            conn.execute(text("SHOW row_security")).scalar_one()
        )
        role = conn.execute(
            text(
                "SELECT rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user"
            )
        ).one()
        contents_rls = conn.execute(
            text(
                "SELECT c.relrowsecurity "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'content' AND c.relname = 'contents'"
            )
        ).scalar_one()
        versions_rls = conn.execute(
            text(
                "SELECT c.relrowsecurity "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'content' AND c.relname = 'content_versions'"
            )
        ).scalar_one()
    return {
        "db_server_version": server_version,
        "pg_major": server_version.split(".", 1)[0],
        "runtime_current_user": current_user,
        "runtime_role": current_user,
        "row_security_active": row_security_active,
        "runtime_rolsuper": bool(role.rolsuper),
        "runtime_rolbypassrls": bool(role.rolbypassrls),
        "content_contents_rls_enabled": bool(contents_rls),
        "content_versions_rls_enabled": bool(versions_rls),
    }


def runtime_security_write_denied(runtime_engine: Engine) -> bool:
    try:
        with runtime_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO security.principals "
                    "(principal_id, principal_kind, status) "
                    "VALUES ('00000000-0000-7000-8000-000000000099', 'HUMAN', 'ACTIVE')"
                )
            )
    except DBAPIError:
        return True
    return False


def collect_repo_provenance(repo_root: Path | None = None) -> dict[str, Any]:
    root = repo_root or REPO_ROOT
    alembic_head = derive_and_validate_migration_head(root)
    if os.environ.get("CI03_G1_BASELINE_MODE") == "1":
        openapi_sha = openapi_digest_at_repo_root(root)
        expected_openapi = expected_openapi_sha256_for_run()
        if openapi_sha != expected_openapi:
            raise RuntimeError("unexpected baseline openapi digest")
    else:
        openapi_sha = assert_openapi_digest(root)
    expected_head = expected_migration_head_for_run()
    if alembic_head != expected_head:
        raise RuntimeError(
            f"unexpected alembic head {alembic_head} (expected {expected_head})"
        )
    return {
        "alembic_head": alembic_head,
        "openapi_sha256": openapi_sha,
        "application_module": application_gate_module_path(),
        "git_head_sha": git_head_sha(root),
    }


def collect_matrix_provenance(runtime_engine: Engine) -> dict[str, Any]:
    if not runtime_security_write_denied(runtime_engine):
        raise RuntimeError("runtime engine must not write security.principals")
    return {
        **collect_runtime_db_provenance(runtime_engine),
        **collect_repo_provenance(),
        "runtime_security_write_denied": True,
    }