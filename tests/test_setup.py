"""``stata-apps setup``: preview, apply, idempotence, other entries untouched, auto-rollback, --rollback.

Only fake config files in pytest's tmp_path are used. Every subprocess also gets APPDATA / CODEX_HOME /
CLAUDE_CONFIG_DIR / HOME pointed at tmp_path, so even a bug in the path logic cannot reach the real configs.
No Stata needed (a fake Stata folder is used), so this runs in CI.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from stata_apps import setup_clients as sc
from stata_apps.config import StataLocation

DESKTOP = """{
  "mcpServers": {
    "mcp-stata": {
      "command": "uvx",
      "args": ["--from", "mcp-stata@latest", "mcp-stata"]
    },
    "other": {"command": "x.exe"}
  },
  "preferences": {"a": 1, "b": [1, 2, {"c": "\\u00e9 ok \\" quote"}]}
}
"""

CODEX = """# my codex config
model = "gpt-5"

[mcp_servers.stata]
command = 'E:\\tools\\mcp-stata\\python.exe'
args = ['launcher.py']

[mcp_servers.stata.env]
STATA_PATH = 'C:\\Program Files\\Stata18\\StataMP-64.exe'

# comment that belongs to projects
[projects.'M:\\work']
trust_level = "trusted"
"""

CMD = ("C:\\venv\\Scripts\\stata-apps.exe", ["serve"])
LOC = StataLocation(Path("C:/Program Files/Stata18"), "mp", "test", [])


def _target(client: str, path: Path) -> sc.Target:
    t = sc.resolve_targets([client], {client: str(path)}, use_cli=False)[0]
    assert t.cli is None and t.overridden
    return t


def _apply(client: str, path: Path, loc=LOC, cmd=CMD, **kw) -> tuple[sc.Plan, sc.Result]:
    t = _target(client, path)
    pl = sc.make_plan(t, sc.desired_entry(client, loc, cmd))
    return pl, sc.apply_plan(pl, **kw)


# ------------------------------------------------------------------------------ text splicing ----
@pytest.mark.parametrize("text", [
    DESKTOP,
    DESKTOP.replace("\n", "\r\n"),
    "\ufeff" + DESKTOP,
    DESKTOP.replace("  ", "\t"),
    json.dumps({"mcpServers": {"a": {"command": "a"}}, "x": 1}),  # one line
    '{\n  "x": 1\n}\n',  # no mcpServers yet
    '{\n  "mcpServers": {}\n}\n',
    "{}",
])
def test_json_add_then_remove_is_byte_identical(text):
    entry = sc.desired_entry("claude-desktop", LOC, CMD)
    new = sc.json_set_entry(text, "mcpServers", sc.NAME, entry)
    data = json.loads(new.lstrip("\ufeff"))
    assert data["mcpServers"][sc.NAME] == entry
    before = json.loads(text.lstrip("\ufeff"))
    for k, v in before.items():
        if k != "mcpServers":
            assert data[k] == v
    for k, v in before.get("mcpServers", {}).items():
        assert data["mcpServers"][k] == v
    if "\r\n" in text:
        assert "\n" not in new.replace("\r\n", "")
    back = sc.json_set_entry(new, "mcpServers", sc.NAME, sc._MISSING)
    if "mcpServers" in before and before["mcpServers"]:
        assert back == text  # nothing else moved, not even whitespace


def test_json_update_in_place_keeps_order():
    stale = sc.json_set_entry(DESKTOP, "mcpServers", sc.NAME, {"command": "old.exe", "args": []})
    new = sc.json_set_entry(stale, "mcpServers", sc.NAME, sc.desired_entry("claude-desktop", LOC, CMD))
    assert list(json.loads(new)["mcpServers"]) == ["mcp-stata", "other", sc.NAME]
    assert new.replace(new[new.index('"stata-apps"'):], "") == stale.replace(stale[stale.index('"stata-apps"'):], "")


@pytest.mark.parametrize("text", [CODEX, CODEX.replace("\n", "\r\n"), "", 'model = "x"\n'])
def test_toml_add_then_remove(text):
    entry = sc.desired_entry("codex", LOC, CMD)
    new = sc.toml_set_entry(text, "mcp_servers", sc.NAME, entry)
    data = tomllib.loads(new)
    assert data["mcp_servers"][sc.NAME] == entry
    before = tomllib.loads(text)
    assert {k: v for k, v in data["mcp_servers"].items() if k != sc.NAME} == before.get("mcp_servers", {})
    assert {k: v for k, v in data.items() if k != "mcp_servers"} == {k: v for k, v in before.items() if k != "mcp_servers"}
    back = sc.toml_set_entry(new, "mcp_servers", sc.NAME, sc._MISSING)
    assert tomllib.loads(back) == before
    if text == CODEX:
        # new table goes right after the last [mcp_servers.*] table, before the projects comment
        assert new.index("[mcp_servers.stata-apps]") < new.index("# comment that belongs to projects")
        assert back == text


def test_toml_replaces_existing_entry_in_place():
    old = CODEX.replace("# comment", '[mcp_servers."stata-apps"]\ncommand = "old"\n\n'
                        '[mcp_servers."stata-apps".env]\nA = "1"\n\n# comment')
    new = sc.toml_set_entry(old, "mcp_servers", sc.NAME, sc.desired_entry("codex", LOC, CMD))
    data = tomllib.loads(new)
    assert data["mcp_servers"][sc.NAME]["command"] == CMD[0] and "A" not in data["mcp_servers"][sc.NAME]["env"]
    assert new.count("[mcp_servers.stata-apps") == 2 and '"stata-apps"' not in new and "# comment that belongs to projects" in new


def test_toml_inline_entry_is_refused():
    text = CODEX + '\n[mcp_servers]\n"stata-apps" = { command = "x" }\n'
    text = CODEX.replace("[mcp_servers.stata]", 'mcp_servers.stata-apps.command = "x"\n\n[mcp_servers.stata]')
    with pytest.raises(sc.SetupError):
        sc.toml_set_entry(text, "mcp_servers", sc.NAME, {"command": "y"})


# ----------------------------------------------------------------------------- apply / verify ----
@pytest.mark.parametrize("client,name,text", [("claude-desktop", "desk.json", DESKTOP),
                                              ("claude-code", "cc.json", DESKTOP),
                                              ("antigravity", "anti.json", DESKTOP),
                                              ("opencode", "open.json", DESKTOP.replace("mcpServers", "mcp")),
                                              ("codex", "config.toml", CODEX)])
def test_apply_repeat_rollback(tmp_path, client, name, text):
    p = tmp_path / name
    p.write_bytes(text.encode())
    pl, r = _apply(client, p)
    assert r.ok and pl.action == "add" and r.backup and r.backup.read_bytes() == text.encode()
    after = p.read_bytes()
    parsed = json.loads(after) if p.suffix == ".json" else tomllib.loads(after.decode())
    table = "mcpServers" if p.suffix == ".json" else "mcp_servers"
    if client == "opencode":
        table = "mcp"
        assert parsed[table][sc.NAME]["type"] == "local"
        assert parsed[table][sc.NAME]["command"] == [CMD[0], *CMD[1]]
    original = json.loads(text) if p.suffix == ".json" else tomllib.loads(text)
    for k, v in original[table].items():  # the other servers (incl. tmonk's mcp-stata) are untouched
        assert parsed[table][k] == v
    # repeat: nothing to do, no new backup
    pl2, r2 = _apply(client, p)
    assert pl2.action == "unchanged" and r2.ok and p.read_bytes() == after
    assert len(sc.backups(p)) == 1
    # --rollback restores the original bytes; a second rollback is a no-op
    t = _target(client, p)
    rr = sc.rollback(t)
    assert rr.ok and p.read_bytes() == text.encode()
    assert "无需回滚" in sc.rollback(t).message


def test_apply_creates_missing_file_and_rollback_deletes_it(tmp_path):
    p = tmp_path / "sub" / "claude_desktop_config.json"
    pl, r = _apply("claude-desktop", p)
    assert pl.action == "create-file" and r.ok and p.exists()
    assert r.backup.name.endswith(sc.ABSENT_SUFFIX)
    assert sc.rollback(_target("claude-desktop", p)).ok and not p.exists()


@pytest.mark.parametrize("client,name,text", [("claude-desktop", "desk.json", DESKTOP), ("codex", "c.toml", CODEX)])
def test_broken_write_is_rolled_back(tmp_path, client, name, text):
    p = tmp_path / name
    p.write_bytes(text.encode())
    _, r = _apply(client, p, _corrupt_for_test=True)
    assert not r.ok and "回滚" in r.message
    assert p.read_bytes() == text.encode()


def test_update_stale_entry(tmp_path):
    p = tmp_path / "desk.json"
    p.write_text(sc.json_set_entry(DESKTOP, "mcpServers", sc.NAME, {"command": "old.exe", "args": ["serve"]}),
                 encoding="utf-8")
    pl, r = _apply("claude-desktop", p)
    assert pl.action == "update" and r.ok
    assert json.loads(p.read_text("utf-8"))["mcpServers"][sc.NAME]["command"] == CMD[0]


def test_rollback_keeps_later_edits_of_other_entries(tmp_path):
    """Claude Code rewrites its own keys in ~/.claude.json: rollback then removes only our entry."""
    p = tmp_path / "cc.json"
    p.write_text(DESKTOP, encoding="utf-8")
    _apply("claude-code", p)
    later = p.read_text("utf-8").replace('"a": 1', '"a": 2')
    p.write_text(later, encoding="utf-8")
    r = sc.rollback(_target("claude-code", p))
    assert r.ok and "只恢复" in r.message
    data = json.loads(p.read_text("utf-8"))
    assert sc.NAME not in data["mcpServers"] and data["preferences"]["a"] == 2
    assert data["mcpServers"] == json.loads(DESKTOP)["mcpServers"]


def test_unparseable_config_is_left_alone(tmp_path):
    p = tmp_path / "desk.json"
    p.write_text('{"mcpServers": {', encoding="utf-8")
    pl, r = _apply("claude-desktop", p)
    assert pl.action == "error" and not r.ok and p.read_text("utf-8") == '{"mcpServers": {' and not sc.backups(p)


# --------------------------------------------------------------------------- the real command ----
def _fake_stata(tmp_path: Path) -> Path:
    d = tmp_path / "FakeStata18"
    (d / "utilities" / "pystata").mkdir(parents=True, exist_ok=True)
    (d / "StataSE-64.exe").write_bytes(b"")
    return d


def _cli(tmp_path: Path, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "APPDATA": str(home), "LOCALAPPDATA": str(home),
           "CODEX_HOME": str(home / ".codex"), "CLAUDE_CONFIG_DIR": str(home), "USERPROFILE": str(home),
           "HOME": str(home), "STATA_APPS_CLAUDE_DESKTOP_CONFIG": str(tmp_path / "desk.json"),
           "STATA_APPS_CLAUDE_CODE_CONFIG": str(tmp_path / "cc.json"),
           "STATA_APPS_ANTIGRAVITY_CONFIG": str(tmp_path / "anti.json"),
           "STATA_APPS_OPENCODE_CONFIG": str(tmp_path / "open.json"),
           "STATA_APPS_CODEX_CONFIG": str(tmp_path / "config.toml"), **(env_extra or {})}
    env.pop("STATA_APPS_CLAUDE_CLI", None)
    return subprocess.run([sys.executable, "-m", "stata_apps", "setup", "--stata-dir", str(_fake_stata(tmp_path)),
                           *args], capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)


def test_cli_preview_apply_repeat_rollback(tmp_path):
    files = {"anti.json": DESKTOP, "open.json": DESKTOP.replace("mcpServers", "mcp"),
             "desk.json": DESKTOP, "cc.json": '{\n  "numStartups": 3\n}\n', "config.toml": CODEX}
    for n, t in files.items():
        (tmp_path / n).write_text(t, encoding="utf-8", newline="")
    r = _cli(tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("将新增 stata-apps") == 5 and r.stdout.count("+[mcp_servers.stata-apps]") == 1
    assert "FakeStata18" in r.stdout and "edition se" in r.stdout and "preview only" in r.stdout
    assert all((tmp_path / n).read_text("utf-8") == t for n, t in files.items())
    assert not list(tmp_path.glob("*backup*"))
    r = _cli(tmp_path, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("已写入并校验") == 5 and r.stdout.count("备份 / backup") == 5
    cfg = tomllib.loads((tmp_path / "config.toml").read_text("utf-8"))
    assert cfg["mcp_servers"]["stata-apps"]["env"]["STATA_APPS_EDITION"] == "se"
    assert cfg["mcp_servers"]["stata"] == tomllib.loads(CODEX)["mcp_servers"]["stata"]
    assert json.loads((tmp_path / "desk.json").read_text("utf-8"))["mcpServers"]["mcp-stata"] == \
        json.loads(DESKTOP)["mcpServers"]["mcp-stata"]
    r = _cli(tmp_path, "--apply")
    assert r.returncode == 0 and r.stdout.count("无需修改") == 5 and len(list(tmp_path.glob("*backup*"))) == 5
    r = _cli(tmp_path, "--rollback")
    assert r.returncode == 0 and r.stdout.count("已回滚") == 5, r.stdout
    assert all((tmp_path / n).read_text("utf-8") == t for n, t in files.items())
    # nothing escaped into the redirected "home" either
    assert not any(p.is_file() for p in (tmp_path / "home").rglob("*"))


def test_cli_broken_write_exit_code(tmp_path):
    (tmp_path / "desk.json").write_text(DESKTOP, encoding="utf-8")
    r = _cli(tmp_path, "--apply", "--client", "claude-desktop", env_extra={"STATA_APPS_SETUP_TEST_CORRUPT": "1"})
    assert r.returncode == 1 and "已自动回滚" in r.stdout
    assert (tmp_path / "desk.json").read_text("utf-8") == DESKTOP


@pytest.mark.skipif(not (shutil.which("claude.cmd") or shutil.which("claude.exe")), reason="claude CLI not installed")
def test_real_claude_cli_into_temp_config_dir(tmp_path):
    """The real `claude mcp add/remove`, but with CLAUDE_CONFIG_DIR pointing to tmp_path (its own file only)."""
    ccdir = tmp_path / "ccdir"
    ccdir.mkdir()
    env = {"CLAUDE_CONFIG_DIR": str(ccdir), "STATA_APPS_CLAUDE_CODE_CONFIG": ""}
    base = [sys.executable, "-m", "stata_apps", "setup", "--client", "claude-code"]
    e = {**os.environ, "PYTHONIOENCODING": "utf-8", **env}
    e.pop("STATA_APPS_CLAUDE_CODE_CONFIG")
    e.pop("STATA_APPS_CLAUDE_CLI", None)
    run = lambda *a: subprocess.run(base + list(a), capture_output=True, text=True, encoding="utf-8", env=e,  # noqa: E731
                                    timeout=180)
    r = run("--apply", "--stata-dir", str(_fake_stata(tmp_path)))
    assert r.returncode == 0 and "claude CLI" in r.stdout, r.stdout + r.stderr
    assert str(ccdir) in r.stdout
    data = json.loads((ccdir / ".claude.json").read_text("utf-8"))
    assert data["mcpServers"]["stata-apps"]["env"]["STATA_APPS_EDITION"] == "se"
    # update via remove + add
    d2 = tmp_path / "Other" / "Stata18"
    (d2 / "utilities" / "pystata").mkdir(parents=True)
    (d2 / "StataMP-64.exe").write_bytes(b"")
    r = run("--apply", "--stata-dir", str(d2))
    assert r.returncode == 0 and "mcp remove" in r.stdout, r.stdout + r.stderr
    data = json.loads((ccdir / ".claude.json").read_text("utf-8"))
    assert data["mcpServers"]["stata-apps"]["env"]["STATA_APPS_STATA_DIR"] == str(d2)
    r = run("--apply", "--stata-dir", str(d2))
    assert "无需修改" in r.stdout
