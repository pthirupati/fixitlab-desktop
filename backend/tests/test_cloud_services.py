"""The cloud services added behind `svc_cli`: the gcloud, bq and az lines a learner types, what they answer, what they
refuse, and that the console's command words reach the same state."""

import json
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import azure_engine as ae
from apps.vmware_sim import gcp_engine as ge


class _Cloud(SimpleTestCase):
    engine = None
    user = ""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        self.engine.get_state(self.sid)
        self.engine.apply_action(self.sid, "login", {"user": self.user})
        self.addCleanup(self.engine.drop_session, self.sid)

    def ok(self, line):
        res = self.engine.run_command(self.sid, line)
        self.assertEqual(res["rc"], 0, f"{line}: {res.get('stderr')}")
        return res["stdout"]

    def no(self, line, needle):
        before = json.dumps(self.svc(), sort_keys=True)
        res = self.engine.run_command(self.sid, line)
        self.assertNotEqual(res["rc"], 0, f"{line} was accepted: {res.get('stdout')}")
        self.assertIn(needle, res["stderr"], line)
        self.assertEqual(before, json.dumps(self.svc(), sort_keys=True), f"{line} changed state while refusing")

    def svc(self):
        return self.engine.get_state(self.sid)["state"]["svc"]


class GcloudServiceTests(_Cloud):
    engine = ge
    user = "admin@fixitlab.io"

    def test_unmodelled_commands_and_flags_are_refused(self):
        self.no("gcloud builds list --filter=status=FAILURE", "unrecognized arguments: --filter")
        self.no("gcloud builds submit --config=cloudbuild.yaml", "does not read build config files")
        self.no("gcloud deploy apply --file=clouddeploy.yaml --region=us-central1", "does not read")
        self.no("gcloud app deploy app.yaml", "does not read app.yaml")
        self.no("gcloud dataproc workflow-templates list --region=us-central1", "Invalid choice")
        self.no("gcloud redis instances list", "argument --region: Must be specified.")
        self.no("gcloud redis instances create c1 --region=us-central1 --tier=gold", "Invalid choice: 'gold'")
        self.no("gcloud redis instances list --region=us-central1 --project=other", "does not have permission")

    def test_cloud_build_and_triggers(self):
        self.assertIn("uploadArtifacts", self.ok("gcloud builds log 1b4e28ba"))
        self.assertIn("SUCCESS", self.ok("gcloud builds submit --tag=gcr.io/fixitlab-prod-247319/web:2 ."))
        self.no("gcloud builds submit --tag=docker.io/me/web", "invalid image name")
        self.no("gcloud builds cancel 1b4e28ba", "already finished")
        self.no("gcloud builds triggers run deploy-web --branch=feature", "does not match")
        self.ok("gcloud builds triggers run deploy-web --branch=main")
        self.assertEqual(len(self.svc()["builds"]), 3)

    def test_deploy_promotion_needs_approval(self):
        base = "--delivery-pipeline=web-pipeline --region=us-central1"
        self.ok(f"gcloud deploy releases create rel-002 {base} --images=web=img:2")
        self.ok(f"gcloud deploy releases promote --release=rel-002 {base}")
        rollouts = self.ok(f"gcloud deploy rollouts list --release=rel-002 {base}")
        self.assertIn("NEEDS_APPROVAL", rollouts)
        self.ok(f"gcloud deploy rollouts approve rel-002-to-prod-0001 --release=rel-002 {base}")
        self.no(f"gcloud deploy rollouts approve rel-002-to-prod-0001 --release=rel-002 {base}", "not pending approval")

    def test_security_command_center(self):
        out = self.ok('gcloud scc findings list projects/fixitlab-prod-247319 --filter=\'severity="CRITICAL"\'')
        self.assertIn("PUBLIC_BUCKET_ACL", out)
        self.assertNotIn("OPEN_SSH_PORT", out)
        self.ok("gcloud scc findings set-mute finding-mfa --project=fixitlab-prod-247319 --mute=MUTED")
        self.assertEqual([f["mute"] for f in self.svc()["findings"] if f["name"] == "finding-mfa"], ["MUTED"])
        self.no("gcloud scc findings list", "PARENT")

    def test_vertex_endpoint_lifecycle(self):
        r = "--region=us-central1"
        self.ok(f"gcloud ai endpoints deploy-model 7310552 {r} --model=4821093 --display-name=v1")
        self.no(f"gcloud ai endpoints delete 7310552 {r}", "still has deployed models")
        self.no(f"gcloud ai models delete 4821093 {r}", "undeploy it first")
        deployed = self.svc()["endpoints"][0]["deployedModels"][0]["id"]
        self.ok(f"gcloud ai endpoints undeploy-model 7310552 {r} --deployed-model-id={deployed}")
        self.ok(f"gcloud ai endpoints delete 7310552 {r}")

    def test_dataflow_composer_dataproc(self):
        job = self.svc()["dataflow_jobs"][0]["id"]
        self.ok(f"gcloud dataflow jobs drain {job} --region=us-central1")
        self.no(f"gcloud dataflow jobs drain {job} --region=us-central1", "not running")
        self.no("gcloud dataflow jobs run x --gcs-location=gs://nope/t --region=us-central1", "does not exist")
        self.ok("gcloud composer environments create af --location=us-central1")
        self.ok("gcloud composer environments run af --location=us-central1 dags unpause -- daily_etl")
        self.assertFalse(self.svc()["composer"][0]["dags"]["daily_etl"])
        self.no("gcloud dataproc clusters create etl --region=us-central1 --num-workers=1", "at least 2 workers")
        self.ok("gcloud dataproc clusters create etl --region=us-central1")
        self.ok("gcloud dataproc clusters stop etl --region=us-central1")
        self.no("gcloud dataproc jobs submit pyspark file:///x.py --cluster=etl --region=us-central1", "need a running cluster")

    def test_data_services_and_app_engine(self):
        self.ok("gcloud bigtable instances create metrics --display-name=M --cluster-config=id=m-c1,zone=us-central1-b,nodes=2")
        self.ok("gcloud bigtable clusters update m-c1 --instance=metrics --num-nodes=4")
        self.ok("gcloud firestore databases create --location=nam5 --delete-protection")
        self.no("gcloud firestore databases delete --database='(default)'", "delete protection")
        self.ok("gcloud firestore databases update --database='(default)' --no-delete-protection")
        self.ok("gcloud firestore databases delete --database='(default)' --quiet")
        self.ok("gcloud redis instances create c1 --region=us-central1 --size=2")
        self.no("gcloud redis instances failover c1 --region=us-central1", "Standard tier")
        self.no("gcloud app versions delete v1", "traffic allocated")
        self.ok("gcloud app services set-traffic default --splits=v2=1")
        self.ok("gcloud app versions delete v1")
        self.assertEqual([v["id"] for v in self.svc()["app_versions"]], ["v2"])

    def test_autopilot_cluster_has_no_pools_to_resize(self):
        self.ok("gcloud container clusters create-auto auto-1 --region=us-central1")
        self.assertIn("auto-1", self.ok("gcloud container clusters list"))
        res = ge.run_command(self.sid, "gcloud container clusters resize auto-1 --num-nodes=5")
        self.assertNotEqual(res["rc"], 0)

    def test_bq(self):
        self.assertIn("analytics", self.ok("bq ls"))
        self.no("bq query 'SELECT 1'", "legacy SQL")
        whole = self.ok("bq query --use_legacy_sql=false --dry_run 'SELECT * FROM analytics.events'")
        one = self.ok("bq query --nouse_legacy_sql --dry_run 'SELECT user_id FROM analytics.events'")
        self.assertIn("4200000000 bytes", whole)
        self.assertIn("1050000000 bytes", one)
        self.ok("bq mk --table --time_partitioning_field=day --require_partition_filter analytics.orders day:DATE,total:NUMERIC")
        self.no("bq query --use_legacy_sql=false --dry_run 'SELECT total FROM analytics.orders'", "partition elimination")
        self.ok("bq query --use_legacy_sql=false --dry_run \"SELECT total FROM analytics.orders WHERE day = '2026-12-01'\"")
        self.no("bq rm -r -d analytics", "does not answer prompts")
        self.no("bq rm -f -d analytics", "still in use")

    def test_console_words_and_terminal_share_state(self):
        res = ge.apply_action(self.sid, "svc_cli", {"binary": "gcloud", "tokens": ["redis", "instances", "create", "ui", "--region=us-central1"]})
        self.assertTrue(res["ok"], res)
        self.assertIn("ui", self.ok("gcloud redis instances list --region=us-central1"))


class AzServiceTests(_Cloud):
    engine = ae
    user = "admin@fixitlab.onmicrosoft.com"
    rg = "-g rg-fixitlab-prod"

    def test_refusals(self):
        self.no(f"az redis create {self.rg} -n c1 -l eastus --sku Basic --vm-size p1", "does not belong")
        self.no(f"az redis create {self.rg} -n c1", "the following arguments are required")
        self.no("az redis list --query [].name", "unrecognized arguments: --query")
        self.no("az redis list -o tsv", "not modelled")
        self.no("az network front-door list", "az afd")
        self.no("az redis show -g nope -n c1", "ResourceGroupNotFound")
        self.no(f"az redis show {self.rg} -n c1", "ResourceNotFound")

    def test_application_gateway_health_follows_the_vm(self):
        create = (f"az network application-gateway create {self.rg} -n agw --vnet-name vnet-prod --public-ip-address pip-new "
                  "--priority 100 --servers 10.10.1.4 --subnet ")
        self.no(create + "snet-web", "subnet of its own")
        self.ok("az network vnet subnet create -g rg-fixitlab-prod --vnet-name vnet-prod -n snet-agw --address-prefixes 10.10.9.0/24")
        self.ok("az network public-ip create -g rg-fixitlab-prod -n pip-new")
        self.ok(create + "snet-agw")
        health = f"az network application-gateway show-backend-health {self.rg} -n agw"
        self.assertIn('"Healthy"', self.ok(health))
        self.ok("az vm stop -g rg-fixitlab-prod -n vm-web01")
        self.assertIn('"Unhealthy"', self.ok(health))
        self.ok(f"az network application-gateway stop {self.rg} -n agw")
        self.no(health, "is stopped")

    def test_expressroute_needs_the_provider(self):
        self.ok(f"az network express-route create {self.rg} -n er2 --bandwidth 1 Gbps --provider Equinix --peering-location 'Washington DC'")
        peering = (f"az network express-route peering create {self.rg} --peering-type AzurePrivatePeering --peer-asn 65010 "
                   "--vlan-id 100 --primary-peer-subnet 192.168.1.0/30 --secondary-peer-subnet 192.168.2.0/30 --circuit-name ")
        self.no(peering + "er2", "has not provisioned")
        self.ok(peering + "er-onprem")
        self.no(f"az network express-route delete {self.rg} -n er-onprem", "deprovision")

    def test_front_door_route_needs_an_origin(self):
        p = f"{self.rg} --profile-name fd"
        self.ok(f"az afd profile create {p} --sku Standard_AzureFrontDoor")
        self.ok(f"az afd endpoint create {p} --endpoint-name web")
        self.ok(f"az afd origin-group create {p} --origin-group-name og --sample-size 4 --successful-samples-required 3 "
                "--additional-latency-in-milliseconds 50")
        route = f"az afd route create {p} --endpoint-name web --route-name r1 --origin-group og --https-redirect Enabled"
        self.no(route, "at least one enabled origin")
        self.ok(f"az afd origin create {p} --origin-group-name og --origin-name o1 --host-name app.contoso.com")
        self.ok(route)

    def test_virtual_wan_site_recovery_and_arc(self):
        self.ok(f"az network vwan create {self.rg} -n wan")
        hub = f"az network vhub create {self.rg} -n hub --vwan wan --address-prefix "
        self.no(hub + "10.10.0.0/24", "overlaps")
        self.ok(hub + "10.200.0.0/24")
        self.no(f"az network vwan delete {self.rg} -n wan", "hubs")
        item = (f"{self.rg} --vault-name rsv-dr-westus --fabric-name asr-a2a-eastus "
                "--protection-container asr-a2a-eastus-container -n vm-web01")
        self.no(f"az site-recovery protected-item failover-commit {item}", "not allowed")
        self.ok(f"az site-recovery protected-item unplanned-failover {item}")
        self.ok(f"az site-recovery protected-item failover-commit {item}")
        self.ok(f"az site-recovery protected-item reprotect {item}")
        self.assertEqual(self.svc()["recovery"][0]["activeLocation"], "Recovery")
        ext = "--publisher Microsoft.Azure.Monitor --type AzureMonitorLinuxAgent --location eastus -n ama"
        self.no(f"az connectedmachine extension create {self.rg} --machine-name onprem-app02 {ext}", "Disconnected")
        self.ok(f"az connectedmachine extension create {self.rg} --machine-name onprem-db01 {ext}")

    def test_redis_and_postgres(self):
        self.ok(f"az redis create {self.rg} -n c1 -l eastus --sku Standard --vm-size c1")
        self.no(f"az redis update {self.rg} -n c1 --sku Basic", "scaled down")
        self.no(f"az redis delete {self.rg} -n c1", "--yes")
        self.ok(f"az redis delete {self.rg} -n c1 -y")
        pg = f"az postgres flexible-server"
        self.ok(f"{pg} create {self.rg} -n pg1 --public-access None")
        self.no(f"{pg} update {self.rg} -n pg1 --storage-size 64", "cannot be decreased")
        self.ok(f"{pg} firewall-rule create {self.rg} -s pg1 -n office --start-ip-address 203.0.113.1 --end-ip-address 203.0.113.9")
        self.ok(f"{pg} parameter set {self.rg} -s pg1 -n max_connections -v 200")
        self.assertEqual(json.loads(self.ok(f"{pg} parameter show {self.rg} -s pg1 -n max_connections"))["value"], "200")
        self.ok(f"{pg} stop {self.rg} -n pg1")
        self.no(f"{pg} restart {self.rg} -n pg1", "Ready")
        self.assertIn("Stopped", self.ok(f"{pg} list -o table"))
