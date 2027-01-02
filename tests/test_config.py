import pytest

from agent_dev import config


@pytest.fixture
def env(tmp_path):
    file = tmp_path / ".env"
    file.write_text("# my comment\nANALYST_MODEL=claude-opus-5-6\nOTHER=1\n", encoding="utf-8")
    return file


def test_the_strongest_model_never_checks_its_own_work(env):
    settings = config.load_settings(env)
    assert settings.model("ANALYST") == "claude-opus-5-6"
    assert settings.model("ANALYST") not in settings.check_models
    assert len(settings.check_models) == 3  # enough for five passes
    assert len(set(settings.check_models)) == 3


def test_another_strongest_model_makes_room_for_opus(env):
    assert config.save_settings({"ANALYST_MODEL": "claude-fable-5-2"}, env) == []
    assert config.load_settings(env).check_models[0] == "claude-opus-5-6"
    assert "# my comment" in env.read_text("utf-8") and "OTHER=1" in env.read_text("utf-8")


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"ANALYST_MIN_PASSES": "5", "ANALYST_MAX_PASSES": "4"}, "cannot be more than"),
        ({"ANALYST_MIN_PASSES": "2"}, "from 3 to 5"),
        ({"ANALYST_MAX_PASSES": "6"}, "from 3 to 5"),
        ({"ANALYST_CHECK_MODELS": "claude-opus-5-6"}, "need 1 different model"),
        ({"ANALYST_CHECK_MODELS": "claude-sonnet-5-6, $(x)"}, "not a model ID"),
        ({"ANALYST_CHECK_MODELS": " , "}, "not a model ID"),
        ({"ANALYST_CHALLENGE_MODE": "blocking"}, "use one of on, off"),
    ],
)
def test_settings_that_do_not_fit_together_are_refused(env, updates, message):
    before = env.read_text("utf-8")
    errors = config.save_settings(updates, env)
    assert errors and message in errors[0]
    assert env.read_text("utf-8") == before


@pytest.mark.parametrize(
    ("key", "refused"),
    [
        ("DESIGN_ATTACKER_MODEL", False),
        ("DESIGN_REVIEWER_MODEL", False),
        ("ARCHITECT_MODEL", True),  # it uses the web
        ("DEVELOPER_MODEL", True),  # it writes
    ],
)
def test_a_gpt_model_takes_only_a_job_that_just_reads(env, key, refused):
    errors = config.save_settings({key: "gpt-6.2-sol"}, env)
    assert bool(errors) == refused
    assert not errors or "just reads" in errors[0]


def test_the_example_file_holds_every_setting_with_its_default():
    values = config.dotenv_values(config.PROJECT_ROOT / ".env.example")
    assert {field.key: field.default for field in config.FIELDS} == dict(values)
