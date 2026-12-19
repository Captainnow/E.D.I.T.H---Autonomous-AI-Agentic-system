"""run_code: opening an app goes to the launcher; PowerShell errors read as text."""

from __future__ import annotations

import pytest

from edith.server import code_runner


@pytest.mark.parametrize(
    "code,target",
    [
        ('Start-Process "inzx" -ErrorAction SilentlyContinue', "inzx"),
        ("Start-Process inzx", "inzx"),
        ("start 'Spotify'", "Spotify"),
        ("Start-Process -FilePath notepad", "notepad"),
    ],
)
def test_opening_an_app_by_name_is_a_launch(code, target):
    assert code_runner.launch_target("powershell", code) == target


@pytest.mark.parametrize(
    "code",
    [
        r'Start-Process "C:\Program Files\App\app.exe"',
        "Start-Process https://example.com",
        "Start-Process notepad; Remove-Item x",
        "Get-Process | Start-Process",
        "Start-Process $env:TEMP",
        "Start-Process setup.msi",
    ],
)
def test_anything_more_stays_a_script(code):
    assert code_runner.launch_target("powershell", code) is None
    assert code_runner.launch_target("python", "Start-Process inzx") is None


def test_run_code_launch_uses_the_launcher_without_asking(monkeypatch):
    seen = []
    monkeypatch.setattr(
        code_runner, "_open", lambda t, said: seen.append((t, said)) or f"Opened {t}."
    )
    out = code_runner.run(
        "run_code",
        {"language": "powershell", "code": 'Start-Process "inzx"'},
        "open inzx and play rage of raga",
    )
    assert out == "Opened inzx." and seen == [
        ("inzx", "open inzx and play rage of raga")
    ]
    # an approved draft from before this fix is opened the same way
    assert (
        code_runner.execute(
            "run_code", {"language": "powershell", "code": "Start-Process inzx"}
        )
        == "Opened inzx."
    )


def test_clixml_errors_become_plain_text():
    raw = (
        '#< CLIXML\r\n<Objs Version="1.1.0.1" xmlns="http://schemas.microsoft.com/powershell/2004/04">'
        '<S S="Error">Start-Process : This command cannot be run due to the error: The system cannot find the file '
        'specified._x000D__x000A_</S><S S="Error">At line:1 char:90_x000D__x000A_</S>'
        '<S S="Error">+ ... ; Start-Process &quot;inzx&quot; -ErrorAction SilentlyContinue_x000D__x000A_</S>'
        '<S S="Error">    + CategoryInfo          : InvalidOperation: (:) [Start-Process], InvalidOperationException_x000D__x000A_</S>'
        "</Objs>"
    )
    assert code_runner.plain_errors(raw) == (
        "Start-Process : This command cannot be run due to the error: The system cannot find the file specified."
    )
    assert code_runner.plain_errors("plain error") == "plain error"
