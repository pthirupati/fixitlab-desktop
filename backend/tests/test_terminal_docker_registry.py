"""login, tag, push, update and port in the plain terminal's docker."""
from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.rhel_shell import RHELShell


def _run(sh, line):
    out = sh.run(line)
    return str(out), sh.state.last_exit_code


class TerminalDockerRegistryTests(SimpleTestCase):
    def test_login_tag_push_and_pull_back(self):
        sh = RHELShell(scenario_slug="plain-linux")
        out, code = _run(sh, "docker tag nginx:latest registry.example.com/team/web:1.0")
        assert code == 0, out
        out, code = _run(sh, "docker push registry.example.com/team/web:1.0")
        assert code == 1 and "denied" in out
        out, code = _run(sh, "echo s3cret | docker login registry.example.com -u dev --password-stdin")
        assert code == 0 and "Login Succeeded" in out, out
        assert "registry.example.com" in _run(sh, "cat ~/.docker/config.json")[0]
        out, code = _run(sh, "docker push registry.example.com/team/web:1.0")
        assert code == 0 and "digest: sha256:" in out, out
        assert _run(sh, "docker rmi registry.example.com/team/web:1.0")[1] == 0
        assert "nginx" in _run(sh, "docker images")[0]  # the other tag stays
        out, code = _run(sh, "docker pull registry.example.com/team/web:1.0")
        assert code == 0, out
        assert "Removing login" in _run(sh, "docker logout registry.example.com")[0]


    def test_nothing_is_claimed_that_did_not_happen(self):
        sh = RHELShell(scenario_slug="plain-linux")
        for line in ("docker login", "docker push missing:1", "docker tag missing other", "docker update web",
                     "docker update --bogus 1 web", "docker port nope", "docker port web 81"):
            assert _run(sh, line)[1] != 0, line


    def test_update_and_port(self):
        sh = RHELShell(scenario_slug="plain-linux")
        assert _run(sh, "docker update --restart=always --memory 256m web") == ("web", 0)
        inspected = _run(sh, "docker inspect web")[0]
        assert '"Name": "always"' in inspected and '"Memory": 268435456' in inspected
        assert _run(sh, "docker port web")[0] == "80/tcp -> 0.0.0.0:80"
        assert _run(sh, "docker port web 80") == ("0.0.0.0:80", 0)
