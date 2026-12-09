"""How providers, connections and the model in use are shown to the UI (and to MCP agents, through get_settings): everything but secrets."""
from urllib.parse import urlsplit

from app.llm.connections import LOCAL, Connection
from app.llm.providers import catalog
from app.llm.secrets import user_env


def public_address(url: str) -> str:
    """An address as it may be shown: without any user name or password."""
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl() if parts.username or parts.password else url


def method_label(conn: Connection) -> str:
    return conn.vendor_spec.method("login" if conn.method == "login" else "key").label


def detail(conn: Connection, runtime) -> str:
    """How the provider is connected, as one short line: 'API key', 'Signed in as name@example.com', 'Environment variable OPENAI_API_KEY'."""
    if conn.method == "login":
        email = runtime.logins.account(conn.provider)["email"]
        return f"Signed in as {email}" if email else "Signed in"
    if conn.method == "env":
        return f"Environment variable {conn.env}"
    if conn.vendor == "custom":
        where = public_address(conn.base_url).removeprefix("https://")
        return f"{where} · API key" if runtime.store.exists(conn.secret_name) else where
    return "API key"


def problem(conn: Connection, runtime) -> str:
    """Why a connected provider can't be used right now ('' when it can)."""
    if conn.method == "login":
        account = runtime.logins.account(conn.provider)
        if account["signed_in"]:
            return ""
        return "The sign-in has expired. Connect again." if account["needs_login"] else "Not signed in. Connect again."
    if conn.method == "env":
        return "" if user_env(conn.env) else f"The variable {conn.env} is empty or not set. It is read from the Windows user environment."
    if conn.vendor == "custom" or runtime.store.exists(conn.secret_name):
        return ""
    return "The saved key is missing. Connect again."


def local_problem(config) -> str:
    if not config.llm_binary.is_file():
        return "llama-server was not found. Set its path in Settings, under Advanced model settings."
    model = config.llm_models.get(config.llm_model)
    return "" if model is not None and model.is_file() else "The local model file was not found. Choose a model in Settings."


def connection_view(conn: Connection, runtime) -> dict:
    why = problem(conn, runtime)
    return {"method": conn.method, "method_label": method_label(conn), "detail": detail(conn, runtime), "env_var": conn.env,
            "base_url": public_address(conn.base_url), "problem": why, "ready": not why}


def destination(conn: Connection | None) -> str:
    """Where requests go, as one short name: the provider, or the host of a custom address."""
    if conn is None:
        return "this PC"
    return (conn.host or conn.label) if conn.vendor == "custom" else conn.label


def active_view(config) -> dict:
    a = config.active
    return {"provider": a.vendor, "provider_label": "Local" if a.is_local else a.connection.label, "model": a.model, "thinking": a.thinking,
            "label": a.label, "sends_off_pc": a.sends_off_pc, "destination": destination(a.connection)}


def method_view(method: catalog.Method, vendor: catalog.Vendor) -> dict:
    spec = catalog.provider(method.provider)
    return {"kind": method.kind, "label": method.label, "provider": method.provider, "env_hint": spec.env_hint,
            "needs_base_url": vendor.id == "custom", "key_optional": vendor.id == "custom"}


def provider_view(vendor: catalog.Vendor, config, runtime) -> dict:
    out = {"id": vendor.id, "label": vendor.label, "blurb": vendor.blurb, "built_in": vendor.id == LOCAL,
           "methods": [method_view(m, vendor) for m in vendor.methods]}
    conn = config.connection(vendor.id)
    if vendor.id == LOCAL:
        out.update(connected=True, connection=None, problem=local_problem(config), detail="Built in · runs on this PC")
    elif conn is None:
        out.update(connected=False, connection=None, problem="", detail="")
    else:
        view = connection_view(conn, runtime)
        out.update(connected=True, connection=view, problem=view["problem"], detail=view["detail"])
    return out


def overview(config, runtime) -> dict:
    """Every provider the app can use, Local and the connected ones first, and what answers now."""
    rows = [provider_view(v, config, runtime) for v in catalog.VENDORS.values()]
    rows.sort(key=lambda r: (not r["built_in"], not r["connected"]))       # stable: the catalogue's order inside each group
    return {"active": active_view(config), "providers": rows}


def connections_summary(config, runtime) -> list[dict]:
    """The connected providers for the settings view MCP agents read: no key, token or environment value."""
    return [{"provider": c.vendor, "label": c.label, **{k: v for k, v in connection_view(c, runtime).items() if k in ("method", "method_label", "ready")}}
            for c in config.llm_connections]
