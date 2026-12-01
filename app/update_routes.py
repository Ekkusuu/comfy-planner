"""API routes of "Update now" (app/self_update.py): the state, install and cancel. For the app's own UI only: no MCP tool
calls them. While Setup is taking over, the app refuses anything that would start or change something."""
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.self_update import UpdateError

CLOSING = "Comfy Planner is closing to install an update. Try again once it is back."


class InstallRequest(BaseModel):
    version: str                # the version the update check offers
    when_idle: bool = False     # wait for running and waiting work to end, then install


class ClosingGate:
    """Plain ASGI middleware (it leaves the event stream alone): while the state is "installing", changes get a 503."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS") and scope["path"].startswith("/api/"):
            updater = getattr(scope["app"].state, "updater", None)
            if updater is not None and updater.state == "installing":
                return await JSONResponse({"detail": CLOSING}, status_code=503)(scope, receive, send)
        await self.app(scope, receive, send)


def register_update_routes(app):
    app.add_middleware(ClosingGate)

    @app.exception_handler(UpdateError)
    async def _update_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/api/update")
    async def update_state(request: Request):
        """Whether this copy can update itself, and how an update that was started is going."""
        return request.app.state.updater.status()

    @app.post("/api/update/install")
    async def install_update(request: Request, body: InstallRequest):
        """Download, check and install the offered version; answers at once with the state (see Updater)."""
        return await request.app.state.updater.install(body.version, body.when_idle)

    @app.post("/api/update/cancel")
    async def cancel_update(request: Request):
        return await request.app.state.updater.cancel()
