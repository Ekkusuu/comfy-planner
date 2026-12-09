"""LLM profiles: validation, the [[llm.profiles]] list in app.toml (written with comments intact, loaded without secrets), and the active one."""
import pytest

from app import settings
from app.config import CONFIG_PATH, Config, load_config
from app.llm.profiles import LOCAL_ID, ProfileError, check_base_url, load_all, parse

EXAMPLE = CONFIG_PATH.with_name("app.example.toml")


def good(**over):
    return {"id": "go", "name": "OpenCode Go", "provider": "opencode-go", "model": "kimi-k2", "thinking": "low", "temperature": 0.2, "max_tokens": 2000, **over}


def test_a_valid_profile_and_its_label():
    p = parse(good())
    assert (p.id, p.provider, p.model, p.thinking, p.temperature, p.max_tokens) == ("go", "opencode-go", "kimi-k2", "low", 0.2, 2000)
    assert p.label == "OpenCode Go · kimi-k2" and p.sends_off_pc and p.allowed_hosts == frozenset({"opencode.ai"})
    assert parse(good(model="")).label == "OpenCode Go"


@pytest.mark.parametrize("change,field", [
    ({"id": "Bad Id"}, "id"), ({"id": "local"}, "id"), ({"name": ""}, "name"), ({"provider": "nope"}, "provider"), ({"provider": "local"}, "provider"),
    ({"thinking": "max"}, "thinking"), ({"temperature": 5}, "temperature"), ({"temperature": "hot"}, "temperature"), ({"max_tokens": 3}, "max_tokens"),
    ({"max_tokens": 10.5}, "max_tokens"), ({"base_url": "https://x.example"}, "base_url"), ({"api_key_env": "has space"}, "api_key_env"),
    ({"surprise": 1}, "surprise"), ({"provider": "chatgpt", "api_key_env": "X_KEY"}, "api_key_env"), ({"api_key_env": "CIVITAI_API_TOKEN"}, "api_key_env")])
def test_invalid_profiles_say_which_field(change, field):
    with pytest.raises(ProfileError) as e:
        parse(good(**change))
    assert field in e.value.errors


def test_duplicate_ids_are_refused():
    with pytest.raises(ProfileError) as e:
        parse(good(), {"go"})
    assert "id" in e.value.errors


def test_custom_profiles_need_a_safe_address():
    assert parse({"id": "c", "name": "C", "provider": "custom", "base_url": "https://models.example.com/v1/"}).base_url == "https://models.example.com/v1"
    local = parse({"id": "c", "name": "C", "provider": "custom", "base_url": "http://localhost:1234/v1"})
    assert not local.sends_off_pc                                       # a server on this PC: nothing leaves it
    for bad in ("", "http://models.example.com/v1", "https://user:pw@models.example.com/v1", "https://models.example.com/v1?key=x", "models.example.com", "file:///x"):
        assert check_base_url(bad), bad
        with pytest.raises(ProfileError):
            parse({"id": "c", "name": "C", "provider": "custom", "base_url": bad})


def test_toml_form_holds_no_secret_and_only_what_is_set():
    p = parse(good(api_key_env="OPENCODE_API_KEY", temperature=None, max_tokens=None))
    assert p.to_dict() == {"id": "go", "name": "OpenCode Go", "provider": "opencode-go", "model": "kimi-k2", "thinking": "low", "api_key_env": "OPENCODE_API_KEY"}


def test_a_broken_entry_is_skipped_and_reported():
    profiles, problems = load_all([good(), good(id="x", provider="nope"), good(id="go")])
    assert [p.id for p in profiles] == ["go"] and len(problems) == 2


def test_the_local_profile_is_built_in_and_default():
    c = Config(llm_model="gemma")
    assert c.llm_active == LOCAL_ID and c.active_profile.is_local and c.profiles[0].id == LOCAL_ID
    assert c.llm_label == "gemma" and not c.active_profile.sends_off_pc          # exactly what logs and cards named before
    c.llm_profiles = [parse(good())]
    c.llm_active = "go"
    assert c.active_profile.id == "go" and c.llm_label == "OpenCode Go · kimi-k2" and c.active_profile.sends_off_pc
    c.llm_active = "deleted-long-ago"
    assert c.active_profile.is_local                                              # an unknown id falls back to Local


# ---------- app.toml ----------

@pytest.fixture
def toml_path(tmp_path):
    path = tmp_path / "app.toml"
    path.write_bytes(EXAMPLE.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    return path


def comments(text: str):
    return [l for l in text.splitlines() if l.lstrip().startswith("#")]


def test_profiles_round_trip_through_app_toml_without_touching_anything_else(toml_path):
    before = toml_path.read_text(encoding="utf-8")
    profiles = [parse(good()), parse({"id": "ds", "name": "DeepSeek", "provider": "deepseek", "model": "deepseek-chat", "api_key_env": "DEEPSEEK_API_KEY"})]
    settings.write(toml_path, {settings.PROFILES: profiles, "llm_active": "go"})
    text = toml_path.read_text(encoding="utf-8")
    assert comments(before) == comments(text) and "[[llm.profiles]]" in text and "[llm.models]" in text
    c = load_config(toml_path)
    assert c.llm_active == "go" and c.llm_profiles == profiles and c.llm_label == "OpenCode Go · kimi-k2"
    assert c.llm_models == load_config(EXAMPLE).llm_models and c.llm_model == load_config(EXAMPLE).llm_model         # Local is untouched
    settings.write(toml_path, {settings.PROFILES: profiles[1:]})
    assert [p.id for p in load_config(toml_path).llm_profiles] == ["ds"]
    settings.write(toml_path, {settings.PROFILES: []})
    assert load_config(toml_path).llm_profiles == [] and not any(l.startswith("[[llm.profiles]]") for l in toml_path.read_text(encoding="utf-8").splitlines())


def test_the_example_file_documents_the_profiles_and_loads_as_local_only():
    text = EXAMPLE.read_text(encoding="utf-8")
    assert 'active = "local"' in text and "# [[llm.profiles]]" in text
    c = load_config(EXAMPLE)
    assert c.llm_active == "local" and c.llm_profiles == [] and c.active_profile.is_local


def test_a_broken_profile_in_app_toml_does_not_stop_the_app(toml_path):
    toml_path.write_text(toml_path.read_text(encoding="utf-8") + '\n[[llm.profiles]]\nid = "x"\nname = "X"\nprovider = "nope"\n', encoding="utf-8")
    assert load_config(toml_path).llm_profiles == []


def test_validate_checks_the_active_profile_and_refuses_profile_edits_through_it(toml_path):
    c = load_config(toml_path)
    c.llm_profiles = [parse(good())]
    assert settings.validate({"llm_active": "go"}, c) == {"llm_active": "go"}
    assert settings.validate({"llm_active": "local"}, c) == {"llm_active": "local"}
    with pytest.raises(settings.SettingsError) as e:
        settings.validate({"llm_active": "nope"}, c)
    assert "no LLM profile" in e.value.errors["llm_active"]
    with pytest.raises(settings.SettingsError) as e:
        settings.validate({"llm_profiles": [{"id": "x"}]}, c)
    assert "/api/llm/profiles" in e.value.errors["llm_profiles"]


def test_apply_copies_profiles_into_the_live_config(toml_path):
    live = load_config(toml_path)
    settings.write(toml_path, {settings.PROFILES: [parse(good())], "llm_active": "go"})
    changed = settings.apply(live, toml_path)
    assert {"llm_profiles", "llm_active"} <= set(changed) and live.active_profile.id == "go"
