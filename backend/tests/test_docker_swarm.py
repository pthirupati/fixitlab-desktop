"""`docker swarm`, `node`, `service` and `stack` on the lab's single Docker host."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import docker_engine as de


class SwarmTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        de.get_state(self.sid, "dock-port-already-allocated")  # swarm runs on the graded runtime model

    def sh(self, line, rc=0):
        res = de.apply_action(self.sid, "cli", {"line": line})
        out = res.get("output", res.get("out", ""))
        self.assertEqual(res.get("exit"), rc, f"{line}: {out}")
        return out

    def test_a_service_needs_a_manager(self):
        self.assertIn("This node is not a swarm manager", self.sh("docker service ls", 1))
        self.assertIn("Swarm initialized", self.sh("docker swarm init"))
        self.assertIn("already part of a swarm", self.sh("docker swarm init", 1))
        self.assertIn("Leader", self.sh("docker node ls"))
        self.assertIn("connection refused", self.sh("docker swarm leave --force && docker swarm join --token SWMTKN-1-x 10.0.0.9", 1))

    def test_replicas_are_kept_and_scaled(self):
        self.sh("docker swarm init")
        out = self.sh("docker service create --name fleet --replicas 3 -p 8088:80 nginx")
        self.assertIn("verify: Service converged", out)
        self.assertIn("3/3", self.sh("docker service ls"))
        self.assertIn("*:8088->80/tcp", self.sh("docker service ls"))
        first = self.sh("docker ps -q --filter name=fleet").split()[0]
        self.sh(f"docker rm -f {first}")
        self.assertIn("3/3", self.sh("docker service ls"))
        self.assertIn("task: non-zero exit", self.sh("docker service ps fleet"))
        self.sh("docker service scale fleet=1")
        self.assertEqual(len(self.sh("docker ps -q --filter name=fleet").split()), 1)
        self.sh("docker node update --availability drain self")
        self.assertIn("0/1", self.sh("docker service ls"))
        self.sh("docker node update --availability active self")
        self.assertIn("1/1", self.sh("docker service ls"))
        self.assertIn("already in use by service 'fleet'", self.sh("docker service create --name other -p 8088:80 nginx", 1))
        self.sh("docker service rm fleet")
        self.assertEqual(self.sh("docker ps -aq --filter name=fleet").split(), [])

    def test_stack_deploy_and_remove(self):
        self.sh("docker swarm init")
        self.sh("printf 'services:\\n  web:\\n    image: nginx\\n    deploy:\\n      replicas: 2\\n  cache:\\n    image: redis\\n' > stack.yml")
        out = self.sh("docker stack deploy -c stack.yml shop")
        self.assertIn("Creating network shop_default", out)
        self.assertIn("Creating service shop_web", out)
        self.assertIn("shop", self.sh("docker stack ls"))
        self.assertIn("2/2", self.sh("docker stack services shop"))
        self.assertIn("Updating service shop_web", self.sh("docker stack deploy -c stack.yml shop"))
        self.assertIn("Removing network shop_default", self.sh("docker stack rm shop"))
        self.assertIn("Nothing found in stack", self.sh("docker stack rm shop", 1))
