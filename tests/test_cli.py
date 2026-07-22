from __future__ import annotations

import json
from pathlib import Path

from content_factory.cli import main


def invoke(capsys, monkeypatch, settings, *args: str):
    monkeypatch.setenv("CONTENT_FACTORY_ROOT", str(settings.project_root))
    monkeypatch.setenv("CONTENT_FACTORY_CORPUS", str(settings.corpus_root))
    monkeypatch.setenv("CONTENT_FACTORY_RUNTIME", str(settings.runtime_root))
    monkeypatch.setenv("CONTENT_FACTORY_FONT", str(settings.font_path))
    code = main(["--provider", "mock", *args])
    captured = capsys.readouterr()
    payload = json.loads(captured.out if code == 0 else captured.err)
    return code, payload


def test_cli_full_generation_review_and_export(settings, capsys, monkeypatch, tmp_path: Path):
    code, generated = invoke(
        capsys,
        monkeypatch,
        settings,
        "generate",
        "--profile",
        "dapital-flex",
        "--brief",
        "An understated first-person weekend on the Amalfi coast.",
        "--seed",
        "cli-test",
    )
    assert code == 0
    assert generated["job"]["status"] == "review"
    job_id = generated["job"]["id"]

    code, approved = invoke(capsys, monkeypatch, settings, "review", "approve-all", job_id)
    assert code == 0
    assert approved["job"]["status"] == "approved"

    destination = tmp_path / "delivery"
    code, exported = invoke(
        capsys, monkeypatch, settings, "export", job_id, "--output", str(destination)
    )
    assert code == 0
    assert Path(exported["archive"]).is_file()


def test_cli_error_is_structured_json(settings, capsys, monkeypatch):
    code, payload = invoke(capsys, monkeypatch, settings, "jobs", "show", "missing")
    assert code == 1
    assert payload["ok"] is False
    assert payload["command"] == "jobs"


def test_cli_pack_creation(settings, capsys, monkeypatch, tmp_path: Path):
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Use candid handheld travel photography.\n", encoding="utf-8")
    code, pack = invoke(
        capsys,
        monkeypatch,
        settings,
        "packs",
        "create",
        "--kind",
        "style",
        "--id",
        "cli-created-style",
        "--name",
        "CLI Created Style",
        "--prompt-file",
        str(prompt),
    )
    assert code == 0
    assert pack["id"] == "cli-created-style"
    assert pack["status"] == "draft"
