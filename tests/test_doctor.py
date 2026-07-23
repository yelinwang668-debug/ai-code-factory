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


def test_doctor_maps_claude_code_runtime_to_claude_executable(tmp_path, monkeypatch):
    config = tmp_path / "factory.yaml"
    config.write_text(
        f"project:\n  repo: {tmp_path}\nworkers:\n"
        "  - name: claude-worker\n"
        "    runtime: claude-code\n"
    )
    looked_up = []

    def fake_which(name):
        looked_up.append(name)
        return f"/usr/bin/{name}"

    monkeypatch.setattr("ai_code_factory.doctor.shutil.which", fake_which)
    checks, loaded = run_doctor(config)

    assert loaded is not None
    assert "claude" in looked_up
    assert "claude-code" not in looked_up
