import shlex

from nsfwbench.collect import applescript, sampler_shell


def test_paths_with_spaces_are_quoted():
    shell = sampler_shell("/a b/out.txt", "/a b/stop", limit=9)
    words = shlex.split(shell)
    assert "/a b/out.txt" in words and "/a b/stop" in words
    assert "-n 9" in shell and shell.startswith("/usr/bin/powermetrics ")


def test_applescript_keeps_quotes_backslashes_and_non_ascii():
    script = applescript('echo "é\\"')
    assert script.startswith('do shell script "echo \\"é\\\\\\"" with prompt ')
    assert script.endswith("with administrator privileges")
