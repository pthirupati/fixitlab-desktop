"""Consequence probes for the Docker and Kubernetes playgrounds: what one command does, the next one sees."""
import uuid

from django.test import SimpleTestCase

from apps.labs import playground_engine as pg


class _Play(SimpleTestCase):
    slug = ""

    def setUp(self):
        self.sid = f"probe-{uuid.uuid4()}"
        self.addCleanup(pg.reset, self.sid)
        self.definition = pg.PLAYGROUNDS[self.slug]

    def out(self, line):
        result = pg.run_terminal(self.sid, self.definition, line)
        self.assertTrue(result["ok"], result)
        return result["output"]


class Docker(_Play):
    slug = "docker"

    def test_published_port_volume_and_network_in_use(self):
        self.out("docker volume create data")
        self.out("docker network create appnet")
        self.out("docker run -d --name web -p 8080:80 -v data:/usr/share/nginx/html --network appnet nginx")
        self.assertIn("web", self.out("docker ps"))
        self.assertIn(":8080", self.out("ss -tlnp"))
        self.assertIn("200 OK", self.out("curl -sI http://localhost:8080"))
        self.assertIn("in use", self.out("docker volume rm data"))
        self.assertIn("active endpoints", self.out("docker network rm appnet"))
        self.out("docker stop web")
        self.assertNotIn(":8080", self.out("ss -tlnp"))
        self.assertIn("stop", self.out("docker events --since 10m"))

    def test_daemon_down_is_down_everywhere(self):
        self.out("sudo systemctl stop docker docker.socket")
        self.assertIn("Cannot connect to the Docker daemon", self.out("docker ps"))


class Kubernetes(_Play):
    slug = "kubernetes"

    def test_replicas_services_and_delete(self):
        self.out("kubectl create deployment web --image=nginx --replicas=3")
        self.out("kubectl expose deployment web --port=80")
        self.assertIn("3/3", self.out("kubectl get deployment web"))
        endpoints = self.out("kubectl get endpoints web")
        self.assertEqual(endpoints.count(":80"), 3, endpoints)
        self.assertIn("ScalingReplicaSet", self.out("kubectl get events"))
        deleted = self.out("kubectl delete pod -l app=web")
        self.assertEqual(deleted.count("deleted"), 3, deleted)
        self.assertIn("3/3", self.out("kubectl get deployment web"))

    def test_bad_image_is_not_running(self):
        self.out("kubectl create deployment bad --image=nginx:does-not-exist")
        self.assertRegex(self.out("kubectl get pods"), "ImagePullBackOff|ErrImagePull")
