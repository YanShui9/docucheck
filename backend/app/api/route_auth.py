"""Authorize every /api/v1 route after FastAPI resolves its path parameters."""

from fastapi import Request
from fastapi.routing import APIRoute
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from ..db.case_assessment import AssessmentError
from ..db.models import cases


def _authorize(request: Request):
    """Keep synchronous authentication and permission SQL off the ASGI loop."""
    principal = request.app.state.authenticator.authenticate(request.headers.get("authorization"))
    workspace = request.app.state.workspace
    params = request.path_params
    action = "read" if request.method in {"GET", "HEAD"} else "write"
    if request.method == "DELETE":
        action = "owner"
    if "case_id" in params:
        workspace.require_case(params["case_id"], principal, action)
    elif "conversation_id" in params:
        workspace.require_case(workspace.case_for_conversation(params["conversation_id"]), principal, action)
    elif "run_id" in params:
        workspace.require_case(workspace.case_for_run(params["run_id"]), principal, action)
    elif "project_id" in params:
        project_action = "owner" if request.url.path.endswith("/members") and request.method == "POST" else action
        workspace.require_project(params["project_id"], principal, project_action)
    return principal


def _require_open(request):
    if request.method in {"GET", "HEAD", "DELETE"} or request.url.path.endswith("/archive"):
        return
    params, workspace = request.path_params, request.app.state.workspace
    case_id = params.get("case_id")
    if "conversation_id" in params:
        case_id = workspace.case_for_conversation(params["conversation_id"])
    elif "run_id" in params:
        case_id = workspace.case_for_run(params["run_id"])
    if case_id:
        with workspace.engine.connect() as conn:
            archived = conn.scalar(select(cases.c.archived_at).where(cases.c.id == case_id))
        if archived is not None:
            raise AssessmentError("case_archived")


class AuthorizedRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def authorized(request: Request):
            authenticator = request.app.state.authenticator
            if authenticator.enabled:
                request.state.principal = await run_in_threadpool(_authorize, request)
            await run_in_threadpool(_require_open, request)
            return await original(request)

        return authorized
