"""Opt-in, read-only NBOS protocol reference server (NOT an LRS/NBCL engine).

This separate local-development process runs a finite, side-effect-free NBCL
subset of status/help/integer arithmetic, including bounded inline programs.
It never boots an agent, runs arbitrary code, reads client file paths or
offers debugger operations. Discovery advertises only tested methods.
"""

import os
import re
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from gateway.security import GatewayAuthMiddleware
from gateway.service_identity import PRINCIPAL_SCOPE_KEY
from gateway.nbos_sessions import SessionFault, SessionStore
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_startup_integrity import verify_startup_integrity
from gateway.nbcl_subset import (
    SUPPORTED_COMMANDS, MAX_LOCAL_REGISTERS, SubsetSyntaxError,
    parse_instruction, run_instruction, run_program,
)

app = FastAPI(
    title="NeuralBlitz Read-only NBOS Reference Adapter",
    version="0.1.0",
)
app.add_middleware(GatewayAuthMiddleware)


@app.exception_handler(RequestValidationError)
async def validation_failure(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, headers={"Cache-Control": "no-store"},
                        content={"ok": False, "error": {"code": "invalid_request"}})

# SQLite is strictly opt-in through an absolute, owner-only local path.
# An invalid configuration prevents application startup; it never silently
# downgrades to ephemeral state. Default remains process-memory only.
_persistent_path = os.environ.get("LRS_NBOS_REFERENCE_SQLITE_PATH")
app.state.startup_integrity_verified = verify_startup_integrity(os.environ)
app.state.session_store = (
    SQLiteSessionStore(_persistent_path)
    if _persistent_path is not None else SessionStore()
)

REFERENCE_OPERATIONS = (
    "GET /status",
    "POST /introspect",
    "POST /execute",
    "POST /sessions",
    "GET /sessions/*",
    "POST /sessions/*/execute",
    "DELETE /sessions/*",
)
REFERENCE_COMMANDS = SUPPORTED_COMMANDS


def reference_status():
    """Actual reference-adapter status; never fabricate agent or governance state."""
    return {
        "ok": True,
        "system_status": "read_only_reference",
        "service": "lrs-neuralblitz-readonly-reference",
        "agent_booted": False,
        "execution_engine_available": False,
        "integration_verified": False,
        "governance_core": {
            "charter_status": "unverified",
            "veritas_vpce": {"score": None},
        },
    }


@app.get("/", response_class=HTMLResponse)
async def reference_home():
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>NBOS read-only reference</title></head><body>"
        "<h1>Pre-production research prototype: read-only NBOS reference</h1>"
        "<p>No agent boot, arbitrary NBCL execution, file access or debugger."
        " Only finite, pure commands, bounded inline programs and optional "
        "expiring reference sessions are implemented; SQLite is opt-in.</p>"
        "</body></html>"
    )


@app.get("/nbos/v1/capabilities")
async def reference_capabilities():
    """Describe the exact bounded endpoints implemented by this adapter."""
    return {
        "protocol": "nbos/1",
        "service": "lrs-neuralblitz-readonly-reference",
        "compatible": True,
        "operations": list(REFERENCE_OPERATIONS),
        # POST /execute accepts {command} or {source}; never client file paths.
        "execution_modes": ["command", "source"],
        "subset_interpreter_available": True,
        "local_state_scope": "single_inline_program",
        "max_local_registers": MAX_LOCAL_REGISTERS,
        "reference_sessions": {
            "available": True,
            "storage": (
                "sqlite_wal_local_disk"
                if isinstance(app.state.session_store, SQLiteSessionStore)
                else "process_memory_only"
            ),
            "session_secret_required": True,
            "ttl_seconds_max": 900,
            "max_active": 32,
            "concurrency": (
                "sqlite_begin_immediate_with_expected_version"
                if isinstance(app.state.session_store, SQLiteSessionStore)
                else "serialized_with_expected_version"
            ),
            "mutation_audit": (
                "transactional_sqlite_sha256_chain_offline_only"
                if isinstance(app.state.session_store, SQLiteSessionStore)
                else "none"
            ),
        },
        "supported_commands": list(REFERENCE_COMMANDS),
        "execution_engine_available": False,
        "agent_boot_available": False,
        "debugger_available": False,
    }


@app.get("/status")
async def get_reference_status():
    return reference_status()


@app.post("/introspect")
async def reference_introspect(payload: dict):
    if set(payload) != {"scope"} or payload.get("scope") != "system":
        return JSONResponse(
            status_code=422,
            content={
                "ok": False,
                "error": {"message": "Only read-only 'system' scope is supported"},
            },
        )
    return {
        "ok": True,
        "scope": "system",
        "status": reference_status(),
        "capabilities": await reference_capabilities(),
    }


@app.post("/execute")
async def execute_read_only_command(payload: dict):
    """Evaluate exact command OR bounded inline source; no filesystem access."""
    if set(payload) not in ({"command"}, {"source"}):
        return JSONResponse(
            status_code=422,
            content={
                "ok": False, "completed": False,
                "error": {"message": "Expected exactly command or inline source; no file execution"},
            },
        )
    try:
        if "command" in payload:
            parsed = parse_instruction(payload["command"], line=1)
            value = run_instruction(parsed, reference_status)
            return {"ok": True, "completed": True, "result": value}
        return run_program(payload["source"], reference_status)
    except SubsetSyntaxError as exc:
        # Error messages contain a short classification and line number only,
        # never the caller's source/commands/secrets.
        return JSONResponse(
            status_code=422,
            content={
                "ok": False, "completed": False,
                "error": {"message": str(exc)},
            },
        )


def _session_token(request: Request) -> str:
    """Read exactly one session-secret header; never accept it in URL or JSON."""
    tokens = [
        value for name, value in request.scope.get("headers", [])
        if name.lower() == b"x-nbos-session-token"
    ]
    if len(tokens) != 1 or not re.fullmatch(rb"[A-Za-z0-9_-]{43}", tokens[0]):
        return ""
    return tokens[0].decode("ascii")


def _session_owner(request: Request) -> str | None:
    """Only the authenticated middleware principal may establish ownership."""
    principal = request.scope.get(PRINCIPAL_SCOPE_KEY)
    return principal.service_id if principal is not None else None


def _session_failure(exc: SessionFault) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        headers={"Cache-Control": "no-store"},
        content={"ok": False, "error": {"code": exc.code}},
    )


@app.post("/sessions")
async def create_reference_session(payload: dict, request: Request):
    """Issue a separate short-lived session secret; bearer auth remains mandatory."""
    if set(payload) not in (set(), {"ttl_seconds"}):
        return _session_failure(SessionFault(422, "invalid_session_request"))
    try:
        record = await app.state.session_store.create(
            payload.get("ttl_seconds", 900), owner=_session_owner(request)
        )
        return JSONResponse(
            status_code=201,
            headers={"Cache-Control": "no-store"},
            content=record,
        )
    except SessionFault as exc:
        return _session_failure(exc)


@app.get("/sessions/{session_id}")
async def read_reference_session(session_id: str, request: Request):
    try:
        record = await app.state.session_store.inspect(
            session_id, _session_token(request), owner=_session_owner(request)
        )
        return JSONResponse(
            headers={"Cache-Control": "no-store"}, content=record,
        )
    except SessionFault as exc:
        return _session_failure(exc)


@app.post("/sessions/{session_id}/execute")
async def execute_reference_session(
    session_id: str, request: Request, payload: dict
):
    if set(payload) != {"source", "expected_version"}:
        return _session_failure(SessionFault(422, "invalid_session_execute_request"))
    try:
        record = await app.state.session_store.execute(
            session_id, _session_token(request),
            payload["source"], payload["expected_version"], reference_status,
            owner=_session_owner(request),
        )
        return JSONResponse(
            headers={"Cache-Control": "no-store"}, content=record,
        )
    except SessionFault as exc:
        return _session_failure(exc)
    except SubsetSyntaxError:
        # Do not echo source contents or client-supplied register names.
        return _session_failure(SessionFault(422, "invalid_subset_program"))


@app.delete("/sessions/{session_id}")
async def revoke_reference_session(session_id: str, request: Request):
    try:
        await app.state.session_store.revoke(
            session_id, _session_token(request), owner=_session_owner(request)
        )
        return Response(
            status_code=204, headers={"Cache-Control": "no-store"},
        )
    except SessionFault as exc:
        return _session_failure(exc)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765)
