import json

from scripts.log_antigravity import _conv_cwds, _conv_matches_repo, _normalize


def test_matches_repo_from_absolute_tool_path(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"tool_calls": [{"args": {"Path": json.dumps(r"C:\Code\P-135\docs\Brief.md")}}]}),
        encoding="utf-8",
    )

    assert _conv_matches_repo(_conv_cwds(transcript), _normalize(r"C:\Code\P-135"))


def test_ignores_parent_workspace_and_prompt_text(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({
            "content": r"Command Working Directory: C:\Code\P-135",
            "tool_calls": [
                {"args": {"Cwd": r"C:\Code", "Path": r"C:\Code\other\notes.md"}},
                {"args": {"Path": "P-135/docs/Brief.md"}},
            ],
        }),
        encoding="utf-8",
    )

    assert not _conv_matches_repo(_conv_cwds(transcript), _normalize(r"C:\Code\P-135"))
