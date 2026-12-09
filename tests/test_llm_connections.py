"""Connections: validation, the [[llm.connections]] list in app.toml (written with comments intact, loaded without secrets), and the model in use."""
import pytest

from app import settings
from app.config import CONFIG_PATH, Config, load_config
from app.llm.connections import LOCAL, Connection, ConnectionInvalid, check_base_url, load_all, parse

EXAMPLE = CONFIG_PATH.with_name("app.example.toml")


def test_a_connection_and_what_it_uses():
    c = parse({"vendor": "openai", "method": "key"})
    assert c.provider == "openai" and c.label == "OpenAI" and c.secret_name == "key-openai" and c.sends_off_pc and c.allowed_hosts == frozenset({"api.openai.com"})
    s = parse({"vendor": "openai", "method": "login"})
    assert s.provider == "chatgpt" and s.spec.kind == "login"                                    # the sign-in is another provider of the same vendor
    assert parse({"vendor": "google", "method": "login"}).provider == "gemini-login" and parse({"vendor": "google"}).provider == "gemini"
    assert parse({"vendor": "deepseek", "method": "env", "env": "DEEPSEEK_API_KEY"}).env == "DEEPSEEK_API_KEY"


@pytest.mark.parametrize("change,field", [
    ({"vendor": "nope"}, "vendor"), ({"vendor": "local"}, "vendor"), ({"method": "oauth"}, "method"), ({"vendor": "deepseek", "method": "login"}, "method"),
    ({"base_url": "https://x.example"}, "base_url"), ({"method": "env", "env": "has space"}, "env"), ({"method": "env"}, "env"),
    ({"method": "key", "env": "OPENAI_API_KEY"}, "env"), ({"method": "env", "env": "CIVITAI_API_TOKEN"}, "env"), ({"surprise": 1}, "surprise"),
    ({"api_key": "not-a-connection-field"}, "api_key"), ({"temperature": 0.2}, "temperature")])
def test_invalid_connections_say_which_field(change, field):
    with pytest.raises(ConnectionInvalid) as e:
        parse({"vendor": "openai", "method": "key", **change})
    assert field in e.value.errors


def test_custom_servers_need_a_safe_address():
    assert parse({"vendor": "custom", "base_url": "https://models.example.com/v1/"}).base_url == "https://models.example.com/v1"
    local = parse({"vendor": "custom", "base_url": "http://localhost:1234/v1"})
    assert not local.sends_off_pc and local.allowed_hosts == frozenset({"localhost"})            # a server on this PC: nothing leaves it
    for bad in ("", "http://models.example.com/v1", "https://user:pw@models.example.com/v1", "https://models.example.com/v1?key=x", "models.example.com", "file:///x"):
        assert check_base_url(bad), bad
        with pytest.raises(ConnectionInvalid):
            parse({"vendor": "custom", "base_url": bad})


def test_toml_form_holds_no_secret_and_only_what_is_set():
    assert parse({"vendor": "openai", "method": "key"}).to_dict() == {"vendor": "openai", "method": "key"}
    assert parse({"vendor": "openai", "method": "env", "env": "OPENAI_API_KEY"}).to_dict() == {"vendor": "openai", "method": "env", "env": "OPENAI_API_KEY"}


def test_a_broken_or_repeated_entry_is_skipped_and_reported():
    found, problems = load_all([{"vendor": "openai", "method": "key"}, {"vendor": "nope"}, {"vendor": "openai", "method": "login"}, {"vendor": "deepseek"}])
    assert [(c.vendor, c.method) for c in found] == [("openai", "key"), ("deepseek", "key")] and len(problems) == 2


def test_local_is_built_in_and_the_default():
    c = Config(llm_model="gemma")
    assert c.llm_active == LOCAL and c.active.is_local and c.active.model == "gemma" and c.llm_label == "gemma" and not c.active.sends_off_pc      # what logs and cards named before
    c.llm_connections = [parse({"vendor": "deepseek"})]
    c.llm_active, c.llm_active_model, c.llm_active_thinking = "deepseek", "deepseek-chat", "high"
    a = c.active
    assert a.vendor == "deepseek" and a.model == "deepseek-chat" and a.thinking == "high" and c.llm_label == "DeepSeek · deepseek-chat" and a.sends_off_pc
    c.llm_active = "openai"                                   # chosen, but not connected (any more): Local answers
    assert c.active.is_local
    c.llm_active, c.llm_active_model = "deepseek", ""
    assert c.active.is_local                                  # no model chosen yet


# ---------- app.toml ----------

@pytest.fixture
def toml_path(tmp_path):
    path = tmp_path / "app.toml"
    path.write_bytes(EXAMPLE.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    return path


def comments(text: str):
    return [l for l in text.splitlines() if l.lstrip().startswith("#")]


def test_connections_round_trip_through_app_toml_without_touching_anything_else(toml_path):
    before = toml_path.read_text(encoding="utf-8")
    conns = [parse({"vendor": "openai", "method": "key"}), parse({"vendor": "deepseek", "method": "env", "env": "DEEPSEEK_API_KEY"})]
    settings.write(toml_path, {settings.CONNECTIONS: conns, "llm_active": "openai", "llm_active_model": "gpt-5.2", "llm_active_thinking": "high"})
    text = toml_path.read_text(encoding="utf-8")
    assert comments(before) == comments(text) and "[[llm.connections]]" in text and "[llm.models]" in text
    assert "api_key" not in text and "password" not in text.lower()
    c = load_config(toml_path)
    assert c.llm_connections == conns and c.llm_label == "OpenAI · gpt-5.2" and c.llm_active_thinking == "high"
    assert c.llm_models == load_config(EXAMPLE).llm_models and c.llm_model == load_config(EXAMPLE).llm_model         # Local is untouched
    settings.write(toml_path, {settings.CONNECTIONS: conns[1:], "llm_active": "local", "llm_active_model": "", "llm_active_thinking": ""})
    text = toml_path.read_text(encoding="utf-8")
    keys = [l.split("=")[0].strip() for l in text.splitlines() if "=" in l and not l.lstrip().startswith("#")]
    assert [c.vendor for c in load_config(toml_path).llm_connections] == ["deepseek"] and "active_model" not in keys and "active_thinking" not in keys
    settings.write(toml_path, {settings.CONNECTIONS: []})
    assert load_config(toml_path).llm_connections == [] and not any(l.startswith("[[llm.connections]]") for l in toml_path.read_text(encoding="utf-8").splitlines())


def test_the_example_file_documents_the_connections_and_loads_as_local_only():
    text = EXAMPLE.read_text(encoding="utf-8")
    assert 'active = "local"' in text and "# [[llm.connections]]" in text and "temperature" not in text and "max_tokens" not in text
    c = load_config(EXAMPLE)
    assert c.llm_active == "local" and c.llm_connections == [] and c.active.is_local


def test_a_broken_connection_or_an_old_profile_in_app_toml_does_not_stop_the_app(toml_path):
    text = toml_path.read_text(encoding="utf-8")
    text = text.replace("[llm]\r\n", '[llm]\r\ntemperature = 0.5\r\nmax_tokens = 100\r\n', 1) + '\r\n[[llm.connections]]\r\nvendor = "nope"\r\n\r\n[[llm.profiles]]\r\nid = "x"\r\nprovider = "deepseek"\r\n'
    toml_path.write_text(text, encoding="utf-8")
    c = load_config(toml_path)
    assert c.llm_connections == [] and c.active.is_local and not hasattr(c, "llm_temperature")


def test_validate_refuses_the_model_in_use_and_the_connections(toml_path):
    c = load_config(toml_path)
    for name in ("llm_active", "llm_active_model", "llm_active_thinking", "llm_connections", "llm_profiles", "llm_temperature", "llm_max_tokens"):
        with pytest.raises(settings.SettingsError) as e:
            settings.validate({name: "x"}, c)
        assert name in e.value.errors


def test_apply_copies_connections_into_the_live_config(toml_path):
    live = load_config(toml_path)
    settings.write(toml_path, {settings.CONNECTIONS: [parse({"vendor": "openai"})], "llm_active": "openai", "llm_active_model": "gpt-5.2"})
    changed = settings.apply(live, toml_path)
    assert {"llm_connections", "llm_active", "llm_active_model"} <= set(changed) and live.active.vendor == "openai"
