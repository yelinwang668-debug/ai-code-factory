from ai_code_factory.doctor import run_doctor


def test_doctor_reports_config_and_git_repo(tmp_path):
    config = tmp_path / "factory.yaml"
    config.write_text(f"project:\n  repo: {tmp_path}\nworkers: []\n")
    checks, loaded = run_doctor(config)
    assert loaded is not None
    assert next(item for item in checks if item.name == "configuration").ok
    assert not next(item for item in checks if item.name == "git_repository").ok


def test_doctor_handles_bad_config(tmp_path):
    checks, loaded = run_doctor(tmp_path / "missing.yaml")
    assert loaded is None
    assert checks[-1].name == "configuration"
    assert not checks[-1].ok
