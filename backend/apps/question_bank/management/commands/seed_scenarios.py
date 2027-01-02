"""
Management command: seed_scenarios
Loads scenario definitions from YAML files in the scenarios/ directory.
Usage: python manage.py seed_scenarios
"""

import os
import yaml
from django.core.management.base import BaseCommand, CommandError
from django.db.models import F
from django.utils.text import Truncator
from apps.question_bank import catalog_curation, catalog_rules
from apps.question_bank.models import Technology, Scenario
from apps.question_bank.linked_tutorial_map import resolve_linked_tutorial
from apps.hints.models import Hint
from apps.itsm import lab_steps

TECH_META = {
    "aws": {"slug": "aws", "name": "AWS Cloud", "icon": "cloud", "color": "orange", "order": 34},
    "linux": {"slug": "linux", "name": "Linux Administration", "icon": "terminal", "color": "cyan", "order": 5},
    "networking": {"slug": "networking", "name": "Networking", "icon": "globe", "color": "blue", "order": 7},
    "vmware": {"slug": "vmware", "name": "VMware vSphere", "icon": "server", "color": "blue", "order": 8},
    "database": {"slug": "database", "name": "Database Administration", "icon": "database", "color": "blue", "order": 10},
    "docker": {"slug": "docker", "name": "Docker & Containers", "icon": "container", "color": "cyan", "order": 11},
    "ansible": {"slug": "ansible", "name": "Ansible Automation", "icon": "network", "color": "purple", "order": 12},
    "kubernetes": {"slug": "kubernetes", "name": "Kubernetes", "icon": "layers", "color": "indigo", "order": 13},
    "baremetal": {"slug": "baremetal", "name": "Bare Metal & IPMI", "icon": "server", "color": "orange", "order": 14},
    "ai-infra": {
        "slug": "ai-infra",
        "name": "AI Infrastructure Engineering",
        "icon": "cpu",
        "color": "green",
        "order": 13,
        "price": 499,
    },
    "gpu": {"slug": "gpu", "name": "NVIDIA GPU & CUDA", "icon": "cpu", "color": "green", "order": 15},
    "amd": {"slug": "amd", "name": "AMD GPU & ROCm", "icon": "cpu", "color": "red", "order": 16},
    "python": {"slug": "python", "name": "Python Development", "icon": "code", "color": "yellow", "order": 16},
    "java": {"slug": "java", "name": "Java Development", "icon": "code", "color": "orange", "order": 17},
    "html": {"slug": "html", "name": "HTML & Web Servers", "icon": "globe", "color": "pink", "order": 18},
    "shell-script": {"slug": "shell-script", "name": "Shell Scripting", "icon": "terminal", "color": "teal", "order": 19},
    "devops": {"slug": "devops", "name": "DevOps", "icon": "layers", "color": "purple", "order": 20},
    "security": {"slug": "security", "name": "Security", "icon": "shield", "color": "red", "order": 21},
    "grafana": {"slug": "grafana", "name": "Grafana Observability", "icon": "activity", "color": "orange", "order": 22},
    "prometheus": {"slug": "prometheus", "name": "Prometheus Monitoring", "icon": "activity", "color": "red", "order": 23},
    "prompt-engineering": {"slug": "prompt-engineering", "name": "Prompt Engineering & AI Mastery", "icon": "sparkles", "color": "purple", "order": 1, "price": 0},
    "javascript": {"slug": "javascript", "name": "JavaScript", "icon": "code", "color": "yellow", "order": 24},
    "nodejs": {"slug": "nodejs", "name": "Node.js", "icon": "code", "color": "green", "order": 25},
    "react": {"slug": "react", "name": "React", "icon": "layers", "color": "cyan", "order": 26},
    "postgresql": {"slug": "postgresql", "name": "PostgreSQL", "icon": "database", "color": "blue", "order": 27},
    "mysql": {"slug": "mysql", "name": "MySQL", "icon": "database", "color": "blue", "order": 28},
    "sqlite": {"slug": "sqlite", "name": "SQLite", "icon": "database", "color": "teal", "order": 29},
    "rhel-linux": {"slug": "rhel-linux", "name": "RHEL Linux", "icon": "terminal", "color": "red", "order": 6},
    "nmap": {"slug": "nmap", "name": "Nmap Network Scanning", "icon": "globe", "color": "green", "order": 30},
    "wireshark": {"slug": "wireshark", "name": "Wireshark Packet Analysis", "icon": "activity", "color": "blue", "order": 31},
    "peoplesoft": {"slug": "peoplesoft", "name": "PeopleSoft Administration", "icon": "server", "color": "orange", "order": 32},
    "ai-ml": {"slug": "ai-ml", "name": "AI & Machine Learning", "icon": "sparkles", "color": "purple", "order": 2},
    "data-science": {"slug": "data-science", "name": "Data Science", "icon": "activity", "color": "pink", "order": 3},
    "windows": {"slug": "windows", "name": "Windows Server", "icon": "server", "color": "blue", "order": 9},
    "gitops": {"slug": "gitops", "name": "GitOps (ArgoCD & Flux)", "icon": "git-branch", "color": "orange", "order": 35, "description": "Declarative continuous delivery with ArgoCD and Flux — sync failures, drift, App-of-Apps, and reconciliation incidents"},
    "devsecops-supplychain": {"slug": "devsecops-supplychain", "name": "DevSecOps Supply Chain", "icon": "shield", "color": "red", "order": 36, "description": "Software supply-chain security — image CVE scanning, SBOMs, cosign signing, SLSA provenance, and Falco runtime detection"},
    "opentelemetry": {"slug": "opentelemetry", "name": "OpenTelemetry", "icon": "activity", "color": "indigo", "order": 37, "description": "Distributed tracing, metrics, and logs — Collector pipelines, context propagation, sampling, and cardinality control"},
    "service-mesh": {"slug": "service-mesh", "name": "Service Mesh (Istio & Linkerd)", "icon": "network", "color": "purple", "order": 38, "description": "mTLS, traffic routing, and resilience with Istio and Linkerd — sidecar injection, VirtualServices, outlier detection, and authorization policies"},
    "commvault": {"slug": "commvault", "name": "Commvault Backup & Recovery", "icon": "database", "color": "blue", "order": 39},
    "netapp": {"slug": "netapp", "name": "NetApp ONTAP Storage", "icon": "hard-drive", "color": "teal", "order": 40},
    "dellemc": {"slug": "dellemc", "name": "Dell EMC Unisphere / PowerMax", "icon": "server", "color": "blue", "order": 41},
    "datacenter": {"slug": "datacenter", "name": "Physical Data Center (DCIM)", "icon": "server", "color": "orange", "order": 42},
    "soc": {"slug": "soc", "name": "SOC / SIEM Analyst", "icon": "shield", "color": "red", "order": 43},
    "azure": {"slug": "azure", "name": "Microsoft Azure", "icon": "cloud", "color": "blue", "order": 44},
    "gcp": {"slug": "gcp", "name": "Google Cloud Platform", "icon": "cloud", "color": "yellow", "order": 45},
    "fde": {"slug": "fde", "name": "Forward Deployed Engineering", "icon": "briefcase", "color": "teal", "order": 46},
    "cybersecurity": {"slug": "cybersecurity", "name": "Cybersecurity", "icon": "shield", "color": "red", "order": 47},
    "platform-ops": {"slug": "platform-ops", "name": "Messaging, CI & Document Stores (Kafka, RabbitMQ, MongoDB, Pipelines)", "icon": "layers", "color": "orange", "order": 50},
    "k8s-platform": {"slug": "k8s-platform", "name": "Kubernetes Platform (Add-ons, Cilium, OpenShift)", "icon": "box", "color": "indigo", "order": 51},
    "web-identity": {"slug": "web-identity", "name": "Web, TLS, Vault & Identity", "icon": "key", "color": "green", "order": 52},
    "sec-engineering": {"slug": "sec-engineering", "name": "Detection & Policy as Code", "icon": "shield", "color": "red", "order": 53},
    "hpc-storage": {"slug": "hpc-storage", "name": "HPC & Open Storage (Slurm, InfiniBand, Ceph, ZFS)", "icon": "cpu", "color": "purple", "order": 54},
    "git": {"slug": "git", "name": "Git", "icon": "git-branch", "color": "orange", "order": 48},
    "redis": {"slug": "redis", "name": "Redis", "icon": "database", "color": "red", "order": 49},
}


# The libyaml loader is the same safe subset and about ten times faster; a refresh reads every lab file twice.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class Command(BaseCommand):
    help = "Seed the database with scenario definitions from YAML files"

    # Optional call_command(progress=fn): fn(labs_read, total) for a progress bar.
    stealth_options = ("progress",)

    def add_arguments(self, parser):
        parser.add_argument(
            "--dir",
            default="/scenarios",
            help="Root directory containing scenario YAML files",
        )
        parser.add_argument(
            "--technologies",
            default="",
            help="Comma-separated technology folder slugs to seed (default: all)",
        )
        parser.add_argument(
            "--merge-only",
            action="store_true",
            help="Only create new scenarios; do not overwrite existing scenario fields",
        )

    def _load_technology(self, tech_dir: str, tech_path: str) -> Technology:
        meta_path = os.path.join(tech_path, "technology.yaml")
        meta = dict(TECH_META.get(tech_dir, {}))
        if os.path.isfile(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                file_meta = yaml.load(f, Loader=_YAML_LOADER) or {}
                meta.update(file_meta)

        name = meta.get("name") or tech_dir.replace("-", " ").title()
        defaults = {
            "icon": meta.get("icon", "terminal"),
            "color": meta.get("color", "cyan"),
            "description": meta.get("description", f"{name} hands-on lab scenarios"),
            "price": meta.get("price", 499),
            "order": meta.get("order", 50),
            "coming_soon": meta.get("coming_soon", False),
            "is_active": meta.get("is_active", True),
        }
        slug = meta.get("slug")
        if slug:
            # 1. Try exact slug match first (idempotent updates)
            try:
                technology = Technology.objects.get(slug=slug)
                for k, v in {**defaults, "name": name}.items():
                    setattr(technology, k, v)
                technology.save()
                return technology
            except Technology.DoesNotExist:
                pass
            # 2. A record with the same name but old/different slug exists — migrate it
            try:
                technology = Technology.objects.get(name=name)
                technology.slug = slug
                for k, v in defaults.items():
                    setattr(technology, k, v)
                technology.save()
                return technology
            except Technology.DoesNotExist:
                pass
            # 3. Neither exists — create fresh
            return Technology.objects.create(slug=slug, name=name, **defaults)
        else:
            technology, _ = Technology.objects.update_or_create(
                name=name,
                defaults=defaults,
            )
            return technology

    def _assert_no_duplicate_slugs(self, scenarios_dir: str, tech_filter: set) -> None:
        """Pre-pass: fail if any scenario slug maps to >1 file on disk.

        Mirrors the tech_filter used by the write loop so a filtered seed only
        guards the files it will actually write. Raises CommandError listing
        every colliding (slug, [files]) so the failure is actionable.
        """
        slug_to_files: dict[str, list[str]] = {}
        for tech_dir in sorted(os.listdir(scenarios_dir)):
            tech_path = os.path.join(scenarios_dir, tech_dir)
            if not os.path.isdir(tech_path):
                continue
            if tech_filter and tech_dir.lower() not in tech_filter:
                continue
            for scenario_dir in sorted(os.listdir(tech_path)):
                yaml_path = os.path.join(tech_path, scenario_dir, "scenario.yaml")
                if not os.path.isfile(yaml_path):
                    continue
                try:
                    with open(yaml_path, encoding="utf-8") as f:
                        data = yaml.load(f, Loader=_YAML_LOADER)
                except yaml.YAMLError:
                    # Malformed YAML is reported (and skipped) by the write loop;
                    # don't crash the guard on it.
                    continue
                if not data:
                    continue
                slug = data.get("slug", scenario_dir)
                slug_to_files.setdefault(slug, []).append(yaml_path)

        collisions = {s: fs for s, fs in slug_to_files.items() if len(fs) > 1}
        if collisions:
            lines = [
                "Duplicate scenario slugs detected — seeding aborted to avoid "
                "silently overwriting scenarios (Scenario.slug is globally unique)."
            ]
            for slug in sorted(collisions):
                lines.append(f"  slug '{slug}' used by {len(collisions[slug])} files:")
                for path in sorted(collisions[slug]):
                    lines.append(f"      - {path}")
            lines.append(
                "Give each scenario a globally-unique slug (rename the alias "
                "copies) and re-run seed_scenarios."
            )
            raise CommandError("\n".join(lines))

    def _number_practice_sets(self) -> None:
        rows = list(Scenario.objects.filter(Scenario.browsable_q()).values_list("technology__slug", "slug"))
        sets = catalog_rules.practice_sets(rows)
        changed = []
        for lab in Scenario.objects.only("id", "slug", "practice_set", "set_number", "set_size"):
            wanted = sets.get(lab.slug, ("", 0, 0))
            if (lab.practice_set, lab.set_number, lab.set_size) != wanted:
                lab.practice_set, lab.set_number, lab.set_size = wanted
                changed.append(lab)
        Scenario.objects.bulk_update(changed, ["practice_set", "set_number", "set_size"], batch_size=500)

    def _title_and_recommend(self, labs: list[dict]) -> None:
        """Ticket titles for the labs just seeded, then the recommended core of the whole catalogue."""
        titles = catalog_curation.ticket_titles(labs)
        renamed = []
        for lab in Scenario.objects.filter(slug__in=[item["slug"] for item in labs]).only("id", "slug", "title", "authored_title"):
            wanted = titles.get(lab.slug) or lab.authored_title or lab.title
            if lab.title != wanted:
                lab.title = wanted
                renamed.append(lab)
        Scenario.objects.bulk_update(renamed, ["title"], batch_size=500)

        open_to_all = Scenario.objects.filter(is_active=True, is_practice=False, certification_only=False,
                                              technology__coming_soon=False)
        core = catalog_curation.core_set(list(open_to_all.values(
            "slug", "title", "authored_title", "difficulty", "category", "practice_set", "set_number",
            technology_slug=F("technology__slug"))))
        changed = []
        for lab in Scenario.objects.only("id", "slug", "is_core"):
            if lab.is_core != (lab.slug in core):
                lab.is_core = lab.slug in core
                changed.append(lab)
        Scenario.objects.bulk_update(changed, ["is_core"], batch_size=500)

    def handle(self, *args, **options):
        scenarios_dir = options["dir"]
        tech_filter = {
            t.strip().lower()
            for t in (options.get("technologies") or "").split(",")
            if t.strip()
        }
        merge_only = bool(options.get("merge_only"))

        if not os.path.exists(scenarios_dir):
            scenarios_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                "..",
                "scenarios",
            )

        if not os.path.exists(scenarios_dir):
            self.stderr.write(self.style.ERROR(f"Scenarios directory not found: {scenarios_dir}"))
            return

        # ── Collision guard (pre-pass) ──────────────────────────────────────
        # Scenario.slug is globally unique, but seeding does
        # update_or_create(slug=...) while iterating tech dirs in sorted order.
        # If two scenario.yaml files (in different tech dirs) declare the SAME
        # slug, only the last one written survives — every earlier file is
        # silently overwritten and vanishes from the platform. Detect that here
        # (honoring the same --dir/--technologies filters as the write loop)
        # and FAIL LOUDLY instead of losing scenarios.
        self._assert_no_duplicate_slugs(scenarios_dir, tech_filter)

        progress, seen = options.get("progress"), 0
        total = sum(os.path.isfile(os.path.join(scenarios_dir, t, d, "scenario.yaml"))
                    for t in os.listdir(scenarios_dir) if os.path.isdir(os.path.join(scenarios_dir, t))
                    for d in os.listdir(os.path.join(scenarios_dir, t))) if progress else 0

        count = 0
        seeded = []  # what the ticket titles are derived from
        for tech_dir in sorted(os.listdir(scenarios_dir)):
            tech_path = os.path.join(scenarios_dir, tech_dir)
            if not os.path.isdir(tech_path):
                continue
            if tech_filter and tech_dir.lower() not in tech_filter:
                continue
            # scenarios/shared holds helper scripts, not labs: it must not become an empty technology card.
            if not any(os.path.isfile(os.path.join(tech_path, d, "scenario.yaml")) for d in os.listdir(tech_path)):
                Technology.objects.filter(slug=tech_dir, scenarios__isnull=True).update(is_active=False)
                continue

            technology = self._load_technology(tech_dir, tech_path)

            for scenario_dir in sorted(os.listdir(tech_path)):
                yaml_path = os.path.join(tech_path, scenario_dir, "scenario.yaml")
                if not os.path.isfile(yaml_path):
                    continue

                if progress:
                    seen += 1
                    progress(seen, total)

                with open(yaml_path, encoding="utf-8") as f:
                    try:
                        data = yaml.load(f, Loader=_YAML_LOADER)
                    except yaml.YAMLError as exc:
                        self.stderr.write(self.style.ERROR(f"Invalid YAML in {yaml_path}: {exc}"))
                        continue

                if not data:
                    self.stderr.write(self.style.WARNING(f"Skipping empty scenario: {yaml_path}"))
                    continue

                check_path = os.path.join(tech_path, scenario_dir, "check.sh")
                validation_script = ""
                if os.path.isfile(check_path):
                    with open(check_path, encoding="utf-8") as f:
                        validation_script = f.read()

                service_path = os.path.join(tech_path, scenario_dir, "service.sh")
                cloud_setup = ""
                if os.path.isfile(service_path):
                    with open(service_path, encoding="utf-8") as f:
                        cloud_setup = f.read()

                lab_mode = data.get("lab_mode", "docker")
                infra = data.get("infrastructure_type", "docker")
                if lab_mode == "simulation":
                    infra = "docker"  # valid choice; runtime uses lab_mode

                sim_type = data.get("simulation_type", "generic")
                from apps.labs.provisioner.simulation.sim_types import infer_sim_type
                sim_type = infer_sim_type(
                    sim_type,
                    slug=data.get("slug", scenario_dir),
                    technology=getattr(technology, "slug", "") or tech_dir,
                )

                slug = data.get("slug", scenario_dir)
                seeded.append({"slug": slug, "technology": technology.slug, "title": data.get("title", ""),
                               "family": data.get("graded_family", ""), "description": data.get("description", "")})
                lab_steps.add_to(data)  # the change step, for labs whose fix goes through change control
                consoles = data.get("consoles") or data.get("lab_consoles") or []
                if not isinstance(consoles, list):
                    consoles = []
                lab_servers = data.get("lab_servers") or []
                if not isinstance(lab_servers, list):
                    lab_servers = []
                # Only authored steps are stored (see Scenario.guided_mode); template steps are ignored.
                guided_mode = catalog_rules.guided_mode(data)
                if merge_only and Scenario.objects.filter(slug=slug).exists():
                    Scenario.objects.filter(slug=slug).update(
                        authored_title=data.get("title", ""),
                        lab_mode=lab_mode,
                        simulation_type=sim_type,
                        infrastructure_type=infra,
                        consoles=consoles,
                        lab_servers=lab_servers,
                        guided_mode=guided_mode,
                        vmware_link=data.get("vmware_link", False),
                        datacenter_link=data.get("datacenter_link", False),
                        coding_mode=data.get("coding_mode", False),
                    )
                    self.stdout.write(f"  Synced lab metadata: {slug} ({lab_mode}/{sim_type})")
                    continue

                scenario, created = Scenario.objects.update_or_create(
                    slug=slug,
                    defaults={
                        "title": data["title"],
                        "authored_title": data["title"],
                        # A tagline column: PostgreSQL rejects an over-long summary that SQLite would store.
                        "subtitle": Truncator(data.get("subtitle", "") or data.get("summary", "") or "").chars(
                            Scenario._meta.get_field("subtitle").max_length),
                        "technology": technology,
                        "category": data.get("category", "General"),
                        "difficulty": catalog_rules.difficulty(data),
                        "description": data.get("description", ""),
                        "objectives": catalog_rules.objectives(data),
                        "initial_state": data.get("initial_state", ""),
                        "solution_explanation": data.get("solution_explanation", "") or "",
                        "validation_script": validation_script,
                        "docker_image": f"fixitlab/scenario-{data.get('slug', scenario_dir)}:latest",
                        "time_limit": data.get("time_limit", 600),
                        "max_score": data.get("max_score", 100),
                        # Honour the YAML: a lab with no gradeable objective is
                        # shipped is_active: false so it cannot be started or award
                        # XP until it has real content (audit §G1).
                        "is_active": data.get("is_active", True),
                        # A retired lab (its grader tests the wrong thing) ships as an unscored practice lab.
                        # `practice: false` in the YAML hides one completely.
                        "is_practice": not data.get("is_active", True)
                        and bool(data.get("practice", data.get("retired_reason"))),
                        "is_free": data.get("is_free", False),
                        "infrastructure_type": infra,
                        "docker_privileged": data.get("docker_privileged", False),
                        "cloud_setup_script": data.get("cloud_setup_script", cloud_setup),
                        "cloud_image": data.get("cloud_image", "ubuntu-22-04-x64"),
                        "jira_priority": data.get("jira_priority", "Medium"),
                        "jira_issue_template": data.get("jira_issue_template", ""),
                        "blocked_commands": data.get("blocked_commands", []),
                        "lab_mode": lab_mode,
                        "simulation_type": sim_type,
                        "scenario_type": data.get("scenario_type", "fix"),
                        "requires_companion_hosts": data.get("requires_companion_hosts", False),
                        "dual_terminal": data.get("dual_terminal", False),
                        "coding_mode": data.get("coding_mode", False),
                        "coding_spec": data.get("coding_spec", {}) or {},
                        "cross_technology": data.get("cross_technology", False),
                        "vmware_link": data.get("vmware_link", False),
                        "datacenter_link": data.get("datacenter_link", False),
                        "consoles": consoles,
                        "lab_servers": lab_servers,
                        "guided_mode": guided_mode,
                        "certification_only": data.get("certification_only", False),
                        # Tutorial course_slug (audit §C1). Map dangling
                        # *-fundamentals refs to real zero-hero courses.
                        "linked_tutorial": resolve_linked_tutorial(
                            data.get("linked_tutorial", "")
                        ),
                        # ITSM (ServiceNow-style) ticket flow.
                        "itsm_enabled": data.get("itsm_enabled", False),
                        "itsm_ticket_type": data.get("itsm_ticket_type", "incident"),
                        "itsm_config": data.get("itsm_config", {}) or {},
                    },
                )

                # A lab that now has fewer hints must not keep the old extra ones after an update.
                Hint.objects.filter(scenario=scenario).exclude(
                    order__in=[h["order"] for h in data.get("hints", [])]).delete()
                for hint_data in data.get("hints", []):
                    Hint.objects.update_or_create(
                        scenario=scenario,
                        order=hint_data["order"],
                        defaults={
                            "content": hint_data["content"],
                            "penalty": hint_data.get("cost", 10),
                        },
                    )

                action = "Created" if created else "Updated"
                self.stdout.write(f"  {action}: {data['title']} [{technology.name}] ({lab_mode}/{sim_type})")
                count += 1

        self._number_practice_sets()
        self._title_and_recommend(seeded)
        self.stdout.write(self.style.SUCCESS(f"\nSeeded {count} scenarios successfully."))
        try:
            from apps.question_bank.cache_utils import invalidate_technologies_cache
            invalidate_technologies_cache()
        except Exception:
            pass
