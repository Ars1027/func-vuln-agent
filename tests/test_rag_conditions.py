import json

import pytest
from app.rag.conditions import (
    ConfiguredConditionModel,
    condition_status,
    export_conditions,
    import_condition_responses,
    load_jobs,
    load_result,
    parse_response,
    prepare_conditions,
    run_conditions,
    validate_proposal,
)
from app.rag.prepare import prepare_history
from app.schemas.ports import IntegrationError


def raw(idx=0, project="example"):
    return {
        "idx": idx,
        "target": 1,
        "project": project,
        "cve": f"CVE-SYNTH-{idx}",
        "func": f"void f{idx}() {{ copy(dst, src, n); }}",
        "cve_desc": "Copying more bytes than the destination capacity overwrites memory.",
        "commit_message": "Check n against the destination capacity before copying.",
    }


def setup_batch(tmp_path, *, limit=20):
    source = tmp_path / "knowledge.jsonl"
    rows = [raw(), raw(1), raw(2, "second")]
    source.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    excluded = tmp_path / "excluded.jsonl"
    excluded.write_text(json.dumps(rows[1]), encoding="utf-8")
    prepared = tmp_path / "prepared"
    prepare_history(source, prepared, course_history=True, exclude=excluded)
    batch = tmp_path / "batch"
    prepare_conditions(source, prepared / "index.json", batch, limit=limit)
    return source, prepared, batch


def proposal(empty=False):
    return {
        "trigger_conditions": []
        if empty
        else [
            {
                "statement": "复制长度超过目标容量。",
                "field": "cve_desc",
                "excerpt": "Copying more bytes than the destination capacity",
            }
        ],
        "safety_conditions": [],
        "insufficiency_reason": "缺少依据" if empty else "",
    }


class FakeClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def generate(self, system, material):
        self.calls.append((system, material))
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return value


def test_preparation_only_uses_prepared_cases_and_keeps_source(tmp_path):
    _, _, batch = setup_batch(tmp_path)
    _, jobs = load_jobs(batch)
    assert len(jobs) == 2
    assert all("f1()" not in j["material"]["func"] for j in jobs)
    assert jobs[0]["source"].endswith(":L1") and jobs[1]["source"].endswith(":L3")
    assert condition_status(batch)["not_started"] == 2


def test_changed_source_and_batch_rejected(tmp_path):
    source, prepared, batch = setup_batch(tmp_path)
    source.write_text(json.dumps(raw(9)))
    with pytest.raises(IntegrationError):
        prepare_conditions(source, prepared / "index.json", tmp_path / "other")
    path = batch / "requests.json"
    jobs = json.loads(path.read_text("utf-8"))
    jobs[0]["material"]["func"] = "altered"
    path.write_text(json.dumps(jobs))
    with pytest.raises(IntegrationError):
        load_jobs(batch)


@pytest.mark.parametrize(
    "change", ["invented", "extra", "blank", "field", "duplicate", "empty_reason", "unsafe_fix"]
)
def test_invalid_proposals(tmp_path, change):
    _, _, batch = setup_batch(tmp_path)
    job = load_jobs(batch)[1][0]
    value = proposal()
    c = value["trigger_conditions"][0]
    if change == "invented":
        c["excerpt"] = "invented"
    elif change == "extra":
        value["prediction"] = 0
    elif change == "blank":
        c["statement"] = " "
    elif change == "field":
        c["field"] = "target"
    elif change == "duplicate":
        value["trigger_conditions"].append(dict(c))
    elif change == "empty_reason":
        value = {**proposal(True), "insufficiency_reason": ""}
    else:
        value["safety_conditions"] = [dict(c)]
    with pytest.raises(IntegrationError):
        validate_proposal(job, value)


def test_invalid_json_and_fenced_json():
    with pytest.raises(IntegrationError):
        parse_response("not JSON")
    assert parse_response("```json\n{}\n```") == {}


def test_resume_skips_completed_and_marks_empty_as_review_needed(tmp_path):
    _, _, batch = setup_batch(tmp_path)
    client = FakeClient([json.dumps(proposal()), json.dumps(proposal(True))])
    result = run_conditions(batch, client, {"model": "fake"})
    assert result["needs_review"] == 2 and result["insufficient_evidence_candidates"] == 1
    run_conditions(batch, client, {"model": "fake"})
    assert len(client.calls) == 2
    assert "不可信" in client.calls[0][0]
    assert "func" in json.loads(client.calls[0][1])
    with pytest.raises(IntegrationError):
        run_conditions(batch, client, {"model": "new"})
    assert len(client.calls) == 2


def test_failures_are_not_empty_success_and_retry_is_explicit(tmp_path):
    _, _, batch = setup_batch(tmp_path, limit=1)
    client = FakeClient([RuntimeError("secret-key-123"), "bad json", json.dumps(proposal())])
    result = run_conditions(batch, client, {"model": "fake"})
    assert result["failed"] == 1
    run_conditions(batch, client, {"model": "fake"})
    assert len(client.calls) == 2
    assert "secret-key-123" not in "".join(
        p.read_text("utf-8") for p in (batch / "results").glob("*")
    )
    result = run_conditions(batch, client, {"model": "fake"}, retry_failed=True)
    assert result["needs_review"] == 1


def test_oversize_input_not_silently_truncated_or_sent(tmp_path):
    _, _, batch = setup_batch(tmp_path, limit=1)
    client = FakeClient([])
    result = run_conditions(batch, client, {"model": "fake"}, max_chars=10)
    assert result["failed"] == 1 and not client.calls
    job = load_jobs(batch)[1][0]
    assert load_result(batch, job)["error"] == "input_too_large"


def test_model_config_missing_does_not_call_provider(monkeypatch):
    for key in ["OPENAI_API_KEY", "DEEPSEEK_API_KEY", "FVA_MODEL", "FVA_CONDITION_MODEL"]:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(IntegrationError) as error:
        ConfiguredConditionModel()
    assert error.value.code == "model_unconfigured"


def test_import_and_review_export_compatible_with_prepare(tmp_path):
    source, _, batch = setup_batch(tmp_path)
    jobs = load_jobs(batch)[1]
    imported = tmp_path / "drafts.jsonl"
    imported.write_text(
        "\n".join(
            json.dumps({"case_id": j["case_id"], "proposal": proposal(i == 1)})
            for i, j in enumerate(jobs)
        ),
        encoding="utf-8",
    )
    result = import_condition_responses(batch, imported, producer="test-draft")
    assert result["needs_review"] == 2
    reviews = [
        json.loads(line)
        for line in (batch / "review-template.jsonl").read_text("utf-8").splitlines()
        if line
    ]
    decisions = tmp_path / "reviews.jsonl"
    decisions.write_text("\n".join(json.dumps(r) for r in reviews))
    output = tmp_path / "annotations.jsonl"
    with pytest.raises(IntegrationError):
        export_conditions(batch, decisions, output)
    assert not output.exists()
    for i, r in enumerate(reviews):
        r.update(decision="accept_empty" if i == 1 else "accept", reviewer="test-reviewer")
    decisions.write_text("\n".join(json.dumps(r) for r in reviews))
    assert export_conditions(batch, decisions, output)["accepted"] == 2
    audit = prepare_history(
        source,
        tmp_path / "with-conditions",
        course_history=True,
        exclude=tmp_path / "excluded.jsonl",
        annotations=output,
    )
    assert audit["counts"]["annotated_records"] == 1
    with pytest.raises(IntegrationError):
        export_conditions(batch, decisions, output)


def test_stale_review_and_implicit_empty_approval_rejected(tmp_path):
    _, _, batch = setup_batch(tmp_path, limit=1)
    run_conditions(batch, FakeClient([json.dumps(proposal(True))]), {"model": "fake"})
    reviews = [
        json.loads(s)
        for s in (batch / "review-template.jsonl").read_text("utf-8").splitlines()
        if s
    ]
    reviews[0].update(decision="accept", reviewer="test")
    decisions = tmp_path / "review.jsonl"
    decisions.write_text(json.dumps(reviews[0]))
    with pytest.raises(IntegrationError):
        export_conditions(batch, decisions, tmp_path / "out.jsonl")
    reviews[0].update(decision="accept_empty", result_digest="stale")
    decisions.write_text(json.dumps(reviews[0]))
    with pytest.raises(IntegrationError):
        export_conditions(batch, decisions, tmp_path / "out.jsonl")


def test_invalid_import_does_not_publish_partial_drafts(tmp_path):
    _, _, batch = setup_batch(tmp_path)
    jobs = load_jobs(batch)[1]
    invalid = proposal()
    invalid["trigger_conditions"][0]["excerpt"] = "invented"
    p = tmp_path / "drafts.jsonl"
    p.write_text(
        "\n".join(
            json.dumps({"case_id": j["case_id"], "proposal": v})
            for j, v in zip(jobs, [proposal(), invalid], strict=True)
        )
    )
    with pytest.raises(IntegrationError):
        import_condition_responses(batch, p, producer="test")
    assert not (batch / "results").exists()


@pytest.mark.parametrize(
    "model,deepseek_key,openai_key,base_url,expected_endpoint,thinking",
    [
        ("deepseek-test", "fake-deepseek-key", None, None, "https://api.deepseek.com", False),
        (
            "deepseek-test",
            None,
            "fake-openai-key",
            "https://example.invalid/v1",
            "https://example.invalid/v1",
            False,
        ),
        ("compatible-test", None, "fake-openai-key", None, "https://api.openai.com/v1", False),
        (
            "mimo-test",
            None,
            "fake-openai-key",
            "https://example.invalid/v1",
            "https://example.invalid/v1",
            True,
        ),
    ],
)
def test_condition_model_provider_routing(
    monkeypatch, model, deepseek_key, openai_key, base_url, expected_endpoint, thinking
):
    from types import SimpleNamespace

    from app.rag.conditions import PROMPT, fingerprint

    for key in (
        "OPENAI_API_KEY",
        "DEEPSEEK_API_KEY",
        "OPENAI_BASE_URL",
        "FVA_MODEL",
        "FVA_CONDITION_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in (
        ("DEEPSEEK_API_KEY", deepseek_key),
        ("OPENAI_API_KEY", openai_key),
        ("OPENAI_BASE_URL", base_url),
    ):
        if value:
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("FVA_MODEL", "fallback-model")
    monkeypatch.setenv("FVA_CONDITION_MODEL", model)
    calls, messages = [], []

    class Model:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def invoke(self, value):
            messages.append(value)
            return SimpleNamespace(content=[{"type": "text", "text": "{}"}])

    monkeypatch.setattr("langchain_openai.ChatOpenAI", Model)
    client = ConfiguredConditionModel()
    assert calls[0]["model"] == model
    assert calls[0]["max_retries"] == 0
    assert client.config["endpoint_digest"] == fingerprint(expected_endpoint)
    assert ("extra_body" in calls[0]) == thinking
    if thinking:
        assert calls[0]["extra_body"] == {"thinking": {"type": "disabled"}}
        assert client.config["extra_body"] == calls[0]["extra_body"]
    if deepseek_key:
        assert calls[0]["api_key"] == deepseek_key
        assert calls[0]["base_url"] == expected_endpoint
    else:
        assert "api_key" not in calls[0] and "base_url" not in calls[0]
    assert "fake-deepseek-key" not in json.dumps(client.config)
    assert "fake-openai-key" not in json.dumps(client.config)
    assert client.generate(PROMPT, "{}") == "{}"
    assert messages == [[("system", PROMPT), ("human", "{}")]]


def test_condition_model_falls_back_to_group_model(monkeypatch):
    monkeypatch.delenv("FVA_CONDITION_MODEL", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("FVA_MODEL", "group-model")
    monkeypatch.setenv("OPENAI_API_KEY", "fake-key")
    calls = []
    monkeypatch.setattr("langchain_openai.ChatOpenAI", lambda **kwargs: calls.append(kwargs))
    client = ConfiguredConditionModel()
    assert client.config["model"] == calls[0]["model"] == "group-model"


def test_condition_preparation_reads_source_once(tmp_path, monkeypatch):
    from pathlib import Path

    source, prepared, _ = setup_batch(tmp_path)
    read, calls = Path.read_bytes, []

    def changing_read(path):
        content = read(path)
        if path == source:
            calls.append(path)
            path.write_text(json.dumps(raw(99)), encoding="utf-8")
        return content

    monkeypatch.setattr(Path, "read_bytes", changing_read)
    batch = tmp_path / "another-batch"
    prepare_conditions(source, prepared / "index.json", batch)
    assert calls == [source]
    assert len(load_jobs(batch)[1]) == 2


def test_partial_import_resumes_without_overwriting_completed_rows(tmp_path, monkeypatch):
    from app.rag import conditions

    _, _, batch = setup_batch(tmp_path)
    jobs = load_jobs(batch)[1]
    source = tmp_path / "drafts.jsonl"
    rows = [{"case_id": job["case_id"], "proposal": proposal()} for job in jobs]
    source.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    real_save = conditions.save_result
    calls = []

    def fail_second(*args, **kwargs):
        calls.append(args[1]["case_id"])
        if len(calls) == 2:
            raise OSError("disk unavailable")
        return real_save(*args, **kwargs)

    monkeypatch.setattr(conditions, "save_result", fail_second)
    with pytest.raises(OSError):
        import_condition_responses(batch, source, producer="test")
    saved = conditions.checkpoint_path(batch, jobs[0]).read_bytes()
    monkeypatch.setattr(conditions, "save_result", real_save)
    assert import_condition_responses(batch, source, producer="test")["needs_review"] == 2
    assert conditions.checkpoint_path(batch, jobs[0]).read_bytes() == saved
    assert import_condition_responses(batch, source, producer="test")["needs_review"] == 2
    with pytest.raises(IntegrationError):
        import_condition_responses(batch, source, producer="other-producer")
    rows[0]["proposal"]["trigger_conditions"][0]["statement"] = "Different statement"
    source.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    with pytest.raises(IntegrationError):
        import_condition_responses(batch, source, producer="test")
    assert conditions.checkpoint_path(batch, jobs[0]).read_bytes() == saved


@pytest.mark.parametrize("phase", ["staging", "publishing"])
def test_export_io_failure_can_be_retried(tmp_path, monkeypatch, phase):
    import hashlib
    from pathlib import Path

    from app.rag import conditions

    _, _, batch = setup_batch(tmp_path, limit=1)
    run_conditions(batch, FakeClient([json.dumps(proposal())]), {"model": "fake"})
    review = json.loads((batch / "review-template.jsonl").read_text("utf-8"))
    review.update(decision="accept", reviewer="test")
    reviews = tmp_path / "reviews.jsonl"
    reviews.write_text(json.dumps(review), encoding="utf-8")
    output = tmp_path / "annotations.jsonl"
    real_write, real_link = Path.write_bytes, conditions.os.link

    def fail_stage(path, data):
        if path.name == "audit":
            raise OSError("disk full")
        return real_write(path, data)

    def fail_publish(source, target):
        if target == output:
            raise OSError("publication interrupted")
        return real_link(source, target)

    with monkeypatch.context() as patch:
        if phase == "staging":
            patch.setattr(Path, "write_bytes", fail_stage)
        else:
            patch.setattr(conditions.os, "link", fail_publish)
        with pytest.raises(OSError):
            export_conditions(batch, reviews, output)
    assert not output.exists()
    assert export_conditions(batch, reviews, output)["accepted"] == 1
    assert json.loads(output.read_text("utf-8"))["case_id"] == review["case_id"]
    sidecar = json.loads(output.with_name(output.name + ".review.json").read_text("utf-8"))
    assert sidecar["annotations_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()


def test_export_preserves_unrelated_existing_file(tmp_path):
    from app.rag.conditions import publish_export

    output = tmp_path / "existing.jsonl"
    output.write_bytes(b"keep me")
    with pytest.raises(IntegrationError):
        publish_export(output, b"different", {})
    assert output.read_bytes() == b"keep me"
    assert not output.with_name(output.name + ".review.json").exists()


@pytest.mark.parametrize("operation", ["run", "import", "export", "status"])
def test_busy_batch_rejects_all_processing_commands(tmp_path, operation):
    from app.rag.locking import exclusive_lock

    _, _, batch = setup_batch(tmp_path)
    client = FakeClient([])
    operations = {
        "run": lambda: run_conditions(batch, client, {"model": "fake"}),
        "import": lambda: import_condition_responses(batch, "missing", producer="test"),
        "export": lambda: export_conditions(batch, "missing", "missing"),
        "status": lambda: condition_status(batch),
    }
    with exclusive_lock(batch / ".conditions.lock"):
        with pytest.raises(IntegrationError) as error:
            operations[operation]()
    assert error.value.code == "rag_condition_busy"
    assert not client.calls
    assert condition_status(batch)["not_started"] == 2


def test_process_lock_exclusion_and_release_on_exit(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    from app.rag.locking import exclusive_lock

    path = tmp_path / "process.lock"
    script = (
        "import os, sys; from app.rag.locking import exclusive_lock; "
        "lock = exclusive_lock(sys.argv[1]); lock.__enter__(); os._exit(0)"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "backend")}
    subprocess.run([sys.executable, "-c", script, str(path)], env=env, check=True, timeout=20)
    with exclusive_lock(path):
        child = subprocess.run(
            [sys.executable, "-c", script, str(path)],
            env=env,
            capture_output=True,
            timeout=20,
        )
        assert child.returncode != 0 and b"IntegrationError" in child.stderr
    subprocess.run([sys.executable, "-c", script, str(path)], env=env, check=True, timeout=20)


@pytest.mark.parametrize("interruption", ["during_call", "after_response"])
def test_interrupted_request_requires_explicit_retry(tmp_path, monkeypatch, interruption):
    from app.rag import conditions

    _, _, batch = setup_batch(tmp_path, limit=1)
    client = FakeClient([json.dumps(proposal())])
    real_save = conditions.save_result

    def fail_save(*args, **kwargs):
        if kwargs.get("proposal") is not None:
            raise OSError("checkpoint write failed")
        return real_save(*args, **kwargs)

    def interrupted_call(*args):
        raise KeyboardInterrupt()

    with monkeypatch.context() as patch:
        if interruption == "during_call":
            patch.setattr(client, "generate", interrupted_call)
            expected = KeyboardInterrupt
        else:
            patch.setattr(conditions, "save_result", fail_save)
            expected = OSError
        with pytest.raises(expected):
            run_conditions(batch, client, {"model": "fake"})
    assert condition_status(batch)["in_progress"] == 1
    resumed = FakeClient([json.dumps(proposal())])
    assert run_conditions(batch, resumed, {"model": "fake"})["in_progress"] == 1
    assert run_conditions(batch, resumed, {"model": "fake"}, retry_failed=True)["in_progress"] == 1
    assert not resumed.calls
    assert (
        run_conditions(batch, resumed, {"model": "fake"}, retry_interrupted=True)["needs_review"]
        == 1
    )
    assert len(resumed.calls) == 1
    assert load_result(batch, load_jobs(batch)[1][0])["attempts"] == 2


def test_cli_reports_interrupted_requests_as_incomplete(monkeypatch, capsys):
    import sys

    from app.rag import __main__ as cli

    monkeypatch.setattr(sys, "argv", ["rag", "extract-conditions", "unused"])
    monkeypatch.setattr(cli, "run_condition_command", lambda args: {"in_progress": 1})
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 1
    assert "rag_condition_interrupted" in capsys.readouterr().err


def test_cli_passes_explicit_interrupted_retry(monkeypatch):
    import argparse
    from types import SimpleNamespace

    from app.rag import conditions_cli as cli

    parser = argparse.ArgumentParser()
    cli.add_condition_commands(parser.add_subparsers(dest="command"))
    args = parser.parse_args(["extract-conditions", "batch", "--retry-interrupted"])
    monkeypatch.setattr(cli, "ConfiguredConditionModel", lambda: SimpleNamespace(config={}))
    observed = []
    monkeypatch.setattr(cli, "run_conditions", lambda *a, **kw: observed.append(kw))
    cli.run_condition_command(args)
    assert observed[0]["retry_interrupted"] is True
    assert observed[0]["retry_failed"] is False
