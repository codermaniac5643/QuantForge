"""Commands run in a person's private workspace folder must still find the project's .env."""

from pathlib import Path

from quantforge.config.settings import PROJECT_ENV, Settings

ROOT = Path(__file__).resolve().parents[2]


def test_the_project_env_is_looked_up_by_absolute_path_not_only_from_the_current_folder():
    files = Settings.model_config["env_file"]
    assert str(PROJECT_ENV) in files and PROJECT_ENV == ROOT / ".env"
    assert files[-1] == ".env"                       # a .env in the working folder still wins
