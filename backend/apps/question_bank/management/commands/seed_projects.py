"""
Management command: seed_projects
Seeds starter end-to-end projects (2-tier Nginx, 3-tier architecture) for DevOps technologies.
Usage: python manage.py seed_projects
"""
from django.core.management.base import BaseCommand
from apps.question_bank.models import Technology, Project, ProjectStage, ProjectTask, Scenario
from apps.question_bank.retired_scenario_map import replacement_for


PROJECTS = [
    {
        "technology_slug": "linux",
        "title": "Deploy 2-Tier Nginx Web Application",
        "slug": "linux-2tier-nginx",
        "architecture_type": "2tier",
        "description": (
            "Build a production-ready 2-tier architecture with Nginx as the reverse proxy (tier 1) "
            "and a backend application server (tier 2). Follow each Jira ticket to configure, deploy, "
            "and secure the stack on a RHEL server."
        ),
        "objectives": [
            "Install and configure Nginx as a reverse proxy",
            "Deploy and run the backend application on port 8080",
            "Configure SSL/TLS with a self-signed certificate",
            "Set up firewall rules and test end-to-end connectivity",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "NGINX-1",
                "title": "Install and start Nginx",
                "description": "Install the nginx package and ensure the service is running and enabled on boot.",
                "acceptance_criteria": "nginx is installed, running (`systemctl status nginx`), and enabled at boot.",
                "hint": "Use `dnf install nginx` then `systemctl enable --now nginx`. Verify with `curl localhost`.",
                "order": 1,
            },
            {
                "jira_key": "NGINX-2",
                "title": "Deploy backend application on port 8080",
                "description": (
                    "A simple Python Flask app is available at /opt/app/app.py. "
                    "Run it as a systemd service listening on port 8080."
                ),
                "acceptance_criteria": "`curl localhost:8080/health` returns HTTP 200 OK.",
                "hint": "Create /etc/systemd/system/webapp.service, enable and start it. Use `ss -tlnp` to verify port 8080.",
                "order": 2,
            },
            {
                "jira_key": "NGINX-3",
                "title": "Configure Nginx reverse proxy",
                "description": (
                    "Create an Nginx server block that proxies requests from port 80 to the backend on port 8080. "
                    "Place the config in /etc/nginx/conf.d/webapp.conf."
                ),
                "acceptance_criteria": "`curl localhost/health` proxies through Nginx to the backend.",
                "hint": "Use `proxy_pass http://127.0.0.1:8080;` inside a `location /` block. Test with `nginx -t` before reloading.",
                "order": 3,
            },
            {
                "jira_key": "NGINX-4",
                "title": "Configure firewall rules",
                "description": "Open HTTP (80) and HTTPS (443) ports in firewalld. Close port 8080 from external access.",
                "acceptance_criteria": "Ports 80 and 443 open; port 8080 not accessible externally. `firewall-cmd --list-all` shows correct rules.",
                "hint": "Use `firewall-cmd --permanent --add-service=http && firewall-cmd --reload`. For 8080: add a rich rule to block external access.",
                "order": 4,
            },
            {
                "jira_key": "NGINX-5",
                "title": "Enable SSL with self-signed certificate",
                "description": (
                    "Generate a self-signed certificate and configure Nginx to serve HTTPS on port 443. "
                    "Redirect HTTP traffic to HTTPS."
                ),
                "acceptance_criteria": "`curl -k https://localhost/health` returns 200. HTTP redirects to HTTPS.",
                "hint": "Use `openssl req -x509 -newkey rsa:4096 -keyout /etc/nginx/ssl/key.pem -out /etc/nginx/ssl/cert.pem -days 365 -nodes`. Update nginx.conf with ssl_certificate paths.",
                "order": 5,
            },
        ],
    },
    {
        "technology_slug": "linux",
        "title": "Build 3-Tier Architecture: LB + App + Database",
        "slug": "linux-3tier-lb-app-db",
        "architecture_type": "3tier",
        "description": (
            "Implement a full 3-tier architecture: Nginx load balancer (tier 1), two application server instances (tier 2), "
            "and a PostgreSQL database (tier 3). Follow Jira tickets to wire up each layer and verify end-to-end traffic flow."
        ),
        "objectives": [
            "Configure Nginx as an upstream load balancer across two app instances",
            "Deploy two app server instances with connection to a shared database",
            "Set up PostgreSQL, create a database, and configure remote access",
            "Implement health checks and verify traffic distribution",
        ],
        "difficulty": "advanced",
        "estimated_hours": 6,
        "order": 2,
        "tasks": [
            {
                "jira_key": "3TIER-1",
                "title": "Install and configure PostgreSQL",
                "description": (
                    "Install PostgreSQL 15, create a database called `appdb`, and a user `appuser` "
                    "with password `apppass`. Allow connections from localhost."
                ),
                "acceptance_criteria": "`psql -U appuser -d appdb -c 'SELECT 1'` succeeds.",
                "hint": "Use `dnf install postgresql-server`, then `postgresql-setup --initdb`, start the service. Use `psql -U postgres` to create DB and user.",
                "order": 1,
            },
            {
                "jira_key": "3TIER-2",
                "title": "Deploy App Instance 1 (port 8081)",
                "description": "Run the first application server instance on port 8081, connected to the PostgreSQL database.",
                "acceptance_criteria": "`curl localhost:8081/health` returns 200 with `{\"db\": \"connected\"}`.",
                "hint": "Set DB_HOST=localhost, DB_PORT=5432, PORT=8081 in the systemd unit's Environment block.",
                "order": 2,
            },
            {
                "jira_key": "3TIER-3",
                "title": "Deploy App Instance 2 (port 8082)",
                "description": "Run the second application server instance on port 8082 with the same database connection.",
                "acceptance_criteria": "`curl localhost:8082/health` returns 200 with `{\"db\": \"connected\"}`.",
                "hint": "Copy the systemd unit for instance 1, change PORT to 8082, and reload daemon.",
                "order": 3,
            },
            {
                "jira_key": "3TIER-4",
                "title": "Configure Nginx upstream load balancer",
                "description": (
                    "Create an Nginx upstream block that round-robins between the two app instances on ports 8081 and 8082. "
                    "Expose the load balancer on port 80."
                ),
                "acceptance_criteria": "Repeated `curl localhost/health` alternates responses between instance 1 and instance 2.",
                "hint": "Use `upstream app_servers { server 127.0.0.1:8081; server 127.0.0.1:8082; }` and `proxy_pass http://app_servers;` in the server block.",
                "order": 4,
            },
            {
                "jira_key": "3TIER-5",
                "title": "Add health check endpoint and monitoring",
                "description": (
                    "Configure Nginx to remove unhealthy backends automatically. "
                    "Add `max_fails=3 fail_timeout=30s` to each upstream server directive and verify failover."
                ),
                "acceptance_criteria": "When one app instance is stopped, all traffic routes to the remaining instance without error.",
                "hint": "Update upstream block: `server 127.0.0.1:8081 max_fails=3 fail_timeout=30s;`. Then stop instance 1 and verify with `curl localhost/health`.",
                "order": 5,
            },
            {
                "jira_key": "3TIER-6",
                "title": "Validate end-to-end data flow",
                "description": (
                    "POST data through the load balancer, verify it is stored in PostgreSQL, "
                    "and can be retrieved via GET. Demonstrate the full 3-tier data path."
                ),
                "acceptance_criteria": "`curl -X POST localhost/data` stores a record; `curl localhost/data` returns it from the database.",
                "hint": "Use `psql -U appuser -d appdb -c 'SELECT * FROM requests;'` to verify storage. Check app logs if the POST fails.",
                "order": 6,
            },
        ],
    },
    {
        "technology_slug": "docker",
        "title": "Containerised 2-Tier Stack with Docker Compose",
        "slug": "docker-2tier-compose",
        "architecture_type": "2tier",
        "description": (
            "Use Docker Compose to build and run a 2-tier stack: an Nginx container serving static files "
            "and proxying to a backend API container. Follow Jira tickets to write Dockerfiles, compose file, "
            "networking, and volume mounts."
        ),
        "objectives": [
            "Write a Dockerfile for the backend API",
            "Configure Nginx container with a custom config",
            "Wire both services in docker-compose.yml with bridge networking",
            "Add volume mounts for config and data persistence",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 1,
        "tasks": [
            {
                "jira_key": "DCK-1",
                "title": "Write Dockerfile for the backend API",
                "description": "Create /opt/project/backend/Dockerfile that builds the Python Flask app, exposes port 5000.",
                "acceptance_criteria": "`docker build -t myapp-backend .` succeeds and `docker run myapp-backend` serves on port 5000.",
                "hint": "Base image: `python:3.11-slim`. Copy requirements.txt, run pip install, copy app code, EXPOSE 5000, CMD [\"python\", \"app.py\"].",
                "order": 1,
            },
            {
                "jira_key": "DCK-2",
                "title": "Configure Nginx as reverse proxy container",
                "description": "Create /opt/project/nginx/nginx.conf that proxies / to the backend service (hostname: backend, port: 5000).",
                "acceptance_criteria": "`nginx -t` passes inside the container; proxy_pass points to http://backend:5000.",
                "hint": "Use the `nginx:alpine` base image. Mount your custom nginx.conf to /etc/nginx/conf.d/default.conf.",
                "order": 2,
            },
            {
                "jira_key": "DCK-3",
                "title": "Create docker-compose.yml",
                "description": (
                    "Write a docker-compose.yml with two services: `backend` (built from ./backend) "
                    "and `nginx` (image: nginx:alpine, depends_on: backend). Use a custom bridge network."
                ),
                "acceptance_criteria": "`docker compose up -d` starts both containers. `docker compose ps` shows both healthy.",
                "hint": "Define a `networks: app-net: driver: bridge` section and add `networks: [app-net]` to each service.",
                "order": 3,
            },
            {
                "jira_key": "DCK-4",
                "title": "Add volume for persistent data",
                "description": "Mount a named Docker volume to /data inside the backend container for SQLite persistence.",
                "acceptance_criteria": "After `docker compose down && docker compose up -d`, data created previously is still accessible.",
                "hint": "Add `volumes: - app-data:/data` to the backend service and declare `volumes: app-data:` at the top level.",
                "order": 4,
            },
            {
                "jira_key": "DCK-5",
                "title": "Test end-to-end and verify logs",
                "description": "Curl through Nginx, verify the response comes from the backend. Check docker logs for both containers.",
                "acceptance_criteria": "`curl localhost:80/health` returns 200 proxied from backend. No ERROR lines in `docker compose logs`.",
                "hint": "Use `docker compose logs backend` and `docker compose logs nginx` to debug routing issues.",
                "order": 5,
            },
        ],
    },
    {
        "technology_slug": "kubernetes",
        "title": "Deploy Full App Stack on Kubernetes",
        "slug": "k8s-full-stack-deploy",
        "architecture_type": "3tier",
        "description": (
            "Deploy a complete application stack on Kubernetes: Deployment, Service, ConfigMap, PersistentVolumeClaim, "
            "and an Ingress rule. Each Jira ticket covers one Kubernetes object — follow them in order "
            "to build a production-grade deployment."
        ),
        "objectives": [
            "Create Deployment with resource limits and readiness probe",
            "Expose via ClusterIP Service and Ingress",
            "Mount config via ConfigMap and secrets via Secret",
            "Attach persistent storage with PVC",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 1,
        "tasks": [
            {
                "jira_key": "K8S-1",
                "title": "Create Namespace and ConfigMap",
                "description": "Create a namespace `myapp` and a ConfigMap `app-config` with APP_ENV=production and LOG_LEVEL=info.",
                "acceptance_criteria": "`kubectl get configmap app-config -n myapp -o yaml` shows both keys.",
                "hint": "Use `kubectl create namespace myapp` then write a ConfigMap YAML with `data:` section and apply with kubectl.",
                "order": 1,
            },
            {
                "jira_key": "K8S-2",
                "title": "Create Secret for DB credentials",
                "description": "Create a Secret `db-secret` in namespace `myapp` with keys DB_USER and DB_PASS.",
                "acceptance_criteria": "`kubectl get secret db-secret -n myapp` shows the secret exists (values base64-encoded).",
                "hint": "Use `kubectl create secret generic db-secret --from-literal=DB_USER=admin --from-literal=DB_PASS=secret -n myapp`.",
                "order": 2,
            },
            {
                "jira_key": "K8S-3",
                "title": "Create Deployment with resource limits",
                "description": (
                    "Deploy the app with 2 replicas, CPU limit 200m, memory limit 256Mi. "
                    "Mount the ConfigMap as environment variables and the Secret as env vars."
                ),
                "acceptance_criteria": "`kubectl get deploy -n myapp` shows 2/2 ready replicas.",
                "hint": "Use `envFrom: - configMapRef: name: app-config` and `- secretRef: name: db-secret` in the container spec.",
                "order": 3,
            },
            {
                "jira_key": "K8S-4",
                "title": "Create PersistentVolumeClaim",
                "description": "Create a 1Gi PVC named `app-storage` in namespace `myapp` and mount it at /data in the pod.",
                "acceptance_criteria": "`kubectl get pvc -n myapp` shows app-storage Bound. Data written to /data persists after pod restart.",
                "hint": "Add `volumes: - name: storage persistentVolumeClaim: claimName: app-storage` and a volumeMount to the container.",
                "order": 4,
            },
            {
                "jira_key": "K8S-5",
                "title": "Create Service and Ingress",
                "description": "Expose the Deployment with a ClusterIP Service on port 80, then add an Ingress rule for host `myapp.local`.",
                "acceptance_criteria": "`kubectl describe ingress -n myapp` shows the host and backend. `curl -H 'Host: myapp.local' <ingress-ip>` returns 200.",
                "hint": "Service targetPort should match the container's containerPort. Ingress class annotation: `kubernetes.io/ingress.class: nginx`.",
                "order": 5,
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # LINUX ADMINISTRATION (slug: linux) — 2 starters above + 4 below = 6 total
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "linux",
        "title": "Linux Fundamentals: First Server from Zero",
        "slug": "linux-fundamentals-first-server",
        "architecture_type": "custom",
        "description": (
            "Your very first Linux server. Start from a bare shell and learn the foundational skills every "
            "sysadmin needs: navigating the filesystem, managing packages, creating users, editing files, "
            "and reading logs. This is the zero-to-one project that every other Linux project builds on."
        ),
        "objectives": [
            "Navigate the filesystem and manage files confidently from the CLI",
            "Install, update, and remove software with the package manager",
            "Create and manage users, groups, and sudo access",
            "Inspect processes, services, and system logs to diagnose problems",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 0,
        "tasks": [
            {
                "jira_key": "LXF-1",
                "title": "Explore the filesystem and find your bearings",
                "description": (
                    "Identify the OS version, the current user, the hostname, and where you are in the "
                    "filesystem. Create a working directory /opt/lab and a few files inside it."
                ),
                "acceptance_criteria": "/opt/lab exists, contains at least one file, and you can state the OS version and hostname.",
                "hint": "Use `cat /etc/os-release`, `whoami`, `hostname`, `pwd`. Make dirs with `mkdir -p /opt/lab` and files with `touch`.",
                "order": 1,
            },
            {
                "jira_key": "LXF-2",
                "title": "Install and remove packages",
                "description": "Install the `tree` and `vim` packages, confirm they work, then practice removing and reinstalling `tree`.",
                "acceptance_criteria": "`tree --version` and `vim --version` succeed; you can articulate how to remove a package.",
                "hint": "On RHEL/Fedora use `dnf install -y tree vim`; remove with `dnf remove -y tree`. On Debian/Ubuntu it is `apt install`.",
                "order": 2,
            },
            {
                "jira_key": "LXF-3",
                "title": "Create a user, group, and grant sudo",
                "description": (
                    "Create a user `deploy` in a new group `webteam`, set a password, and grant the user "
                    "passwordless sudo for system administration."
                ),
                "acceptance_criteria": "`id deploy` shows membership in webteam; `sudo -l -U deploy` shows sudo rights.",
                "hint": "Use `groupadd webteam`, `useradd -m -G webteam deploy`, `passwd deploy`. Add a file in /etc/sudoers.d/ with `deploy ALL=(ALL) NOPASSWD:ALL` and `chmod 440` it.",
                "order": 3,
            },
            {
                "jira_key": "LXF-4",
                "title": "Master file permissions and ownership",
                "description": (
                    "Create /opt/lab/shared owned by deploy:webteam where group members can read/write but "
                    "others cannot. Set the setgid bit so new files inherit the group."
                ),
                "acceptance_criteria": "`ls -ld /opt/lab/shared` shows `drwxrws---` and owner deploy:webteam.",
                "hint": "Use `chown deploy:webteam`, `chmod 2770`. The leading 2 is the setgid bit. Verify by creating a file as another webteam member.",
                "order": 4,
                "depends_on": "LXF-3",
            },
            {
                "jira_key": "LXF-5",
                "title": "Inspect processes and a running service",
                "description": "Identify the top CPU and memory consumers, then start, stop, and check the status of the `sshd` service.",
                "acceptance_criteria": "You can show the top processes and demonstrate `systemctl status sshd` plus a restart.",
                "hint": "Use `ps aux --sort=-%cpu | head`, `top`, and `systemctl status sshd`. Restart with `systemctl restart sshd`.",
                "order": 5,
            },
            {
                "jira_key": "LXF-6",
                "title": "Read logs and capture system facts",
                "description": (
                    "Find the last 50 lines of the system journal, filter for sshd messages, and write a "
                    "/opt/lab/sysreport.txt summarising uptime, disk usage, and memory."
                ),
                "acceptance_criteria": "/opt/lab/sysreport.txt contains uptime, `df -h` output, and `free -h` output.",
                "hint": "Use `journalctl -n 50`, `journalctl -u sshd`. Redirect commands with `{ uptime; df -h; free -h; } > /opt/lab/sysreport.txt`.",
                "order": 6,
            },
        ],
    },
    {
        "technology_slug": "linux",
        "title": "Storage Engineering: LVM, Filesystems & Quotas",
        "slug": "linux-lvm-storage-build",
        "architecture_type": "custom",
        "description": (
            "Build a flexible storage layer the way production servers do it. Partition disks, assemble them "
            "into LVM volume groups, carve out logical volumes, grow them online, add swap, and enforce "
            "quotas. By the end you can resize storage without downtime."
        ),
        "objectives": [
            "Partition raw disks and prepare them as physical volumes",
            "Build volume groups and logical volumes with LVM",
            "Create, mount, and persist XFS/ext4 filesystems via /etc/fstab",
            "Grow a logical volume and filesystem online, and configure swap",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "LVM-1",
                "title": "Inspect available block devices",
                "description": "Two spare disks (/dev/sdb, /dev/sdc) are attached. Identify them and confirm they are unused.",
                "acceptance_criteria": "`lsblk` shows sdb and sdc with no partitions or filesystems.",
                "hint": "Use `lsblk`, `fdisk -l`, and `blkid`. Unused disks show no FSTYPE in `lsblk -f`.",
                "order": 1,
            },
            {
                "jira_key": "LVM-2",
                "title": "Create physical volumes and a volume group",
                "description": "Initialise /dev/sdb and /dev/sdc as LVM physical volumes and combine them into a volume group named `vg_data`.",
                "acceptance_criteria": "`vgdisplay vg_data` shows a VG spanning both PVs.",
                "hint": "Use `pvcreate /dev/sdb /dev/sdc`, then `vgcreate vg_data /dev/sdb /dev/sdc`. Verify with `pvs` and `vgs`.",
                "order": 2,
                "depends_on": "LVM-1",
            },
            {
                "jira_key": "LVM-3",
                "title": "Create a logical volume and XFS filesystem",
                "description": "Carve a 2G logical volume `lv_app` from vg_data and format it with XFS.",
                "acceptance_criteria": "`lvs` shows lv_app at 2G; `blkid` reports xfs on /dev/vg_data/lv_app.",
                "hint": "Use `lvcreate -L 2G -n lv_app vg_data`, then `mkfs.xfs /dev/vg_data/lv_app`.",
                "order": 3,
                "depends_on": "LVM-2",
            },
            {
                "jira_key": "LVM-4",
                "title": "Mount persistently via /etc/fstab",
                "description": "Mount lv_app at /srv/app and make the mount survive reboots using the filesystem UUID.",
                "acceptance_criteria": "`mount | grep /srv/app` shows it mounted; `mount -a` succeeds with the fstab entry.",
                "hint": "Get the UUID with `blkid`, add `UUID=... /srv/app xfs defaults 0 0` to /etc/fstab, then `mkdir -p /srv/app && mount -a`.",
                "order": 4,
                "depends_on": "LVM-3",
            },
            {
                "jira_key": "LVM-5",
                "title": "Grow the volume and filesystem online",
                "description": "Extend lv_app by 1G and grow the XFS filesystem without unmounting it.",
                "acceptance_criteria": "`df -h /srv/app` shows ~3G available with the volume still mounted.",
                "hint": "Use `lvextend -L +1G /dev/vg_data/lv_app`, then `xfs_growfs /srv/app`. XFS can only grow, not shrink.",
                "order": 5,
                "depends_on": "LVM-4",
            },
            {
                "jira_key": "LVM-6",
                "title": "Add an LVM-backed swap volume",
                "description": "Create a 512M logical volume `lv_swap`, format it as swap, enable it, and persist it in fstab.",
                "acceptance_criteria": "`swapon --show` lists the new swap device; it is referenced in /etc/fstab.",
                "hint": "Use `lvcreate -L 512M -n lv_swap vg_data`, `mkswap /dev/vg_data/lv_swap`, `swapon /dev/vg_data/lv_swap`, then add a `swap swap defaults 0 0` fstab line.",
                "order": 6,
                "depends_on": "LVM-2",
            },
            {
                "jira_key": "LVM-7",
                "title": "Take and restore an LVM snapshot",
                "description": "Create a snapshot of lv_app, modify data, then restore from the snapshot to prove point-in-time recovery.",
                "acceptance_criteria": "A snapshot LV exists; after a merge/restore the original data is back.",
                "hint": "Use `lvcreate -L 256M -s -n lv_app_snap /dev/vg_data/lv_app`. Restore with `lvconvert --merge /dev/vg_data/lv_app_snap` (takes effect on next mount).",
                "order": 7,
                "depends_on": "LVM-3",
            },
        ],
    },
    {
        "technology_slug": "linux",
        "title": "Storage Lifecycle: From Bare Disk to Snapshot Backup",
        "slug": "linux-storage-disk-to-snapshot",
        "architecture_type": "custom",
        "description": (
            "A spare disk has been attached to a busy database host that is running out of room on /data. "
            "Work the ticket queue end to end: bring the new disk online, partition it with fdisk, build the "
            "LVM stack, lay down a filesystem and mount it persistently, grow it online when it fills again, "
            "and finally protect the data with an LVM snapshot and a verified backup/restore. This is the "
            "exact zero-to-hero arc an SRE follows to provision and safeguard production storage."
        ),
        "objectives": [
            "Bring a hot-added disk online and partition it with fdisk",
            "Assemble the partition into an LVM volume group and logical volume",
            "Create, mount, and persist a filesystem via /etc/fstab (by UUID)",
            "Grow the volume and filesystem online under pressure",
            "Snapshot the volume and prove a backup/restore works",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 6,
        "tasks": [
            {
                "jira_key": "STOR-1",
                "title": "Bring the new disk online",
                "description": (
                    "Ops hot-added a virtual disk, but lsblk still does not show /dev/sdc. Rescan the SCSI bus "
                    "so the kernel sees the new device, then confirm it is the expected size and unused."
                ),
                "acceptance_criteria": "`lsblk` lists /dev/sdc with no partitions or filesystem; `fdisk -l /dev/sdc` shows the raw disk.",
                "hint": "Trigger a rescan: `echo \"- - -\" > /sys/class/scsi_host/host0/scan` (or `rescan-scsi-bus.sh`). Then verify with `lsblk` and `blkid` — a fresh disk has no FSTYPE.",
                "order": 1,
            },
            {
                "jira_key": "STOR-2",
                "title": "Partition the disk with fdisk",
                "description": (
                    "Create a single primary partition spanning /dev/sdc using fdisk, and set its type so it is "
                    "ready to become an LVM physical volume."
                ),
                "acceptance_criteria": "`lsblk` shows /dev/sdc1 as a partition under /dev/sdc; `fdisk -l /dev/sdc` lists one Linux partition.",
                "hint": "Run `fdisk /dev/sdc`: press n (new), p (primary), accept default first/last sectors for the whole disk, optionally t and 8e (Linux LVM), then w to write. `partprobe /dev/sdc` if the kernel needs a nudge.",
                "order": 2,
                "depends_on": "STOR-1",
            },
            {
                "jira_key": "STOR-3",
                "title": "Build the LVM physical volume and volume group",
                "description": (
                    "Initialise the new partition as an LVM physical volume and create a volume group named "
                    "vgdata on it so logical volumes can be carved out."
                ),
                "acceptance_criteria": "`pvs` shows /dev/sdc1 belonging to vgdata; `vgs` lists vgdata with the partition's capacity.",
                "hint": "Use `pvcreate /dev/sdc1`, then `vgcreate vgdata /dev/sdc1`. Confirm with `pvs`, `vgs`, and `pvdisplay`.",
                "order": 3,
                "depends_on": "STOR-2",
            },
            {
                "jira_key": "STOR-4",
                "title": "Create a logical volume and filesystem",
                "description": (
                    "Carve a logical volume named lvdata from vgdata (leave some free space in the VG for later "
                    "growth) and format it with XFS."
                ),
                "acceptance_criteria": "`lvs` shows lvdata; `blkid` reports an xfs filesystem on /dev/vgdata/lvdata.",
                "hint": "Use `lvcreate -L 15G -n lvdata vgdata` (not 100%FREE — keep room to grow later), then `mkfs.xfs /dev/vgdata/lvdata`.",
                "order": 4,
                "depends_on": "STOR-3",
            },
            {
                "jira_key": "STOR-5",
                "title": "Mount at /data and persist by UUID in /etc/fstab",
                "description": (
                    "Mount lvdata at /data and make the mount survive reboots. Reference the filesystem by UUID "
                    "(not the device path) so the mount is stable."
                ),
                "acceptance_criteria": "`mount | grep /data` shows it mounted; `/etc/fstab` has a UUID= entry for /data and `mount -a` succeeds.",
                "hint": "Get the UUID with `blkid /dev/vgdata/lvdata`, add `UUID=... /data xfs defaults 0 0` to /etc/fstab, then `mkdir -p /data && mount -a`. Verify with `findmnt /data`.",
                "order": 5,
                "depends_on": "STOR-4",
            },
            {
                "jira_key": "STOR-6",
                "title": "Grow the volume and filesystem online",
                "description": (
                    "/data has filled up again. Extend lvdata into the remaining free space in vgdata and grow "
                    "the XFS filesystem WITHOUT unmounting it."
                ),
                "acceptance_criteria": "`df -h /data` shows the larger size while still mounted; `vgs` shows reduced free space.",
                "hint": "Use `lvextend -l +100%FREE /dev/vgdata/lvdata`, then `xfs_growfs /data`. XFS grows by mountpoint and can only grow, never shrink (for ext4 you would use `resize2fs`).",
                "order": 6,
                "depends_on": "STOR-5",
            },
            {
                "jira_key": "STOR-7",
                "title": "Add a swap volume for memory pressure",
                "description": (
                    "The host is OOM-killing processes. Carve a small logical volume for swap, activate it, and "
                    "persist it so it returns after a reboot."
                ),
                "acceptance_criteria": "`swapon --show` lists the new swap device and it is referenced in /etc/fstab.",
                "hint": "Use `lvcreate -L 1G -n lvswap vgdata` (only if the VG still has room — otherwise shrink your grow in STOR-6), `mkswap /dev/vgdata/lvswap`, `swapon /dev/vgdata/lvswap`, then add `/dev/vgdata/lvswap none swap sw 0 0` to /etc/fstab.",
                "order": 7,
                "depends_on": "STOR-3",
            },
            {
                "jira_key": "STOR-8",
                "title": "Snapshot the volume and verify a backup/restore",
                "description": (
                    "Before a risky migration, protect /data. Take an LVM snapshot of lvdata, simulate a bad "
                    "change, then restore from the snapshot to prove point-in-time recovery works."
                ),
                "acceptance_criteria": "A snapshot LV exists in `lvs`; after a restore/merge the original /data contents are back.",
                "hint": "Create the snapshot with `lvcreate -L 2G -s -n lvdata_snap /dev/vgdata/lvdata`. To restore, unmount /data, `lvconvert --merge /dev/vgdata/lvdata_snap`, then remount (the merge completes on next activation). Always pair snapshots with a real off-host backup.",
                "order": 8,
                "depends_on": "STOR-5",
            },
        ],
    },
    {
        "technology_slug": "linux",
        "title": "Harden a Server to CIS Benchmark",
        "slug": "linux-cis-hardening",
        "architecture_type": "custom",
        "description": (
            "Take a default install and harden it toward the CIS Benchmark. Lock down SSH, enforce password "
            "and account policy, configure the firewall and SELinux, enable auditing, and remove attack "
            "surface. This is the security baseline every production Linux host should meet."
        ),
        "objectives": [
            "Harden SSH and enforce key-based, non-root login",
            "Apply password complexity, lockout, and account policies",
            "Configure firewalld and SELinux in enforcing mode",
            "Enable auditd and verify the system against a baseline",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 4,
        "tasks": [
            {
                "jira_key": "CIS-1",
                "title": "Harden the SSH daemon",
                "description": (
                    "Disable root login and password authentication, restrict to a specific group, and set a "
                    "login banner. Reload sshd safely."
                ),
                "acceptance_criteria": "sshd_config has PermitRootLogin no, PasswordAuthentication no, AllowGroups set; `sshd -t` passes.",
                "hint": "Edit /etc/ssh/sshd_config: `PermitRootLogin no`, `PasswordAuthentication no`, `AllowGroups webteam`. Validate with `sshd -t` BEFORE `systemctl reload sshd` so you don't lock yourself out.",
                "order": 1,
            },
            {
                "jira_key": "CIS-2",
                "title": "Enforce password and lockout policy",
                "description": "Set password minimum length 14 with complexity, max age 90 days, and lock accounts after 5 failed logins.",
                "acceptance_criteria": "pwquality and login.defs reflect the policy; faillock locks after 5 attempts.",
                "hint": "Set minlen/minclass in /etc/security/pwquality.conf, PASS_MAX_DAYS in /etc/login.defs, and configure pam_faillock in the PAM stack (deny=5 unlock_time=900).",
                "order": 2,
            },
            {
                "jira_key": "CIS-3",
                "title": "Lock down the firewall",
                "description": "Set firewalld default zone to drop, allow only SSH and HTTPS, and remove any unused services.",
                "acceptance_criteria": "`firewall-cmd --list-all` shows only ssh and https; default target is DROP.",
                "hint": "Use `firewall-cmd --set-default-zone=drop`, `--permanent --add-service=ssh`, `--permanent --add-service=https`, then `--reload`.",
                "order": 3,
            },
            {
                "jira_key": "CIS-4",
                "title": "Put SELinux in enforcing mode",
                "description": "Ensure SELinux is enforcing with the targeted policy and resolve any denials for your running services.",
                "acceptance_criteria": "`getenforce` returns Enforcing; no unhandled AVC denials in the audit log for core services.",
                "hint": "Set SELINUX=enforcing in /etc/selinux/config, run `setenforce 1`. Investigate denials with `ausearch -m AVC` and `sealert`; fix with proper booleans/contexts, not by disabling SELinux.",
                "order": 4,
            },
            {
                "jira_key": "CIS-5",
                "title": "Reduce attack surface",
                "description": "Disable and mask unused services (e.g. avahi, cups), and ensure no unexpected listening ports remain.",
                "acceptance_criteria": "`ss -tlnp` shows only expected ports; unused services are masked.",
                "hint": "List sockets with `ss -tulnp`. Stop and mask services with `systemctl disable --now <svc>` and `systemctl mask <svc>`.",
                "order": 5,
            },
            {
                "jira_key": "CIS-6",
                "title": "Enable auditing with auditd",
                "description": "Install and enable auditd, add rules to watch /etc/passwd, /etc/shadow, and sudo usage.",
                "acceptance_criteria": "`auditctl -l` lists the watch rules; changes to /etc/passwd generate audit events.",
                "hint": "Install audit, enable auditd, add rules to /etc/audit/rules.d/ like `-w /etc/passwd -p wa -k identity`. Reload with `augenrules --load`.",
                "order": 6,
            },
            {
                "jira_key": "CIS-7",
                "title": "Configure secure mount options and sysctl",
                "description": "Add nodev/nosuid/noexec to /tmp where appropriate and apply kernel hardening sysctls (e.g. disable IP redirects).",
                "acceptance_criteria": "/tmp mount shows hardened options; `sysctl` reflects the hardening values.",
                "hint": "Edit fstab mount options for /tmp. Add sysctl entries in /etc/sysctl.d/99-hardening.conf (e.g. `net.ipv4.conf.all.accept_redirects=0`) and apply with `sysctl --system`.",
                "order": 7,
            },
            {
                "jira_key": "CIS-8",
                "title": "Verify against the baseline",
                "description": "Run a final review confirming each control is in place and document any accepted exceptions.",
                "acceptance_criteria": "A checklist confirms SSH, PAM, firewall, SELinux, auditd, and sysctl controls are all enforced.",
                "hint": "Re-run each verification command from the prior tickets. Optionally use `oscap` with an SCAP profile for an automated scan.",
                "order": 8,
            },
        ],
    },
    {
        "technology_slug": "linux",
        "title": "Production Monitoring, Backup & Disaster Recovery",
        "slug": "linux-monitoring-backup-dr",
        "architecture_type": "custom",
        "description": (
            "Make a server operable and recoverable. Stand up node-level metrics and log rotation, automate "
            "encrypted backups with cron and systemd timers, test a full restore, and write a runbook so the "
            "service can be rebuilt after a disaster. This is the SRE capstone for Linux."
        ),
        "objectives": [
            "Collect system metrics and rotate logs sustainably",
            "Automate scheduled, verified backups with systemd timers",
            "Encrypt backups and ship them off-host",
            "Perform and document a full disaster-recovery restore",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "DR-1",
                "title": "Install node metrics collection",
                "description": "Deploy node_exporter (or collectd) as a systemd service exposing host metrics on port 9100.",
                "acceptance_criteria": "`curl localhost:9100/metrics` returns Prometheus-format metrics; the service is enabled at boot.",
                "hint": "Create a dedicated system user, drop the binary in /usr/local/bin, write a systemd unit, and `systemctl enable --now node_exporter`.",
                "order": 1,
            },
            {
                "jira_key": "DR-2",
                "title": "Configure log rotation",
                "description": "Add a logrotate policy for /var/log/app/*.log: daily rotation, 14 days retention, compression.",
                "acceptance_criteria": "`logrotate -d /etc/logrotate.d/app` shows the rotation would run with the right settings.",
                "hint": "Create /etc/logrotate.d/app with `daily`, `rotate 14`, `compress`, `missingok`, `notifempty`. Test with `logrotate -d` (debug, no changes).",
                "order": 2,
            },
            {
                "jira_key": "DR-3",
                "title": "Write a backup script",
                "description": "Create /usr/local/bin/backup.sh that tars /srv/app and the app database into a timestamped archive in /backups.",
                "acceptance_criteria": "Running the script produces /backups/app-YYYYMMDD-HHMMSS.tar.gz containing the data.",
                "hint": "Use `tar czf /backups/app-$(date +%F-%H%M%S).tar.gz /srv/app`. For the DB use `pg_dump`/`mysqldump` first. `set -euo pipefail` for safety.",
                "order": 3,
            },
            {
                "jira_key": "DR-4",
                "title": "Schedule backups with a systemd timer",
                "description": "Create a systemd service + timer that runs backup.sh nightly at 02:00 instead of using crontab.",
                "acceptance_criteria": "`systemctl list-timers` shows the backup timer scheduled for 02:00 daily.",
                "hint": "Write backup.service (Type=oneshot, ExecStart=backup.sh) and backup.timer (OnCalendar=*-*-* 02:00:00). Enable with `systemctl enable --now backup.timer`.",
                "order": 4,
                "depends_on": "DR-3",
            },
            {
                "jira_key": "DR-5",
                "title": "Encrypt and ship backups off-host",
                "description": "Encrypt each archive with GPG (or openssl) and copy it to a remote host with rsync over SSH.",
                "acceptance_criteria": "Backups arrive encrypted on the remote host; they cannot be read without the key.",
                "hint": "Pipe tar through `gpg --symmetric --cipher-algo AES256`, then `rsync -e ssh /backups/ user@remote:/backups/`. Store the passphrase securely, not in the script.",
                "order": 5,
                "depends_on": "DR-3",
            },
            {
                "jira_key": "DR-6",
                "title": "Verify backup integrity",
                "description": "Add a verification step that lists the archive contents and checks a SHA256 checksum after transfer.",
                "acceptance_criteria": "The pipeline records a checksum and a successful `tar -tzf` listing for each backup.",
                "hint": "Use `sha256sum` on both ends and compare. `tar -tzf archive.tar.gz` lists contents without extracting.",
                "order": 6,
                "depends_on": "DR-5",
            },
            {
                "jira_key": "DR-7",
                "title": "Perform a full restore drill",
                "description": "Simulate data loss by wiping /srv/app, then restore it entirely from the latest backup and bring the service back.",
                "acceptance_criteria": "After restore, the application serves the original data and passes its health check.",
                "hint": "Decrypt, `tar xzf` into place, restore the DB dump, fix ownership/SELinux contexts (`restorecon -R`), then restart the service.",
                "order": 7,
                "depends_on": "DR-6",
            },
            {
                "jira_key": "DR-8",
                "title": "Write the DR runbook",
                "description": "Document the recovery procedure end-to-end so any engineer can rebuild the service from backups.",
                "acceptance_criteria": "/srv/app/RUNBOOK.md lists prerequisites, restore steps, verification, and rollback in order.",
                "hint": "Capture exact commands, RTO/RPO targets, where keys live, and who to escalate to. A runbook is only good if it has been tested (you just did).",
                "order": 8,
                "depends_on": "DR-7",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # DOCKER & CONTAINERS (slug: docker) — 1 starter above + 4 below = 5 total
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "docker",
        "title": "Docker Fundamentals: Images, Containers & Volumes",
        "slug": "docker-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Learn containers from first principles. Run and inspect containers, build your own image with a "
            "Dockerfile, manage data with volumes, and connect containers over a user-defined network. The "
            "foundation for every Docker project that follows."
        ),
        "objectives": [
            "Run, inspect, and manage container lifecycle",
            "Write a Dockerfile and build a custom image",
            "Persist data with volumes and bind mounts",
            "Connect containers over a user-defined bridge network",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 0,
        "tasks": [
            {
                "jira_key": "DF-1",
                "title": "Run and inspect your first container",
                "description": "Run an nginx container in the background, map port 8080, then inspect its logs, IP, and resource usage.",
                "acceptance_criteria": "`curl localhost:8080` returns the nginx page; you can show the container's logs and details.",
                "hint": "Use `docker run -d -p 8080:80 --name web nginx`, then `docker logs web`, `docker inspect web`, `docker stats --no-stream`.",
                "order": 1,
            },
            {
                "jira_key": "DF-2",
                "title": "Exec into a container and explore",
                "description": "Open an interactive shell inside the running container, inspect its filesystem and processes, then exit cleanly.",
                "acceptance_criteria": "You can demonstrate running a command inside the container via exec.",
                "hint": "Use `docker exec -it web /bin/sh`. Inside, try `ps`, `ls /etc/nginx`, `cat /etc/os-release`. Containers are isolated processes, not full VMs.",
                "order": 2,
            },
            {
                "jira_key": "DF-3",
                "title": "Build a custom image",
                "description": "Write a Dockerfile that serves a custom index.html via nginx and build it as `myweb:1.0`.",
                "acceptance_criteria": "`docker run -d -p 8081:80 myweb:1.0` serves your custom page.",
                "hint": "FROM nginx:alpine, then `COPY index.html /usr/share/nginx/html/`. Build with `docker build -t myweb:1.0 .`.",
                "order": 3,
            },
            {
                "jira_key": "DF-4",
                "title": "Persist data with a volume",
                "description": "Create a named volume and mount it into a container so data written there survives container removal.",
                "acceptance_criteria": "After `docker rm` and re-run, data in the volume is still present.",
                "hint": "Create with `docker volume create appdata`, mount with `-v appdata:/data`. Inspect with `docker volume inspect appdata`.",
                "order": 4,
            },
            {
                "jira_key": "DF-5",
                "title": "Connect two containers on a network",
                "description": "Create a user-defined bridge network and run two containers that can reach each other by name.",
                "acceptance_criteria": "From container A, `ping B` (or curl) resolves and reaches container B by its name.",
                "hint": "Use `docker network create appnet`, then `docker run --network appnet --name B ...` and `--name A`. DNS resolution by container name works only on user-defined networks, not the default bridge.",
                "order": 5,
            },
            {
                "jira_key": "DF-6",
                "title": "Clean up and audit resources",
                "description": "Stop and remove your containers, then prune dangling images, networks, and volumes safely.",
                "acceptance_criteria": "`docker ps -a`, `docker images`, and `docker volume ls` show only intended resources remain.",
                "hint": "Stop with `docker stop`, remove with `docker rm`. Use `docker system prune` (and `--volumes` carefully). Review with `docker system df`.",
                "order": 6,
            },
        ],
    },
    {
        "technology_slug": "docker",
        "title": "Optimise & Secure Production Docker Images",
        "slug": "docker-image-optimization-security",
        "architecture_type": "custom",
        "description": (
            "Turn a bloated, insecure image into a lean production artifact. Use multi-stage builds, run as a "
            "non-root user, pin dependencies, add health checks, and scan for vulnerabilities. Smaller, safer "
            "images deploy faster and reduce attack surface."
        ),
        "objectives": [
            "Shrink image size with multi-stage builds and slim bases",
            "Run containers as a non-root user with a read-only filesystem",
            "Add HEALTHCHECK and proper signal handling",
            "Scan images for CVEs and pin dependencies",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "DOPT-1",
                "title": "Baseline the existing image size",
                "description": "Build the provided naive Dockerfile and record the image size and layer breakdown.",
                "acceptance_criteria": "You can report the image size and identify the largest layers.",
                "hint": "Build it, then `docker images` for size and `docker history <image>` for layer-by-layer breakdown.",
                "order": 1,
            },
            {
                "jira_key": "DOPT-2",
                "title": "Convert to a multi-stage build",
                "description": "Split the build into a builder stage (compiles/installs deps) and a minimal runtime stage that copies only artifacts.",
                "acceptance_criteria": "The final image is dramatically smaller and contains no build toolchain.",
                "hint": "Use two `FROM` stages. Copy from the builder with `COPY --from=builder /app/dist /app`. Runtime base can be `alpine` or `distroless`.",
                "order": 2,
                "depends_on": "DOPT-1",
            },
            {
                "jira_key": "DOPT-3",
                "title": "Run as a non-root user",
                "description": "Create an unprivileged user in the image and switch to it so the container never runs as root.",
                "acceptance_criteria": "`docker exec <container> whoami` returns a non-root user.",
                "hint": "Add `RUN adduser -D appuser` (alpine) then `USER appuser`. Ensure file ownership lets the app read what it needs.",
                "order": 3,
                "depends_on": "DOPT-2",
            },
            {
                "jira_key": "DOPT-4",
                "title": "Add a HEALTHCHECK and handle signals",
                "description": "Add a HEALTHCHECK instruction and ensure the process responds to SIGTERM for graceful shutdown.",
                "acceptance_criteria": "`docker ps` shows the container as healthy; `docker stop` exits quickly without SIGKILL.",
                "hint": "`HEALTHCHECK --interval=30s CMD wget -qO- localhost:8080/health || exit 1`. Use `exec`-form CMD so the app is PID 1 and gets signals; or use `--init`.",
                "order": 4,
                "depends_on": "DOPT-2",
            },
            {
                "jira_key": "DOPT-5",
                "title": "Pin dependencies and use .dockerignore",
                "description": "Pin base image digests and package versions, and add a .dockerignore to keep build context small.",
                "acceptance_criteria": "The Dockerfile pins versions; .dockerignore excludes node_modules/.git and build context shrinks.",
                "hint": "Pin with `FROM node:20.11.1-alpine@sha256:...`. Create .dockerignore with `.git`, `node_modules`, `*.md`. Reproducible builds need pinned inputs.",
                "order": 5,
            },
            {
                "jira_key": "DOPT-6",
                "title": "Scan the image for vulnerabilities",
                "description": "Run a vulnerability scan, then remediate the highest-severity findings by bumping bases/packages.",
                "acceptance_criteria": "A scan report shows no unaddressed HIGH/CRITICAL CVEs in your control.",
                "hint": "Use `docker scout cves <image>` or `trivy image <image>`. Fix by updating the base tag or patching packages, then re-scan.",
                "order": 6,
                "depends_on": "DOPT-5",
            },
            {
                "jira_key": "DOPT-7",
                "title": "Enforce a read-only runtime",
                "description": "Run the container with a read-only root filesystem and explicit tmpfs/volumes for writable paths.",
                "acceptance_criteria": "`docker run --read-only` works with tmpfs mounts; the app still functions.",
                "hint": "Use `--read-only --tmpfs /tmp` and mount volumes only where writes are truly needed. This blocks tampering with the image at runtime.",
                "order": 7,
                "depends_on": "DOPT-3",
            },
        ],
    },
    {
        "technology_slug": "docker",
        "title": "Microservices Stack with Docker Compose",
        "slug": "docker-microservices-compose",
        "architecture_type": "microservices",
        "description": (
            "Compose a realistic multi-service application: an API, a worker, a Postgres database, a Redis "
            "cache, and a reverse proxy. Wire them with networks, secrets, healthchecks, and dependency "
            "ordering, then scale a service horizontally."
        ),
        "objectives": [
            "Model five interdependent services in one compose file",
            "Use healthchecks and depends_on conditions for safe startup",
            "Isolate tiers with multiple networks and inject secrets",
            "Scale a stateless service and observe load balancing",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "DCM-1",
                "title": "Define the core services",
                "description": "Write a compose file with api, postgres, and redis services using pinned images and environment config.",
                "acceptance_criteria": "`docker compose up -d` starts all three; the API connects to both Postgres and Redis.",
                "hint": "Reference services by name as hostnames (e.g. `postgres:5432`, `redis:6379`). Use `environment:` for connection settings.",
                "order": 1,
            },
            {
                "jira_key": "DCM-2",
                "title": "Add healthchecks and startup ordering",
                "description": "Give postgres and redis healthchecks and make the API wait for them via depends_on conditions.",
                "acceptance_criteria": "The API only starts after postgres and redis report healthy.",
                "hint": "Add `healthcheck:` (e.g. `pg_isready`, `redis-cli ping`). Use `depends_on: postgres: condition: service_healthy`.",
                "order": 2,
                "depends_on": "DCM-1",
            },
            {
                "jira_key": "DCM-3",
                "title": "Add a background worker",
                "description": "Add a worker service that consumes jobs from Redis and writes results to Postgres.",
                "acceptance_criteria": "Enqueuing a job via the API results in the worker processing it and persisting the result.",
                "hint": "Reuse the API image with a different command (`command: python worker.py`). It shares the backend network with redis and postgres.",
                "order": 3,
                "depends_on": "DCM-2",
            },
            {
                "jira_key": "DCM-4",
                "title": "Isolate tiers with multiple networks",
                "description": "Create a frontend network (proxy↔api) and a backend network (api/worker↔db/cache) so the DB is not exposed to the proxy.",
                "acceptance_criteria": "The proxy cannot reach postgres directly; api/worker can.",
                "hint": "Define `networks: frontend: backend:` and attach each service only to the networks it needs. Least-privilege networking.",
                "order": 4,
                "depends_on": "DCM-3",
            },
            {
                "jira_key": "DCM-5",
                "title": "Add a reverse proxy",
                "description": "Add an nginx/traefik proxy on the frontend network that routes external traffic to the API.",
                "acceptance_criteria": "`curl localhost/api/health` reaches the API through the proxy.",
                "hint": "Mount a proxy config that forwards to `http://api:8000`. Only the proxy publishes ports to the host.",
                "order": 5,
                "depends_on": "DCM-4",
            },
            {
                "jira_key": "DCM-6",
                "title": "Inject secrets safely",
                "description": "Move the database password out of plaintext env into Docker Compose secrets / an env file excluded from VCS.",
                "acceptance_criteria": "The DB password is not hardcoded in the committed compose file.",
                "hint": "Use `secrets:` referencing a file, or a `.env` file (git-ignored) with `${DB_PASSWORD}` interpolation. Never bake secrets into images.",
                "order": 6,
                "depends_on": "DCM-1",
            },
            {
                "jira_key": "DCM-7",
                "title": "Scale the API horizontally",
                "description": "Run multiple API replicas and confirm the proxy load-balances across them.",
                "acceptance_criteria": "`docker compose up -d --scale api=3` runs 3 API containers; requests hit different instances.",
                "hint": "Use `--scale api=3` (remove the host port mapping on api so replicas don't clash; let the proxy front them). Add a hostname header to responses to see which replica served.",
                "order": 7,
                "depends_on": "DCM-5",
            },
            {
                "jira_key": "DCM-8",
                "title": "Add resource limits and restart policy",
                "description": "Set CPU/memory limits and a restart policy so a crashed service recovers automatically.",
                "acceptance_criteria": "Services have limits set and `restart: unless-stopped`; killing a container restarts it.",
                "hint": "Use `deploy.resources.limits` (compose v3) or `mem_limit`/`cpus`. Add `restart: unless-stopped`. Verify by `docker kill` on a service.",
                "order": 8,
                "depends_on": "DCM-7",
            },
        ],
    },
    {
        "technology_slug": "docker",
        "title": "Container Registry & CI Build Pipeline",
        "slug": "docker-registry-ci-pipeline",
        "architecture_type": "cicd",
        "description": (
            "Operationalise image delivery. Tag images with a sane scheme, push to a registry, automate builds "
            "in CI, cache layers for speed, and sign/scan artifacts before promotion. This is how images get "
            "from a developer's laptop to production safely."
        ),
        "objectives": [
            "Design a tagging and versioning strategy",
            "Run a private registry and push/pull images",
            "Automate multi-stage builds with layer caching in CI",
            "Scan and gate images before promoting to a release tag",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 4,
        "tasks": [
            {
                "jira_key": "DRP-1",
                "title": "Run a private registry",
                "description": "Start a registry:2 container with a persistent volume and confirm you can push and pull images to it.",
                "acceptance_criteria": "An image pushed to localhost:5000 can be pulled back after the registry restarts.",
                "hint": "Run `docker run -d -p 5000:5000 -v registry-data:/var/lib/registry --name registry registry:2`. Tag as `localhost:5000/app:tag` then `docker push`.",
                "order": 1,
            },
            {
                "jira_key": "DRP-2",
                "title": "Design a tagging strategy",
                "description": "Tag images with semantic version, git SHA, and a moving `latest`; document when each is used.",
                "acceptance_criteria": "An image carries `:1.2.0`, `:<gitsha>`, and `:latest` tags consistently.",
                "hint": "Tag the same image id multiple times: `docker tag app:build app:1.2.0` etc. `latest` is for convenience; deployments should pin to SHA or semver.",
                "order": 2,
                "depends_on": "DRP-1",
            },
            {
                "jira_key": "DRP-3",
                "title": "Write the CI build job",
                "description": "Create a CI pipeline (GitHub Actions or GitLab CI) that builds the image on every push and pushes it to the registry.",
                "acceptance_criteria": "A push triggers a pipeline that builds and pushes a SHA-tagged image.",
                "hint": "Use docker/build-push-action (GHA) or `docker build` + `docker push` steps. Authenticate to the registry with CI secrets, never plaintext.",
                "order": 3,
                "depends_on": "DRP-2",
            },
            {
                "jira_key": "DRP-4",
                "title": "Enable build cache for speed",
                "description": "Use BuildKit cache (registry or gha cache) so unchanged layers are reused across CI runs.",
                "acceptance_criteria": "A second CI build with no dependency changes is substantially faster due to cache hits.",
                "hint": "Enable BuildKit, use `--cache-from`/`--cache-to type=registry` or `type=gha`. Order Dockerfile layers so dependencies are cached before app code.",
                "order": 4,
                "depends_on": "DRP-3",
            },
            {
                "jira_key": "DRP-5",
                "title": "Scan in the pipeline and fail on CRITICAL",
                "description": "Add a vulnerability scan step that fails the build if CRITICAL CVEs are found.",
                "acceptance_criteria": "Introducing a known-vulnerable base causes the pipeline to fail at the scan gate.",
                "hint": "Run `trivy image --exit-code 1 --severity CRITICAL <image>` (or docker scout) as a CI step. Gate promotion on a clean scan.",
                "order": 5,
                "depends_on": "DRP-3",
            },
            {
                "jira_key": "DRP-6",
                "title": "Promote to a release tag",
                "description": "On a git tag, re-tag the tested SHA image as a semantic release and push it, without rebuilding.",
                "acceptance_criteria": "Tagging v1.2.0 in git promotes the exact tested image to `:1.2.0` in the registry.",
                "hint": "Pull the tested SHA image, `docker tag` it to the release version, push. Promote artifacts, do not rebuild — rebuilds can drift.",
                "order": 6,
                "depends_on": "DRP-5",
            },
            {
                "jira_key": "DRP-7",
                "title": "Garbage-collect old images",
                "description": "Configure the registry to delete untagged manifests and run garbage collection to reclaim space.",
                "acceptance_criteria": "After GC, dangling blobs are removed and disk usage drops.",
                "hint": "Enable deletion in the registry config, delete untagged manifests via the API, then run `registry garbage-collect /etc/docker/registry/config.yml`.",
                "order": 7,
                "depends_on": "DRP-1",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # KUBERNETES (slug: kubernetes) — 1 starter above + 4 below = 5 total
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "kubernetes",
        "title": "Kubernetes Fundamentals: Pods to Services",
        "slug": "k8s-fundamentals-pods-services",
        "architecture_type": "custom",
        "description": (
            "Your first steps in Kubernetes. Run a Pod, understand why you almost never run bare Pods, scale "
            "with a Deployment, expose it with a Service, and debug with kubectl. The mental model every "
            "later K8s project depends on."
        ),
        "objectives": [
            "Create and inspect Pods, ReplicaSets, and Deployments",
            "Expose workloads with ClusterIP and NodePort Services",
            "Roll out and roll back a Deployment",
            "Debug workloads with logs, exec, describe, and events",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 0,
        "tasks": [
            {
                "jira_key": "KF-1",
                "title": "Run and inspect a Pod",
                "description": "Create a single nginx Pod imperatively, then inspect its status, IP, node, and events.",
                "acceptance_criteria": "`kubectl get pod nginx -o wide` shows it Running with an IP and node.",
                "hint": "Use `kubectl run nginx --image=nginx`. Inspect with `kubectl describe pod nginx` and `kubectl get pod -o wide`.",
                "order": 1,
            },
            {
                "jira_key": "KF-2",
                "title": "Create a Deployment and scale it",
                "description": "Replace the bare Pod with a Deployment of 3 nginx replicas and scale it to 5.",
                "acceptance_criteria": "`kubectl get deploy` shows 5/5 ready; deleting a Pod self-heals back to 5.",
                "hint": "Use `kubectl create deployment web --image=nginx --replicas=3`, then `kubectl scale deploy/web --replicas=5`. Delete a pod and watch it recreate.",
                "order": 2,
            },
            {
                "jira_key": "KF-3",
                "title": "Expose the Deployment with a Service",
                "description": "Create a ClusterIP Service for the Deployment, then a NodePort to reach it from outside the cluster.",
                "acceptance_criteria": "The Service has endpoints for all pods; the NodePort responds with the nginx page.",
                "hint": "Use `kubectl expose deploy web --port=80`. Check `kubectl get endpoints web`. For external access add `--type=NodePort`.",
                "order": 3,
                "depends_on": "KF-2",
            },
            {
                "jira_key": "KF-4",
                "title": "Use labels and selectors",
                "description": "Add labels to pods and use selectors to query and group them; show how Services use selectors to find pods.",
                "acceptance_criteria": "`kubectl get pods -l app=web` returns the deployment's pods.",
                "hint": "Labels are key=value metadata. Query with `kubectl get pods -l app=web,tier=frontend`. Services match pods via `spec.selector`.",
                "order": 4,
                "depends_on": "KF-2",
            },
            {
                "jira_key": "KF-5",
                "title": "Roll out and roll back",
                "description": "Update the Deployment image to a new version, watch the rollout, then roll back to the previous revision.",
                "acceptance_criteria": "`kubectl rollout history deploy/web` shows revisions; rollback restores the prior image.",
                "hint": "Update with `kubectl set image deploy/web nginx=nginx:1.25`. Watch `kubectl rollout status`. Undo with `kubectl rollout undo deploy/web`.",
                "order": 5,
                "depends_on": "KF-3",
            },
            {
                "jira_key": "KF-6",
                "title": "Debug a broken workload",
                "description": "Deploy a pod with a bad image, diagnose the failure from events and status, then fix it.",
                "acceptance_criteria": "You can identify ImagePullBackOff/CrashLoopBackOff from describe/logs and resolve it.",
                "hint": "Use `kubectl describe pod` (Events section), `kubectl logs`, `kubectl get events --sort-by=.lastTimestamp`. Fix the image tag and re-apply.",
                "order": 6,
            },
        ],
    },
    {
        "technology_slug": "kubernetes",
        "title": "Stateful Workloads & Persistent Storage",
        "slug": "k8s-stateful-storage",
        "architecture_type": "custom",
        "description": (
            "Run data that must survive pod restarts. Deploy a StatefulSet with stable identities, dynamic "
            "PersistentVolumes, headless Services, and ordered rollout. Then operate it: scale, back up, and "
            "recover. This is how databases run on Kubernetes."
        ),
        "objectives": [
            "Provision storage dynamically with StorageClasses and PVCs",
            "Deploy a StatefulSet with stable network identity and storage",
            "Use a headless Service for stable per-pod DNS",
            "Back up and recover stateful data",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 2,
        "tasks": [
            {
                "jira_key": "KSS-1",
                "title": "Inspect StorageClasses and provision a PVC",
                "description": "List available StorageClasses and create a PVC that dynamically provisions a PersistentVolume.",
                "acceptance_criteria": "`kubectl get pvc` shows the claim Bound to a dynamically created PV.",
                "hint": "Check `kubectl get storageclass`. Create a PVC referencing the default class; the provisioner creates the PV automatically.",
                "order": 1,
            },
            {
                "jira_key": "KSS-2",
                "title": "Create a headless Service",
                "description": "Create a headless Service (clusterIP: None) to give each future StatefulSet pod stable DNS.",
                "acceptance_criteria": "`kubectl get svc` shows the service with no cluster IP.",
                "hint": "Set `spec.clusterIP: None`. This makes DNS return individual pod A-records like `pod-0.svc.namespace`.",
                "order": 2,
            },
            {
                "jira_key": "KSS-3",
                "title": "Deploy a StatefulSet with volumeClaimTemplates",
                "description": "Deploy a 3-replica StatefulSet (e.g. a database) where each pod gets its own PVC via volumeClaimTemplates.",
                "acceptance_criteria": "Pods are named app-0,1,2 in order; each has its own bound PVC.",
                "hint": "Set `serviceName` to the headless Service and add `volumeClaimTemplates`. Pods start sequentially (0 before 1).",
                "order": 3,
                "depends_on": "KSS-2",
            },
            {
                "jira_key": "KSS-4",
                "title": "Verify stable identity and storage",
                "description": "Write data into app-0, delete the pod, and confirm the replacement keeps the same name and data.",
                "acceptance_criteria": "After deleting app-0, the new app-0 mounts the same PVC with the data intact.",
                "hint": "StatefulSet pods keep their ordinal identity and re-attach the same PVC. Verify by writing a file, deleting the pod, and reading it back.",
                "order": 4,
                "depends_on": "KSS-3",
            },
            {
                "jira_key": "KSS-5",
                "title": "Scale the StatefulSet safely",
                "description": "Scale from 3 to 5 replicas and observe ordered creation; scale back down and observe ordered removal.",
                "acceptance_criteria": "Scaling up adds app-3,4 in order; scaling down removes highest ordinals first.",
                "hint": "Use `kubectl scale statefulset/app --replicas=5`. New PVCs are created for new pods; scaling down does NOT delete PVCs (data is retained).",
                "order": 5,
                "depends_on": "KSS-4",
            },
            {
                "jira_key": "KSS-6",
                "title": "Back up the persistent data",
                "description": "Run a Job that snapshots/dumps the stateful data to a backup PVC or object store.",
                "acceptance_criteria": "A completed Job produces a restorable backup artifact.",
                "hint": "Create a Job mounting the data volume (read-only) that runs the DB's dump tool and writes to a backup volume. Track completion with `kubectl get jobs`.",
                "order": 6,
                "depends_on": "KSS-4",
            },
            {
                "jira_key": "KSS-7",
                "title": "Recover from data loss",
                "description": "Delete the data in a pod and restore it from the backup, proving the recovery path works.",
                "acceptance_criteria": "After restore, the workload serves the original data.",
                "hint": "Run a restore Job (or exec) that loads the dump back. Validate with a query. Practising restores is the only way to trust backups.",
                "order": 7,
                "depends_on": "KSS-6",
            },
        ],
    },
    {
        "technology_slug": "kubernetes",
        "title": "Security: RBAC, Network Policies & Pod Security",
        "slug": "k8s-rbac-network-policies",
        "architecture_type": "custom",
        "description": (
            "Lock down a cluster. Create least-privilege RBAC for a service account, restrict pod-to-pod "
            "traffic with NetworkPolicies, enforce Pod Security Standards, and manage secrets properly. "
            "Multi-tenant and production clusters demand all of this."
        ),
        "objectives": [
            "Create Roles/ClusterRoles and bind them with least privilege",
            "Restrict traffic with default-deny NetworkPolicies",
            "Enforce Pod Security Standards (restricted)",
            "Manage secrets and service account tokens securely",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "KRB-1",
                "title": "Create a service account and Role",
                "description": "Create a ServiceAccount `ci-bot` and a Role granting read-only access to pods/logs in one namespace.",
                "acceptance_criteria": "The Role allows get/list/watch on pods and pods/log, nothing else.",
                "hint": "Create the SA, then a Role with rules limited to `verbs: [get,list,watch]` on `resources: [pods, pods/log]`.",
                "order": 1,
            },
            {
                "jira_key": "KRB-2",
                "title": "Bind the Role and verify with auth can-i",
                "description": "Bind the Role to ci-bot via a RoleBinding and verify the exact permissions with kubectl auth can-i.",
                "acceptance_criteria": "`kubectl auth can-i get pods --as=system:serviceaccount:<ns>:ci-bot` returns yes; deleting pods returns no.",
                "hint": "Create a RoleBinding referencing the Role and the SA. Test with `kubectl auth can-i <verb> <resource> --as=system:serviceaccount:<ns>:ci-bot`.",
                "order": 2,
                "depends_on": "KRB-1",
            },
            {
                "jira_key": "KRB-3",
                "title": "Apply a default-deny NetworkPolicy",
                "description": "Add a NetworkPolicy that denies all ingress in the namespace, breaking inter-pod traffic by default.",
                "acceptance_criteria": "With the policy applied, pods can no longer reach each other until explicitly allowed.",
                "hint": "Create a policy with `podSelector: {}` and `policyTypes: [Ingress]` and no ingress rules. NetworkPolicies require a CNI that enforces them (e.g. Calico).",
                "order": 3,
            },
            {
                "jira_key": "KRB-4",
                "title": "Allow only required traffic",
                "description": "Add an allow policy permitting the frontend pods to reach the backend on a specific port only.",
                "acceptance_criteria": "Frontend can reach backend:8080; all other ingress to backend stays blocked.",
                "hint": "Add an ingress rule selecting the frontend via `from.podSelector` and `ports`. Layer allow-policies on top of default-deny.",
                "order": 4,
                "depends_on": "KRB-3",
            },
            {
                "jira_key": "KRB-5",
                "title": "Enforce Pod Security Standards",
                "description": "Label the namespace to enforce the `restricted` Pod Security Standard and fix a non-compliant pod.",
                "acceptance_criteria": "A privileged/root pod is rejected; a compliant pod (non-root, no privilege escalation) is admitted.",
                "hint": "Label the namespace `pod-security.kubernetes.io/enforce=restricted`. Make pods compliant: runAsNonRoot, drop ALL capabilities, seccompProfile RuntimeDefault.",
                "order": 5,
            },
            {
                "jira_key": "KRB-6",
                "title": "Manage secrets without exposure",
                "description": "Create a Secret, mount it as a file (not env), and disable auto-mounting of the SA token where not needed.",
                "acceptance_criteria": "The app reads the secret from a mounted file; pods that don't call the API have automountServiceAccountToken: false.",
                "hint": "Prefer file mounts over env for secrets (env can leak via /proc and crash dumps). Set `automountServiceAccountToken: false` on SAs/pods that don't need API access.",
                "order": 6,
            },
            {
                "jira_key": "KRB-7",
                "title": "Audit effective permissions",
                "description": "Review who can do what: list bindings for the SA and confirm no wildcard cluster-admin leaks exist.",
                "acceptance_criteria": "An audit shows ci-bot has only the intended namespaced read access.",
                "hint": "Use `kubectl get rolebindings,clusterrolebindings -A -o wide` and `kubectl auth can-i --list --as=...`. Hunt for `*` verbs/resources and cluster-admin bindings.",
                "order": 7,
                "depends_on": "KRB-2",
            },
        ],
    },
    {
        "technology_slug": "kubernetes",
        "title": "Autoscaling, Observability & Cluster Troubleshooting Capstone",
        "slug": "k8s-autoscaling-observability-capstone",
        "architecture_type": "custom",
        "description": (
            "Operate a cluster like an SRE. Configure resource requests/limits, horizontal autoscaling, "
            "liveness/readiness/startup probes, and an observability stack, then diagnose and resolve a "
            "battery of realistic cluster failures. The Kubernetes zero-to-hero capstone."
        ),
        "objectives": [
            "Right-size requests/limits and configure HPA",
            "Add liveness/readiness/startup probes and a PodDisruptionBudget",
            "Stand up metrics, logs, and dashboards",
            "Diagnose pending pods, OOMKills, and crashloops methodically",
        ],
        "difficulty": "advanced",
        "estimated_hours": 6,
        "order": 4,
        "tasks": [
            {
                "jira_key": "KAO-1",
                "title": "Set resource requests and limits",
                "description": "Add CPU/memory requests and limits to the app Deployment so the scheduler can place it and the kubelet can protect the node.",
                "acceptance_criteria": "Pods have requests and limits; `kubectl describe node` shows the requests reserved.",
                "hint": "Requests affect scheduling; limits affect throttling/OOMKill. Start from observed usage (`kubectl top pod`) and set requests near typical, limits above peak.",
                "order": 1,
            },
            {
                "jira_key": "KAO-2",
                "title": "Add probes for health and startup",
                "description": "Configure readiness, liveness, and startup probes so traffic only flows to ready pods and stuck pods restart.",
                "acceptance_criteria": "A pod failing readiness is removed from Service endpoints; a hung pod is restarted by liveness.",
                "hint": "readinessProbe gates Service traffic; livenessProbe restarts; startupProbe protects slow-starting apps from premature liveness kills. Use distinct endpoints if needed.",
                "order": 2,
                "depends_on": "KAO-1",
            },
            {
                "jira_key": "KAO-3",
                "title": "Configure the Horizontal Pod Autoscaler",
                "description": "Add an HPA that scales the Deployment between 2 and 10 replicas targeting 70% CPU.",
                "acceptance_criteria": "Under load, `kubectl get hpa` shows replicas increasing; load removal scales back down.",
                "hint": "Requires metrics-server. `kubectl autoscale deploy/app --min=2 --max=10 --cpu-percent=70`. Generate load and watch `kubectl get hpa -w`.",
                "order": 3,
                "depends_on": "KAO-1",
            },
            {
                "jira_key": "KAO-4",
                "title": "Protect availability with a PodDisruptionBudget",
                "description": "Add a PDB so voluntary disruptions (drains/upgrades) never take the app below a minimum availability.",
                "acceptance_criteria": "`kubectl drain` respects the PDB and won't evict below minAvailable.",
                "hint": "Create a PDB with `minAvailable: 2` (or `maxUnavailable`). Test with `kubectl drain <node> --ignore-daemonsets`.",
                "order": 4,
                "depends_on": "KAO-2",
            },
            {
                "jira_key": "KAO-5",
                "title": "Stand up metrics and dashboards",
                "description": "Deploy Prometheus + Grafana (or the metrics stack) and import a dashboard for the app and cluster.",
                "acceptance_criteria": "Grafana shows live CPU/memory and request metrics for the workload.",
                "hint": "Use the kube-prometheus-stack Helm chart or manifests. Expose Grafana via port-forward and confirm targets are UP in Prometheus.",
                "order": 5,
            },
            {
                "jira_key": "KAO-6",
                "title": "Diagnose a pending pod",
                "description": "A pod is stuck Pending. Determine whether it's resources, taints, affinity, or PVC binding, and fix it.",
                "acceptance_criteria": "You identify the root cause from events and scheduling, and the pod schedules.",
                "hint": "`kubectl describe pod` Events tell you why scheduling failed (Insufficient cpu, taints, unbound PVC). Fix the matching cause (add capacity, tolerations, or a PV).",
                "order": 6,
            },
            {
                "jira_key": "KAO-7",
                "title": "Resolve an OOMKilled / CrashLoop pod",
                "description": "A container is OOMKilled or crash-looping. Read the last state and logs, adjust limits or fix config.",
                "acceptance_criteria": "The pod runs stably; you can explain whether it was memory, config, or a failing dependency.",
                "hint": "`kubectl describe pod` shows `Last State: Terminated, Reason: OOMKilled`. Raise the memory limit or fix the leak; for crashloops read `kubectl logs --previous`.",
                "order": 7,
            },
            {
                "jira_key": "KAO-8",
                "title": "Write the operations runbook",
                "description": "Document the triage flow for pending/oom/crashloop/unreachable-service so on-call can resolve incidents fast.",
                "acceptance_criteria": "A runbook maps each symptom to the diagnostic commands and the fix.",
                "hint": "Structure it symptom → commands → likely cause → remediation. Include the golden signals dashboards and how to scale or roll back quickly.",
                "order": 8,
                "depends_on": "KAO-7",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # VMWARE vSPHERE (slug: vmware) — 5 projects (uses the in-browser vSphere simulator)
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "vmware",
        "title": "vSphere Foundations: Datacenter, Hosts & First VM",
        "slug": "vmware-foundations-datacenter-vm",
        "architecture_type": "custom",
        "description": (
            "Stand up your first vSphere environment in the vSphere console. Create a datacenter, add ESXi hosts to "
            "the inventory, attach storage, build a virtual machine, install a guest, and manage its power "
            "lifecycle. The foundation for every VMware project."
        ),
        "objectives": [
            "Build datacenter and host inventory in vCenter",
            "Attach a datastore and a VM network",
            "Create a VM and complete a guest OS install",
            "Operate VM power state and the remote console",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "VMF-1",
                "title": "Create a datacenter and add hosts",
                "description": "In the vSphere Client, create a datacenter `DC-Lab` and add at least two ESXi hosts into it.",
                "acceptance_criteria": "The inventory shows DC-Lab containing two connected ESXi hosts.",
                "hint": "Right-click the vCenter root → New Datacenter. Then right-click the datacenter → Add Host and supply the ESXi host details. Hosts should show 'Connected'.",
                "order": 1,
            },
            {
                "jira_key": "VMF-2",
                "title": "Attach a datastore",
                "description": "Add a shared datastore (VMFS) and verify both hosts can see it.",
                "acceptance_criteria": "The datastore appears under both hosts in the Datastores view with free capacity.",
                "hint": "Select a host → Configure → Storage → New Datastore. For shared storage, both hosts must mount the same backing LUN/NFS export.",
                "order": 2,
                "depends_on": "VMF-1",
            },
            {
                "jira_key": "VMF-3",
                "title": "Create a VM network",
                "description": "Create a standard switch port group `VM-Net` on each host for VM connectivity.",
                "acceptance_criteria": "A `VM-Net` port group exists and is available when creating a VM.",
                "hint": "Host → Configure → Networking → Virtual switches → Add port group. Map it to an uplink (physical NIC).",
                "order": 3,
                "depends_on": "VMF-1",
            },
            {
                "jira_key": "VMF-4",
                "title": "Create a virtual machine",
                "description": "Create a new VM `web01` with 2 vCPU, 4GB RAM, a 20GB disk on the datastore, attached to VM-Net.",
                "acceptance_criteria": "web01 exists in inventory with the specified hardware and is powered off.",
                "hint": "Right-click the host/cluster → New Virtual Machine. Choose the datastore for storage and VM-Net for the network adapter.",
                "order": 4,
                "depends_on": "VMF-2",
            },
            {
                "jira_key": "VMF-5",
                "title": "Install the guest OS",
                "description": "Mount an installer ISO, power on web01, and complete a guest OS installation via the console.",
                "acceptance_criteria": "web01 boots into an installed guest OS reachable from the console.",
                "hint": "Edit Settings → CD/DVD → Datastore ISO. Power on, open the Web Console, and run through the installer. Remember to unmount the ISO afterward.",
                "order": 5,
                "depends_on": "VMF-4",
            },
            {
                "jira_key": "VMF-6",
                "title": "Operate the VM power lifecycle",
                "description": "Practise power on/off, guest restart, and suspend/resume; observe state in the inventory.",
                "acceptance_criteria": "You can transition web01 through powered on, suspended, and powered off states.",
                "hint": "Use the Actions → Power menu. 'Shut Down Guest' (graceful) needs VMware Tools; 'Power Off' is a hard stop. Suspend writes memory to disk.",
                "order": 6,
                "depends_on": "VMF-5",
            },
        ],
    },
    {
        "technology_slug": "vmware",
        "title": "Build a Cluster with HA and DRS",
        "slug": "vmware-cluster-ha-drs",
        "architecture_type": "custom",
        "description": (
            "Turn standalone hosts into a resilient cluster. Create a cluster, enable vSphere HA for automatic "
            "VM restart on host failure, enable DRS for load balancing, configure admission control, and "
            "validate failover. This is the core of vSphere availability."
        ),
        "objectives": [
            "Create a cluster and move hosts into it",
            "Enable and tune vSphere HA and admission control",
            "Enable DRS and set an automation level",
            "Validate HA failover and DRS load balancing",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "VHA-1",
                "title": "Create a cluster and add hosts",
                "description": "Create a cluster `Cluster-Prod` in DC-Lab and move the existing hosts into it.",
                "acceptance_criteria": "Cluster-Prod contains the hosts and shows aggregate CPU/memory capacity.",
                "hint": "Right-click the datacenter → New Cluster. Then drag hosts into the cluster (or Add Host). Shared storage across hosts is required for HA/DRS.",
                "order": 1,
            },
            {
                "jira_key": "VHA-2",
                "title": "Enable vSphere HA",
                "description": "Turn on vSphere HA so VMs restart automatically if a host fails.",
                "acceptance_criteria": "Cluster → Configure → vSphere Availability shows HA enabled and hosts configured.",
                "hint": "Cluster → Configure → vSphere Availability → Edit → turn on vSphere HA. Hosts then elect a primary and configure the HA agent.",
                "order": 2,
                "depends_on": "VHA-1",
            },
            {
                "jira_key": "VHA-3",
                "title": "Configure admission control",
                "description": "Set HA admission control to reserve enough failover capacity for one host failure.",
                "acceptance_criteria": "Admission control is set to tolerate 1 host failure; new power-ons respect reserved capacity.",
                "hint": "In HA settings → Admission Control, set 'Host failures cluster tolerates = 1'. This guarantees capacity to restart VMs after a failure.",
                "order": 3,
                "depends_on": "VHA-2",
            },
            {
                "jira_key": "VHA-4",
                "title": "Enable DRS",
                "description": "Enable DRS in fully automated mode so the cluster balances VM load across hosts.",
                "acceptance_criteria": "DRS is enabled (fully automated); the cluster shows a balanced load recommendation state.",
                "hint": "Cluster → Configure → vSphere DRS → Edit → turn on, set automation to 'Fully Automated'. DRS uses vMotion to balance load.",
                "order": 4,
                "depends_on": "VHA-1",
            },
            {
                "jira_key": "VHA-5",
                "title": "Validate HA failover",
                "description": "Simulate a host failure (disconnect/power off a host) and confirm its VMs restart on surviving hosts.",
                "acceptance_criteria": "After a host failure, its VMs are restarted automatically elsewhere in the cluster.",
                "hint": "Power off or disconnect a host. HA detects the loss and restarts the affected VMs on remaining hosts (brief outage as they reboot).",
                "order": 5,
                "depends_on": "VHA-3",
            },
            {
                "jira_key": "VHA-6",
                "title": "Validate DRS load balancing",
                "description": "Create CPU load imbalance and confirm DRS migrates VMs to rebalance the cluster.",
                "acceptance_criteria": "DRS issues/executes vMotion migrations to even out host load.",
                "hint": "Concentrate busy VMs on one host. DRS should generate migration recommendations and (in fully automated mode) execute them via vMotion.",
                "order": 6,
                "depends_on": "VHA-4",
            },
            {
                "jira_key": "VHA-7",
                "title": "Add affinity rules",
                "description": "Create a VM-VM anti-affinity rule so two critical VMs never run on the same host.",
                "acceptance_criteria": "The anti-affinity rule exists and DRS keeps the two VMs on separate hosts.",
                "hint": "Cluster → Configure → VM/Host Rules → Add → 'Separate Virtual Machines'. DRS and HA then honour the rule during placement.",
                "order": 7,
                "depends_on": "VHA-4",
            },
        ],
    },
    {
        "technology_slug": "vmware",
        "title": "Storage Design: Datastores, Multipathing & vMotion",
        "slug": "vmware-storage-design",
        "architecture_type": "custom",
        "description": (
            "Design the storage layer of a vSphere cluster. Provision VMFS and NFS datastores, organise with "
            "datastore clusters and Storage DRS, manage multipathing, and migrate VM storage live with "
            "Storage vMotion. Storage is where most vSphere performance problems live."
        ),
        "objectives": [
            "Provision VMFS and NFS datastores",
            "Group datastores into a datastore cluster with Storage DRS",
            "Understand and set multipathing policies",
            "Migrate VM files live with Storage vMotion",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "VST-1",
                "title": "Create a VMFS datastore",
                "description": "Provision a new VMFS datastore on shared block storage and confirm all cluster hosts mount it.",
                "acceptance_criteria": "The VMFS datastore is visible and writable from every host in the cluster.",
                "hint": "Host → Configure → Storage → New Datastore → VMFS. Use a LUN visible to all hosts so the datastore is shared (required for vMotion/HA).",
                "order": 1,
            },
            {
                "jira_key": "VST-2",
                "title": "Mount an NFS datastore",
                "description": "Mount an NFS export as a datastore across the cluster for templates/ISOs.",
                "acceptance_criteria": "The NFS datastore mounts on all hosts and accepts file uploads.",
                "hint": "New Datastore → NFS. Provide the server and export path; mount it identically on every host (same name) so VMs stay portable.",
                "order": 2,
            },
            {
                "jira_key": "VST-3",
                "title": "Create a datastore cluster with Storage DRS",
                "description": "Group the VMFS datastores into a datastore cluster and enable Storage DRS for capacity/IO balancing.",
                "acceptance_criteria": "A datastore cluster exists with Storage DRS enabled and balanced placement recommendations.",
                "hint": "Right-click the datacenter → Storage → New Datastore Cluster. Enable Storage DRS; it balances based on space usage and (optionally) I/O latency.",
                "order": 3,
                "depends_on": "VST-1",
            },
            {
                "jira_key": "VST-4",
                "title": "Review and set multipathing",
                "description": "Inspect the path selection policy for a LUN and set it appropriately (e.g. Round Robin).",
                "acceptance_criteria": "The datastore's LUN shows multiple paths with the intended PSP (e.g. Round Robin).",
                "hint": "Datastore → Configure → Connectivity and Multipathing. Set the Path Selection Policy; Round Robin spreads I/O across active paths for throughput/redundancy.",
                "order": 4,
                "depends_on": "VST-1",
            },
            {
                "jira_key": "VST-5",
                "title": "Migrate storage with Storage vMotion",
                "description": "Live-migrate a running VM's disks from one datastore to another with no downtime.",
                "acceptance_criteria": "A powered-on VM's files move to the target datastore while it keeps serving.",
                "hint": "VM → Migrate → 'Change storage only'. Pick the destination datastore. Storage vMotion copies the VMDKs live and switches over atomically.",
                "order": 5,
                "depends_on": "VST-1",
            },
            {
                "jira_key": "VST-6",
                "title": "Expand a datastore",
                "description": "Grow a VMFS datastore after the backing LUN is expanded, reclaiming the new capacity.",
                "acceptance_criteria": "The datastore shows increased capacity after the expand operation.",
                "hint": "Datastore → Increase Datastore Capacity after the LUN grows. VMFS can be expanded online without moving VMs.",
                "order": 6,
                "depends_on": "VST-1",
            },
        ],
    },
    {
        "technology_slug": "vmware",
        "title": "Networking: Distributed Switches & VLANs",
        "slug": "vmware-distributed-switch-networking",
        "architecture_type": "custom",
        "description": (
            "Move from per-host standard switches to a centrally managed vSphere Distributed Switch (vDS). "
            "Create the vDS, add hosts and uplinks, build VLAN-tagged distributed port groups, migrate VMs, "
            "and apply traffic shaping and teaming policies."
        ),
        "objectives": [
            "Create a distributed switch and add hosts/uplinks",
            "Build VLAN-tagged distributed port groups",
            "Migrate VM networking from standard to distributed switch",
            "Apply teaming, failover, and traffic-shaping policies",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "VNW-1",
                "title": "Create a distributed switch",
                "description": "Create a vSphere Distributed Switch `vDS-Prod` in the datacenter with two uplinks.",
                "acceptance_criteria": "vDS-Prod exists with an uplink port group and the correct version.",
                "hint": "Right-click the datacenter → Distributed Switch → New Distributed Switch. Choose the version and number of uplinks (2 for redundancy).",
                "order": 1,
            },
            {
                "jira_key": "VNW-2",
                "title": "Add hosts and uplinks to the vDS",
                "description": "Add the cluster hosts to vDS-Prod and assign each host's physical NICs to the uplinks.",
                "acceptance_criteria": "All hosts are members of vDS-Prod with at least one active uplink each.",
                "hint": "vDS → Add and Manage Hosts → Add hosts → assign vmnicX to Uplink slots. Keep at least one uplink per host for redundancy during migration.",
                "order": 2,
                "depends_on": "VNW-1",
            },
            {
                "jira_key": "VNW-3",
                "title": "Create VLAN-tagged port groups",
                "description": "Create distributed port groups `PG-Web` (VLAN 10) and `PG-DB` (VLAN 20).",
                "acceptance_criteria": "Both port groups exist on vDS-Prod with the correct VLAN IDs.",
                "hint": "vDS → New Distributed Port Group. Set VLAN type 'VLAN' and the VLAN ID. VST (Virtual Switch Tagging) tags frames as they leave the host.",
                "order": 3,
                "depends_on": "VNW-1",
            },
            {
                "jira_key": "VNW-4",
                "title": "Migrate VM networking to the vDS",
                "description": "Move web01 and a DB VM from their standard-switch port groups onto PG-Web and PG-DB.",
                "acceptance_criteria": "The VMs are connected to the distributed port groups and retain connectivity.",
                "hint": "Edit VM settings → Network adapter → choose the distributed port group. Or use vDS → Migrate VM Networking to do it in bulk.",
                "order": 4,
                "depends_on": "VNW-3",
            },
            {
                "jira_key": "VNW-5",
                "title": "Configure NIC teaming and failover",
                "description": "Set the teaming policy on PG-Web to use both uplinks with explicit failover order.",
                "acceptance_criteria": "PG-Web shows the chosen load-balancing policy and an active/standby uplink order.",
                "hint": "Port group → Edit → Teaming and failover. 'Route based on physical NIC load' (LBT) is a common choice; set failover order for predictability.",
                "order": 5,
                "depends_on": "VNW-3",
            },
            {
                "jira_key": "VNW-6",
                "title": "Apply traffic shaping",
                "description": "Enable egress traffic shaping on PG-DB to cap average/peak bandwidth.",
                "acceptance_criteria": "PG-DB has traffic shaping enabled with average, peak, and burst values set.",
                "hint": "Port group → Edit → Traffic shaping → enable, set Average/Peak bandwidth and Burst size. On a vDS you can shape both ingress and egress.",
                "order": 6,
                "depends_on": "VNW-3",
            },
        ],
    },
    {
        "technology_slug": "vmware",
        "title": "VM Lifecycle: Templates, Clones, Snapshots & Migration",
        "slug": "vmware-vm-lifecycle-templates",
        "architecture_type": "custom",
        "description": (
            "Operate VMs at scale. Build a golden template, deploy and customise VMs from it, manage snapshots "
            "responsibly, migrate workloads with vMotion, and organise capacity with resource pools. This is "
            "day-2 VMware operations end to end."
        ),
        "objectives": [
            "Create a golden template and deploy customised VMs from it",
            "Use snapshots safely and understand their lifecycle",
            "Migrate VMs live with vMotion across hosts",
            "Organise compute with resource pools and reservations",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 5,
        "tasks": [
            {
                "jira_key": "VLC-1",
                "title": "Convert a VM to a template",
                "description": "Take a cleaned-up base VM and convert it to a template for repeatable deployment.",
                "acceptance_criteria": "The template appears in the VMs and Templates view and cannot be powered on.",
                "hint": "Right-click the VM → Template → Convert to Template. Templates can't run; they're a golden image you deploy from.",
                "order": 1,
            },
            {
                "jira_key": "VLC-2",
                "title": "Deploy a VM from the template",
                "description": "Deploy `app02` from the template, applying a guest customisation (hostname/IP).",
                "acceptance_criteria": "app02 is created from the template with the customised identity and powers on.",
                "hint": "Right-click the template → New VM from This Template. Apply a Guest Customization Spec so the clone gets a unique hostname/SID/IP.",
                "order": 2,
                "depends_on": "VLC-1",
            },
            {
                "jira_key": "VLC-3",
                "title": "Take a snapshot before a change",
                "description": "Snapshot app02 (with memory), make a change inside the guest, then verify the snapshot exists.",
                "acceptance_criteria": "A snapshot is listed in the Snapshot Manager with a timestamp and description.",
                "hint": "VM → Snapshots → Take Snapshot. Snapshots are for short-lived rollback points, NOT backups — they grow and hurt performance if left long.",
                "order": 3,
                "depends_on": "VLC-2",
            },
            {
                "jira_key": "VLC-4",
                "title": "Revert and then consolidate",
                "description": "Revert app02 to the snapshot, validate the rollback, then delete snapshots and consolidate disks.",
                "acceptance_criteria": "The guest is back to the snapshot state; the Snapshot Manager is empty and disks consolidated.",
                "hint": "Revert via Snapshot Manager. Then Delete All snapshots and run 'Consolidate' if needed so delta disks merge back into the base VMDK.",
                "order": 4,
                "depends_on": "VLC-3",
            },
            {
                "jira_key": "VLC-5",
                "title": "Migrate a running VM with vMotion",
                "description": "Live-migrate app02 to another host with zero downtime using vMotion (compute only).",
                "acceptance_criteria": "app02 moves to a different host while remaining powered on and reachable.",
                "hint": "VM → Migrate → 'Change compute resource only'. Requires a vMotion-enabled VMkernel network and shared storage. The VM keeps running throughout.",
                "order": 5,
                "depends_on": "VLC-2",
            },
            {
                "jira_key": "VLC-6",
                "title": "Organise capacity with resource pools",
                "description": "Create `RP-Prod` and `RP-Dev` resource pools with shares/reservations and place VMs accordingly.",
                "acceptance_criteria": "Resource pools exist with CPU/memory shares set; VMs are organised under them.",
                "hint": "Right-click the cluster → New Resource Pool. Use Shares for relative priority under contention and Reservations to guarantee resources to Prod.",
                "order": 6,
                "depends_on": "VLC-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # TERRAFORM & IaC (slug: terraform) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "terraform",
        "title": "Terraform Fundamentals: Init, Plan, Apply",
        "slug": "terraform-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Learn the Terraform core loop. Write your first configuration, understand providers and the "
            "state file, use variables and outputs, and walk the init → plan → apply → destroy lifecycle. "
            "Everything else in IaC builds on this."
        ),
        "objectives": [
            "Write HCL with providers and resources",
            "Run the init/plan/apply/destroy lifecycle",
            "Parameterise with variables and expose outputs",
            "Understand and inspect Terraform state",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "TF-1",
                "title": "Write your first configuration",
                "description": "Create main.tf declaring a provider and a single resource (e.g. a local file or a null_resource).",
                "acceptance_criteria": "`terraform init` succeeds and downloads the provider.",
                "hint": "Add a `terraform { required_providers {...} }` block and a `provider` block. Start with the `local` provider's `local_file` resource — no cloud account needed.",
                "order": 1,
            },
            {
                "jira_key": "TF-2",
                "title": "Plan and apply",
                "description": "Run a plan to preview the change, then apply it and verify the resource was created.",
                "acceptance_criteria": "`terraform apply` creates the resource; `terraform show` reflects it in state.",
                "hint": "`terraform plan -out=tf.plan` then `terraform apply tf.plan`. The plan is the source of truth for what apply will do.",
                "order": 2,
                "depends_on": "TF-1",
            },
            {
                "jira_key": "TF-3",
                "title": "Parameterise with variables",
                "description": "Extract hardcoded values into input variables with types and defaults, and pass one via a tfvars file.",
                "acceptance_criteria": "Changing a variable in terraform.tfvars changes the planned resource.",
                "hint": "Declare `variable \"name\" { type = string }`, reference with `var.name`, and set values in terraform.tfvars or `-var`.",
                "order": 3,
                "depends_on": "TF-2",
            },
            {
                "jira_key": "TF-4",
                "title": "Expose outputs",
                "description": "Add output values that surface useful attributes of your resources after apply.",
                "acceptance_criteria": "`terraform output` prints the declared values.",
                "hint": "Add `output \"path\" { value = local_file.x.filename }`. Outputs are also how modules return data to callers.",
                "order": 4,
                "depends_on": "TF-2",
            },
            {
                "jira_key": "TF-5",
                "title": "Inspect and understand state",
                "description": "Examine the state file, list resources, and show a single resource's attributes.",
                "acceptance_criteria": "`terraform state list` and `terraform state show <addr>` return your resources.",
                "hint": "State maps config to real resources. Never edit terraform.tfstate by hand — use `terraform state` subcommands. Treat it as sensitive.",
                "order": 5,
                "depends_on": "TF-2",
            },
            {
                "jira_key": "TF-6",
                "title": "Destroy cleanly",
                "description": "Tear down everything Terraform created and confirm state is empty.",
                "acceptance_criteria": "`terraform destroy` removes all resources; `terraform state list` is empty.",
                "hint": "`terraform destroy` (review the plan first). It only destroys what's in state — drift created outside Terraform won't be touched.",
                "order": 6,
                "depends_on": "TF-2",
            },
        ],
    },
    {
        "technology_slug": "terraform",
        "title": "Reusable Modules & Composition",
        "slug": "terraform-module-design",
        "architecture_type": "custom",
        "description": (
            "Stop copy-pasting HCL. Design a reusable module with a clean input/output contract, version and "
            "source it, compose multiple modules together, and validate with fmt/validate. Modules are how "
            "Terraform scales across a team."
        ),
        "objectives": [
            "Design a module with variables, outputs, and sane defaults",
            "Consume a module with source and version pinning",
            "Compose multiple modules into a root configuration",
            "Enforce style and correctness with fmt and validate",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "TFM-1",
                "title": "Extract a module",
                "description": "Move a repeated set of resources into modules/network with its own variables.tf and outputs.tf.",
                "acceptance_criteria": "The module directory has main/variables/outputs and is self-contained.",
                "hint": "A module is just a directory of .tf files. Define inputs in variables.tf, return values in outputs.tf. Keep it focused on one concern.",
                "order": 1,
            },
            {
                "jira_key": "TFM-2",
                "title": "Call the module from root",
                "description": "Reference the module from the root configuration and pass required inputs.",
                "acceptance_criteria": "`terraform init` initialises the module; plan shows the module's resources.",
                "hint": "Use a `module \"network\" { source = \"./modules/network\" ... }` block. Run `terraform init` again whenever you add/move modules.",
                "order": 2,
                "depends_on": "TFM-1",
            },
            {
                "jira_key": "TFM-3",
                "title": "Pin module versions",
                "description": "Pin the module (and providers) to explicit versions for reproducible builds.",
                "acceptance_criteria": "Module and provider versions are constrained; init resolves them deterministically.",
                "hint": "For registry/remote modules use `version = \"~> 1.2\"`. Pin providers in required_providers. Commit the .terraform.lock.hcl.",
                "order": 3,
                "depends_on": "TFM-2",
            },
            {
                "jira_key": "TFM-4",
                "title": "Compose multiple modules",
                "description": "Add a second module (e.g. compute) and wire its inputs from the network module's outputs.",
                "acceptance_criteria": "The compute module consumes the network module's outputs via references.",
                "hint": "Pass `subnet_id = module.network.subnet_id`. Terraform infers dependency order from these references — no explicit ordering needed.",
                "order": 4,
                "depends_on": "TFM-2",
            },
            {
                "jira_key": "TFM-5",
                "title": "Use count/for_each for multiples",
                "description": "Use for_each to instantiate several similar resources (e.g. multiple subnets) from a map.",
                "acceptance_criteria": "Adding an entry to the input map creates one more resource on the next apply.",
                "hint": "`for_each = var.subnets` then reference `each.key`/`each.value`. Prefer for_each over count for stable addressing when items can be removed.",
                "order": 5,
                "depends_on": "TFM-1",
            },
            {
                "jira_key": "TFM-6",
                "title": "Enforce fmt and validate",
                "description": "Run terraform fmt and validate, and add them as a pre-commit gate.",
                "acceptance_criteria": "`terraform fmt -check` and `terraform validate` both pass with no changes.",
                "hint": "`terraform fmt -recursive` canonicalises style; `terraform validate` checks internal consistency. Wire both into CI/pre-commit.",
                "order": 6,
                "depends_on": "TFM-2",
            },
        ],
    },
    {
        "technology_slug": "terraform",
        "title": "Remote State & Multi-Environment Workspaces",
        "slug": "terraform-remote-state-workspaces",
        "architecture_type": "custom",
        "description": (
            "Operate Terraform safely with a team. Configure a remote backend with state locking, separate "
            "dev/staging/prod environments, share data via remote state outputs, and protect production with "
            "plan review. This prevents the classic 'two engineers apply at once' disaster."
        ),
        "objectives": [
            "Configure a remote backend with locking",
            "Separate environments with workspaces or directories",
            "Reference outputs across states with terraform_remote_state",
            "Guard production changes with targeted plan review",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "TFS-1",
                "title": "Configure a remote backend",
                "description": "Move state to a remote backend (e.g. S3+DynamoDB or equivalent) and migrate existing state into it.",
                "acceptance_criteria": "State lives in the remote backend; local terraform.tfstate is gone.",
                "hint": "Add a `backend \"s3\" {...}` block, then `terraform init -migrate-state`. Remote state enables sharing and locking.",
                "order": 1,
            },
            {
                "jira_key": "TFS-2",
                "title": "Enable state locking",
                "description": "Ensure concurrent applies are blocked via the backend's locking mechanism.",
                "acceptance_criteria": "A second apply while one is running is blocked by a state lock.",
                "hint": "For S3 use a DynamoDB lock table (`dynamodb_table`). Locking prevents two people corrupting state with simultaneous writes.",
                "order": 2,
                "depends_on": "TFS-1",
            },
            {
                "jira_key": "TFS-3",
                "title": "Create per-environment state",
                "description": "Separate dev/staging/prod using workspaces (or separate backend keys) so their states don't collide.",
                "acceptance_criteria": "Each environment has isolated state; switching environments shows different resources.",
                "hint": "`terraform workspace new dev/staging/prod` keys state by workspace. Many teams prefer separate directories/backends per env for stronger isolation.",
                "order": 3,
                "depends_on": "TFS-1",
            },
            {
                "jira_key": "TFS-4",
                "title": "Parameterise per environment",
                "description": "Drive environment differences (sizes, counts) from per-env tfvars files.",
                "acceptance_criteria": "Applying with dev.tfvars vs prod.tfvars yields appropriately sized infrastructure.",
                "hint": "Keep env-specific values in dev.tfvars/prod.tfvars and select with `-var-file`. Keep the code identical across envs — only inputs change.",
                "order": 4,
                "depends_on": "TFS-3",
            },
            {
                "jira_key": "TFS-5",
                "title": "Share data via remote state",
                "description": "Read another configuration's outputs using a terraform_remote_state data source.",
                "acceptance_criteria": "The consumer config references the producer's outputs without duplicating values.",
                "hint": "Use `data \"terraform_remote_state\" \"net\" { backend = \"s3\" config = {...} }` then `data.terraform_remote_state.net.outputs.vpc_id`.",
                "order": 5,
                "depends_on": "TFS-1",
            },
            {
                "jira_key": "TFS-6",
                "title": "Guard production applies",
                "description": "Require a reviewed plan artifact and use -target sparingly to make prod changes auditable.",
                "acceptance_criteria": "A saved plan is reviewed before any prod apply; applies use the reviewed plan.",
                "hint": "`terraform plan -out=prod.plan`, review it, then `terraform apply prod.plan`. Avoid blind `-auto-approve` in prod; treat plans like code review.",
                "order": 6,
                "depends_on": "TFS-3",
            },
        ],
    },
    {
        "technology_slug": "terraform",
        "title": "Provision a Full 3-Tier VPC with Terraform",
        "slug": "terraform-3tier-vpc-iac",
        "architecture_type": "3tier",
        "description": (
            "Build a complete 3-tier network as code: a VPC with public/private subnets across AZs, a load "
            "balancer, an autoscaled app tier, and a database tier with security groups. This is the "
            "real-world IaC project that ties modules, variables, and state together."
        ),
        "objectives": [
            "Build a VPC with public/private subnets across availability zones",
            "Provision a load balancer and an autoscaled app tier",
            "Provision a database tier locked down by security groups",
            "Wire it all with modules and expose useful outputs",
        ],
        "difficulty": "advanced",
        "estimated_hours": 6,
        "order": 4,
        "tasks": [
            {
                "jira_key": "TFV-1",
                "title": "Create the VPC and subnets",
                "description": "Define a VPC with public and private subnets spread across two availability zones.",
                "acceptance_criteria": "Plan shows a VPC with 2 public and 2 private subnets in different AZs.",
                "hint": "Use a CIDR like 10.0.0.0/16 and carve /24 subnets. Use for_each over an AZ map to avoid duplication.",
                "order": 1,
            },
            {
                "jira_key": "TFV-2",
                "title": "Add internet and NAT routing",
                "description": "Attach an internet gateway for public subnets and a NAT gateway so private subnets reach out.",
                "acceptance_criteria": "Public route tables point to the IGW; private route tables point to the NAT.",
                "hint": "IGW for public egress/ingress; NAT (in a public subnet) for private-subnet outbound. Associate route tables to the right subnets.",
                "order": 2,
                "depends_on": "TFV-1",
            },
            {
                "jira_key": "TFV-3",
                "title": "Define security groups per tier",
                "description": "Create SGs: LB allows 80/443 from anywhere; app allows from LB only; DB allows from app only.",
                "acceptance_criteria": "Each tier's SG references the SG above it, not open CIDRs.",
                "hint": "Reference SG IDs in ingress rules (source_security_group_id) to chain tiers. Never open the DB to 0.0.0.0/0.",
                "order": 3,
                "depends_on": "TFV-1",
            },
            {
                "jira_key": "TFV-4",
                "title": "Provision the load balancer",
                "description": "Create an application load balancer in the public subnets with a target group and listener.",
                "acceptance_criteria": "Plan shows an LB in public subnets with a listener forwarding to the app target group.",
                "hint": "Place the LB in the public subnets and the LB SG. The listener forwards to a target group the app instances will register with.",
                "order": 4,
                "depends_on": "TFV-3",
            },
            {
                "jira_key": "TFV-5",
                "title": "Provision the autoscaled app tier",
                "description": "Create a launch template and autoscaling group in the private subnets behind the LB.",
                "acceptance_criteria": "The ASG launches instances in private subnets, registered to the LB target group.",
                "hint": "Use a launch template (AMI, instance type, user_data) and an ASG with min/max/desired across the private subnets. Attach to the target group.",
                "order": 5,
                "depends_on": "TFV-4",
            },
            {
                "jira_key": "TFV-6",
                "title": "Provision the database tier",
                "description": "Create a managed database (or DB instance) in the private subnets using the DB security group.",
                "acceptance_criteria": "The DB is in private subnets, reachable only from the app SG.",
                "hint": "Use a DB subnet group spanning the private subnets and attach the DB SG. Mark the password sensitive and source it from a variable/secret.",
                "order": 6,
                "depends_on": "TFV-3",
            },
            {
                "jira_key": "TFV-7",
                "title": "Modularise the stack",
                "description": "Refactor network, app, and data tiers into modules with a thin root configuration.",
                "acceptance_criteria": "The root calls network/app/data modules; plan is unchanged after refactor.",
                "hint": "Move resources into modules/{network,app,data}. A no-op plan after refactoring proves the refactor was behaviour-preserving.",
                "order": 7,
                "depends_on": "TFV-6",
            },
            {
                "jira_key": "TFV-8",
                "title": "Output the entry points",
                "description": "Expose the load balancer DNS, VPC id, and DB endpoint as outputs for downstream use.",
                "acceptance_criteria": "`terraform output` returns the LB DNS, VPC id, and DB endpoint.",
                "hint": "Bubble module outputs up to the root. These outputs are exactly what an Ansible/app-deploy stage would consume next.",
                "order": 8,
                "depends_on": "TFV-7",
            },
        ],
    },
    {
        "technology_slug": "terraform",
        "title": "Drift Detection, Import & State Surgery",
        "slug": "terraform-drift-import-state",
        "architecture_type": "custom",
        "description": (
            "Handle the messy reality of existing infrastructure. Detect drift between config and reality, "
            "import unmanaged resources into state, move and rename resources without destroying them, and "
            "recover from a corrupted/locked state. Advanced Terraform operations."
        ),
        "objectives": [
            "Detect and reconcile configuration drift",
            "Import existing resources into Terraform management",
            "Move/rename resources in state without recreation",
            "Recover from locked or corrupted state safely",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 5,
        "tasks": [
            {
                "jira_key": "TFD-1",
                "title": "Detect drift",
                "description": "Change a managed resource outside Terraform, then detect the drift with a refresh-only plan.",
                "acceptance_criteria": "`terraform plan -refresh-only` reports the out-of-band change.",
                "hint": "Modify a resource manually, then run `terraform plan -refresh-only`. This shows reality vs state without proposing config changes.",
                "order": 1,
            },
            {
                "jira_key": "TFD-2",
                "title": "Reconcile drift",
                "description": "Decide per-resource whether to revert reality (apply) or accept it (update config), and reconcile.",
                "acceptance_criteria": "After reconciliation, a normal plan shows no changes.",
                "hint": "Either `terraform apply` to push config back over the drift, or update your HCL to match reality. Goal: a clean, empty plan.",
                "order": 2,
                "depends_on": "TFD-1",
            },
            {
                "jira_key": "TFD-3",
                "title": "Import an unmanaged resource",
                "description": "Bring a manually-created resource under Terraform with an import block (or terraform import).",
                "acceptance_criteria": "The resource appears in state and a subsequent plan shows no changes.",
                "hint": "Write the matching resource block, add an `import { to = ..., id = ... }` block (TF 1.5+), run `terraform plan`/`apply`. Tune HCL until the plan is clean.",
                "order": 3,
            },
            {
                "jira_key": "TFD-4",
                "title": "Rename a resource without recreating it",
                "description": "Rename/refactor a resource address using a moved block so Terraform doesn't destroy and recreate it.",
                "acceptance_criteria": "After the move, plan shows no destroy/create — only the address changed.",
                "hint": "Use a `moved { from = ..., to = ... }` block (or `terraform state mv`). This preserves the underlying resource through a refactor.",
                "order": 4,
            },
            {
                "jira_key": "TFD-5",
                "title": "Remove a resource from management",
                "description": "Stop managing a resource without destroying it using a removed block (or state rm).",
                "acceptance_criteria": "The resource leaves state but still exists in the real environment.",
                "hint": "Use a `removed { from = ..., lifecycle { destroy = false } }` block (TF 1.7+) or `terraform state rm`. Useful when handing a resource to another team/config.",
                "order": 5,
            },
            {
                "jira_key": "TFD-6",
                "title": "Recover from a stuck lock",
                "description": "Simulate an abandoned lock and safely force-unlock the state after confirming no apply is running.",
                "acceptance_criteria": "After force-unlock, operations resume normally without state corruption.",
                "hint": "`terraform force-unlock <LOCK_ID>` — only after verifying no apply is actually in progress, or you risk concurrent writes and corruption.",
                "order": 6,
                "depends_on": "TFD-2",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # ANSIBLE AUTOMATION (slug: ansible) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "ansible",
        "title": "Ansible Fundamentals: Inventory, Ad-hoc & First Playbook",
        "slug": "ansible-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Get hands-on with agentless automation. Build an inventory, run ad-hoc commands, write your "
            "first idempotent playbook with common modules, and use variables and handlers. The base for all "
            "configuration management."
        ),
        "objectives": [
            "Define a static inventory and test connectivity",
            "Run ad-hoc commands with core modules",
            "Write an idempotent playbook with tasks and handlers",
            "Parameterise plays with variables",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "ANS-1",
                "title": "Build an inventory and test it",
                "description": "Create an INI/YAML inventory with a `web` group, then confirm connectivity with the ping module.",
                "acceptance_criteria": "`ansible web -m ping` returns pong for all hosts.",
                "hint": "List hosts under `[web]` in inventory.ini. Test with `ansible -i inventory.ini web -m ping`. SSH must be reachable (key-based).",
                "order": 1,
            },
            {
                "jira_key": "ANS-2",
                "title": "Run ad-hoc commands",
                "description": "Use ad-hoc commands to gather facts and install a package across the web group.",
                "acceptance_criteria": "Facts are returned via setup; a package install ad-hoc reports changed then ok on re-run.",
                "hint": "`ansible web -m setup` gathers facts. `ansible web -m ansible.builtin.package -a 'name=tree state=present' -b` installs (use -b for sudo).",
                "order": 2,
                "depends_on": "ANS-1",
            },
            {
                "jira_key": "ANS-3",
                "title": "Write your first playbook",
                "description": "Author site.yml that installs nginx, deploys an index.html, and ensures the service is running.",
                "acceptance_criteria": "`ansible-playbook site.yml` ends green; nginx serves the page.",
                "hint": "Use modules `package`, `copy`/`template`, and `service`. Run twice — the second run should report 0 changed (idempotent).",
                "order": 3,
                "depends_on": "ANS-1",
            },
            {
                "jira_key": "ANS-4",
                "title": "Add handlers for restarts",
                "description": "Notify a handler to restart nginx only when its config changes.",
                "acceptance_criteria": "Changing the config triggers the restart handler; an unchanged run does not.",
                "hint": "Add `notify: Restart nginx` to the config task and a matching `handlers:` entry. Handlers run once at the end, only if notified.",
                "order": 4,
                "depends_on": "ANS-3",
            },
            {
                "jira_key": "ANS-5",
                "title": "Parameterise with variables",
                "description": "Replace hardcoded values (port, site name) with variables defined at play and group level.",
                "acceptance_criteria": "Changing a group_var changes the rendered config on next run.",
                "hint": "Define defaults in the play `vars:` and overrides in group_vars/web.yml. Reference with `{{ var_name }}` in templates and tasks.",
                "order": 5,
                "depends_on": "ANS-3",
            },
            {
                "jira_key": "ANS-6",
                "title": "Use check mode and verbosity",
                "description": "Run the playbook in check mode (dry run) and with diff to preview changes safely.",
                "acceptance_criteria": "`ansible-playbook site.yml --check --diff` previews changes without applying.",
                "hint": "`--check` is a dry run; `--diff` shows file/template changes. Combine with `-v` for more detail when debugging.",
                "order": 6,
                "depends_on": "ANS-3",
            },
        ],
    },
    {
        "technology_slug": "ansible",
        "title": "Reusable Roles & Ansible Galaxy",
        "slug": "ansible-roles-galaxy",
        "architecture_type": "custom",
        "description": (
            "Structure automation for reuse. Build a role with the standard directory layout, parameterise it "
            "with defaults and variables, template configs, add handlers, and consume a community role from "
            "Galaxy. Roles are how Ansible scales beyond a single playbook."
        ),
        "objectives": [
            "Scaffold a role with the standard layout",
            "Use defaults, vars, templates, and handlers within a role",
            "Apply roles to host groups from a site playbook",
            "Pull and use a role from Ansible Galaxy",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "ANR-1",
                "title": "Scaffold a role",
                "description": "Create a `webserver` role with ansible-galaxy init and review the generated structure.",
                "acceptance_criteria": "roles/webserver has tasks/, handlers/, templates/, defaults/, vars/, meta/.",
                "hint": "`ansible-galaxy init roles/webserver`. Each subdirectory has a purpose; tasks/main.yml is the entrypoint.",
                "order": 1,
            },
            {
                "jira_key": "ANR-2",
                "title": "Move logic into the role",
                "description": "Port the nginx install/config/service tasks into the role's tasks/main.yml.",
                "acceptance_criteria": "A play that just includes the role produces the same result as before.",
                "hint": "Reference the role with `roles: [webserver]` in site.yml. Keep tasks idempotent and ordered.",
                "order": 2,
                "depends_on": "ANR-1",
            },
            {
                "jira_key": "ANR-3",
                "title": "Add defaults and templates",
                "description": "Put tunable values in defaults/main.yml and render nginx.conf from a Jinja2 template.",
                "acceptance_criteria": "Overriding a default at the play level changes the templated config.",
                "hint": "defaults/ are lowest precedence (easy to override). Use templates/nginx.conf.j2 with `{{ }}` and the `template` module.",
                "order": 3,
                "depends_on": "ANR-2",
            },
            {
                "jira_key": "ANR-4",
                "title": "Add role handlers and dependencies",
                "description": "Move the restart handler into the role and declare any role dependencies in meta/main.yml.",
                "acceptance_criteria": "The role's handler fires on config change; declared dependencies run first.",
                "hint": "handlers/main.yml holds the restart. `dependencies:` in meta/main.yml pulls in prerequisite roles automatically.",
                "order": 4,
                "depends_on": "ANR-2",
            },
            {
                "jira_key": "ANR-5",
                "title": "Consume a Galaxy role",
                "description": "Install a community role via a requirements.yml and use it (e.g. a firewall or NTP role).",
                "acceptance_criteria": "`ansible-galaxy install -r requirements.yml` pulls the role and it runs in a play.",
                "hint": "List the role in requirements.yml with a version, install it, then add it to your play. Pin versions for reproducibility.",
                "order": 5,
                "depends_on": "ANR-1",
            },
            {
                "jira_key": "ANR-6",
                "title": "Tag tasks for selective runs",
                "description": "Add tags so you can run just the config or just the install portion of the role.",
                "acceptance_criteria": "`ansible-playbook site.yml --tags config` runs only the tagged tasks.",
                "hint": "Add `tags: [config]` to tasks. Run subsets with `--tags`/`--skip-tags`. Great for fast iteration on one concern.",
                "order": 6,
                "depends_on": "ANR-2",
            },
        ],
    },
    {
        "technology_slug": "ansible",
        "title": "Configure a 3-Tier App with Ansible",
        "slug": "ansible-3tier-config",
        "architecture_type": "3tier",
        "description": (
            "Automate the configuration of a full 3-tier stack across multiple host groups: load balancer, app "
            "servers, and database. Use group_vars, templates, handlers, and orchestration order to bring the "
            "whole environment to a known state idempotently."
        ),
        "objectives": [
            "Model lb/app/db host groups with group_vars",
            "Template per-tier configuration from inventory data",
            "Orchestrate ordered, multi-play execution",
            "Verify idempotency and end-to-end connectivity",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "AN3-1",
                "title": "Model the inventory and groups",
                "description": "Create inventory groups lb, app, db with appropriate hosts and group_vars for each.",
                "acceptance_criteria": "`ansible-inventory --graph` shows the three groups with their hosts.",
                "hint": "Use group_vars/lb.yml, app.yml, db.yml for tier-specific settings. The app group will need the DB host and the lb will need the app hosts.",
                "order": 1,
            },
            {
                "jira_key": "AN3-2",
                "title": "Configure the database tier",
                "description": "Write a play/role that installs PostgreSQL, creates the app DB/user, and opens access to the app subnet.",
                "acceptance_criteria": "The DB accepts connections from the app tier with the created credentials.",
                "hint": "Use the postgresql modules (or package + templates for pg_hba.conf). Restrict pg_hba to the app hosts, not 0.0.0.0/0.",
                "order": 2,
                "depends_on": "AN3-1",
            },
            {
                "jira_key": "AN3-3",
                "title": "Configure the app tier",
                "description": "Deploy the app to all app hosts with DB connection settings templated from group_vars.",
                "acceptance_criteria": "Each app host runs the service and connects to the DB.",
                "hint": "Template the app config with `{{ db_host }}` from group_vars. Use a handler to restart the app when config changes.",
                "order": 3,
                "depends_on": "AN3-2",
            },
            {
                "jira_key": "AN3-4",
                "title": "Configure the load balancer",
                "description": "Generate the LB config from the app group membership using a loop over hostvars.",
                "acceptance_criteria": "The LB config lists every app host automatically from inventory.",
                "hint": "Loop over `groups['app']` in the template to emit upstream entries. Adding an app host to inventory should add it to the LB on next run.",
                "order": 4,
                "depends_on": "AN3-3",
            },
            {
                "jira_key": "AN3-5",
                "title": "Orchestrate the full run",
                "description": "Compose a site.yml that runs db → app → lb in the correct order in one command.",
                "acceptance_criteria": "`ansible-playbook site.yml` configures all three tiers end to end.",
                "hint": "Sequence plays by group in site.yml (db play first, then app, then lb). Use `serial` if you need rolling app updates.",
                "order": 5,
                "depends_on": "AN3-4",
            },
            {
                "jira_key": "AN3-6",
                "title": "Verify idempotency",
                "description": "Run site.yml twice and confirm the second run makes zero changes.",
                "acceptance_criteria": "The second `ansible-playbook` run reports changed=0 across all hosts.",
                "hint": "Non-idempotent tasks (command/shell without guards) are the usual culprits. Add `creates`/`changed_when` or switch to proper modules.",
                "order": 6,
                "depends_on": "AN3-5",
            },
            {
                "jira_key": "AN3-7",
                "title": "Validate end-to-end",
                "description": "Add a verification play (uri module) that confirms a request through the LB reaches the app and DB.",
                "acceptance_criteria": "An assert/uri task confirms a 200 response through the full stack.",
                "hint": "Use the `uri` module against the LB and `assert` on status 200. Fail the play loudly if the smoke test doesn't pass.",
                "order": 7,
                "depends_on": "AN3-5",
            },
        ],
    },
    {
        "technology_slug": "ansible",
        "title": "Secrets, Vault & Dynamic Inventory",
        "slug": "ansible-vault-dynamic-inventory",
        "architecture_type": "custom",
        "description": (
            "Make automation secure and cloud-ready. Encrypt secrets with Ansible Vault, manage per-env vaulted "
            "variables, and replace static inventories with a dynamic inventory sourced from a cloud/CMDB. "
            "Essential for production-grade Ansible."
        ),
        "objectives": [
            "Encrypt and edit secrets with Ansible Vault",
            "Mix vaulted and plaintext variables cleanly",
            "Drive runs from a dynamic inventory source",
            "Limit and target runs safely in production",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "ANV-1",
                "title": "Encrypt a secrets file",
                "description": "Create group_vars/all/vault.yml holding the DB password and encrypt it with ansible-vault.",
                "acceptance_criteria": "`ansible-vault view vault.yml` shows the secret; the file on disk is ciphertext.",
                "hint": "`ansible-vault create group_vars/all/vault.yml`. Reference vaulted vars from plaintext vars to keep templates clean.",
                "order": 1,
            },
            {
                "jira_key": "ANV-2",
                "title": "Run plays with a vault password",
                "description": "Run a playbook that consumes the vaulted secret using a vault password file or prompt.",
                "acceptance_criteria": "The play decrypts and uses the secret without printing it in logs.",
                "hint": "Use `--vault-password-file` or `--ask-vault-pass`. Mark tasks `no_log: true` where secrets could leak into output.",
                "order": 2,
                "depends_on": "ANV-1",
            },
            {
                "jira_key": "ANV-3",
                "title": "Separate secrets per environment",
                "description": "Maintain distinct vaulted files for dev and prod and select the right one per run.",
                "acceptance_criteria": "Dev and prod runs use different secrets sourced from their own vault files.",
                "hint": "Keep group_vars/{dev,prod}/vault.yml. Use multiple vault IDs (`--vault-id dev@prompt`) if they need different passwords.",
                "order": 3,
                "depends_on": "ANV-1",
            },
            {
                "jira_key": "ANV-4",
                "title": "Configure a dynamic inventory",
                "description": "Replace the static inventory with a dynamic inventory plugin sourced from cloud/CMDB data.",
                "acceptance_criteria": "`ansible-inventory --graph` builds groups from the dynamic source, not a static file.",
                "hint": "Enable an inventory plugin (e.g. cloud provider) via an inventory yaml. Hosts are grouped automatically by tags/attributes.",
                "order": 4,
            },
            {
                "jira_key": "ANV-5",
                "title": "Group hosts by tags",
                "description": "Use keyed_groups in the dynamic inventory to build groups from instance tags (role=web, etc).",
                "acceptance_criteria": "Hosts tagged role=web land in a `web` group automatically.",
                "hint": "Configure `keyed_groups` in the inventory plugin config. Your plays then target these auto-generated groups.",
                "order": 5,
                "depends_on": "ANV-4",
            },
            {
                "jira_key": "ANV-6",
                "title": "Limit and check before prod runs",
                "description": "Use --limit and --check to scope and preview a production run safely.",
                "acceptance_criteria": "A targeted dry run touches only the intended hosts with no changes applied.",
                "hint": "`ansible-playbook site.yml --limit web --check --diff`. Always scope blast radius and dry-run before applying to prod.",
                "order": 6,
                "depends_on": "ANV-4",
            },
        ],
    },
    {
        "technology_slug": "ansible",
        "title": "Day-2 Operations: Rolling Updates & Patch Automation",
        "slug": "ansible-rolling-updates-patching",
        "architecture_type": "custom",
        "description": (
            "Operate a fleet without downtime. Build a zero-downtime rolling update with serial batches and LB "
            "draining, automate OS patching with reboots and health gates, and add pre/post verification. This "
            "is how teams keep services up while continuously changing them."
        ),
        "objectives": [
            "Perform rolling updates with serial batching",
            "Drain and re-add nodes at the load balancer",
            "Automate patching with controlled reboots",
            "Gate each batch on health checks",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "AND-1",
                "title": "Batch the fleet with serial",
                "description": "Configure the app play to update one batch at a time using serial.",
                "acceptance_criteria": "The play updates hosts in batches, not all at once.",
                "hint": "Set `serial: 1` (or `serial: '25%'`) on the play. This caps how many hosts change simultaneously.",
                "order": 1,
            },
            {
                "jira_key": "AND-2",
                "title": "Drain at the load balancer",
                "description": "Before updating a host, mark it out of service at the LB; re-enable it after.",
                "acceptance_criteria": "Hosts are drained before update and re-added after, so users never hit a half-updated node.",
                "hint": "Delegate an LB API/config task to the load balancer (`delegate_to`) to disable the host, update, then re-enable. Use pre_tasks/post_tasks.",
                "order": 2,
                "depends_on": "AND-1",
            },
            {
                "jira_key": "AND-3",
                "title": "Health-gate each batch",
                "description": "After updating a batch, verify health before proceeding to the next batch; abort on failure.",
                "acceptance_criteria": "A failing health check stops the rollout instead of continuing.",
                "hint": "Use the `uri` module + `until`/`retries` to wait for healthy, then `assert`. With serial, a failed batch halts the play (respect `max_fail_percentage`).",
                "order": 3,
                "depends_on": "AND-2",
            },
            {
                "jira_key": "AND-4",
                "title": "Automate OS patching",
                "description": "Write a patch play that updates all packages and detects whether a reboot is required.",
                "acceptance_criteria": "The play applies updates and flags hosts needing a reboot.",
                "hint": "Use the package module with `state=latest` (or `dnf upgrade`). Check `/var/run/reboot-required` or `dnf needs-restarting -r` to decide on reboot.",
                "order": 4,
            },
            {
                "jira_key": "AND-5",
                "title": "Reboot safely and wait",
                "description": "Reboot hosts that need it (within the serial batch) and wait for them to come back before continuing.",
                "acceptance_criteria": "Hosts reboot one batch at a time and the play waits for SSH/health to return.",
                "hint": "Use the `reboot` module (it waits for the host to return) combined with serial so only one batch reboots at a time.",
                "order": 5,
                "depends_on": "AND-4",
            },
            {
                "jira_key": "AND-6",
                "title": "Add pre/post verification and reporting",
                "description": "Capture versions before/after and produce a summary of what changed across the fleet.",
                "acceptance_criteria": "A post-run summary shows per-host before/after state and any failures.",
                "hint": "Register command output before and after, then use a `debug`/template task to emit a report. `--diff` and callback plugins help too.",
                "order": 6,
                "depends_on": "AND-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # NETWORKING (slug: networking) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "networking",
        "title": "Networking Fundamentals: IP, Subnets & Connectivity",
        "slug": "networking-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Build a rock-solid foundation in TCP/IP. Read interface config, plan subnets with CIDR, test "
            "reachability layer by layer, inspect the routing table, and resolve names. The diagnostic "
            "muscle memory every engineer needs."
        ),
        "objectives": [
            "Inspect interfaces, addresses, and the routing table",
            "Plan and reason about subnets with CIDR",
            "Diagnose connectivity layer by layer",
            "Resolve names and inspect sockets",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "NET-1",
                "title": "Inspect interfaces and addresses",
                "description": "Identify the host's interfaces, IP addresses, MACs, and link state.",
                "acceptance_criteria": "You can state each interface's IP/CIDR and whether it is UP.",
                "hint": "Use `ip addr show` and `ip -br link`. The /NN after the IP is the prefix length; UP/DOWN is the link state.",
                "order": 1,
            },
            {
                "jira_key": "NET-2",
                "title": "Plan a subnet",
                "description": "Given 192.168.10.0/24, split it into four equal subnets and identify network/broadcast/usable ranges.",
                "acceptance_criteria": "You can list the four /26 subnets with their first/last usable hosts.",
                "hint": "/24 → four /26s (64 addresses each). Network and broadcast are unusable; usable hosts are everything between.",
                "order": 2,
            },
            {
                "jira_key": "NET-3",
                "title": "Test connectivity layer by layer",
                "description": "Diagnose reachability to a remote host: link, ICMP, then a TCP port.",
                "acceptance_criteria": "You can show L2/L3 reachability with ping and L4 with a port check.",
                "hint": "`ping` tests L3/ICMP; `ping` your gateway first. For L4 use `nc -zv host port` or `curl`. Isolate where it breaks.",
                "order": 3,
            },
            {
                "jira_key": "NET-4",
                "title": "Read and trace the routing table",
                "description": "Examine the routing table, identify the default gateway, and trace the path to an external host.",
                "acceptance_criteria": "You can identify the default route and show the hop-by-hop path.",
                "hint": "`ip route` shows routes; the `default via` line is your gateway. `traceroute`/`tracepath` shows the hops.",
                "order": 4,
            },
            {
                "jira_key": "NET-5",
                "title": "Resolve names with DNS",
                "description": "Resolve a hostname, query a specific record type, and identify the resolver in use.",
                "acceptance_criteria": "You can resolve A and MX records and name the configured resolver.",
                "hint": "Use `dig A example.com`, `dig MX example.com`. Check /etc/resolv.conf or `resolvectl status` for the active resolver.",
                "order": 5,
            },
            {
                "jira_key": "NET-6",
                "title": "Inspect listening sockets",
                "description": "List listening TCP/UDP sockets and map them to processes.",
                "acceptance_criteria": "`ss -tulnp` shows listeners with their owning processes.",
                "hint": "`ss -tulnp` (t=tcp, u=udp, l=listening, n=numeric, p=process). This is the modern replacement for netstat.",
                "order": 6,
            },
        ],
    },
    {
        "technology_slug": "networking",
        "title": "DNS Server Build & Troubleshooting",
        "slug": "networking-dns-build",
        "architecture_type": "custom",
        "description": (
            "Own DNS end to end. Stand up an authoritative zone, configure forward and reverse lookups, set up "
            "a caching resolver, secure the server, and debug resolution failures methodically. DNS is behind "
            "more outages than any other single service."
        ),
        "objectives": [
            "Configure an authoritative forward zone",
            "Add reverse (PTR) resolution",
            "Run a caching/forwarding resolver",
            "Diagnose resolution failures with dig",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "DNS-1",
                "title": "Install and start the DNS server",
                "description": "Install BIND (named), start it, and confirm it answers on port 53.",
                "acceptance_criteria": "`dig @localhost version.bind chaos txt` (or any query) gets a response from the server.",
                "hint": "Install `bind`/`bind9`, enable named, and confirm it listens with `ss -ulnp | grep :53`. Open 53/udp+tcp in the firewall.",
                "order": 1,
            },
            {
                "jira_key": "DNS-2",
                "title": "Create a forward zone",
                "description": "Define an authoritative zone lab.local with A records for a few hosts.",
                "acceptance_criteria": "`dig @localhost web.lab.local` returns the configured A record.",
                "hint": "Add a zone clause in named.conf and a zone file with SOA, NS, and A records. Bump the SOA serial on every edit.",
                "order": 2,
                "depends_on": "DNS-1",
            },
            {
                "jira_key": "DNS-3",
                "title": "Add a reverse zone",
                "description": "Create a reverse (in-addr.arpa) zone so IPs resolve back to names.",
                "acceptance_criteria": "`dig @localhost -x <ip>` returns the matching PTR record.",
                "hint": "Create a zone for e.g. 10.168.192.in-addr.arpa with PTR records. Forward and reverse should agree.",
                "order": 3,
                "depends_on": "DNS-2",
            },
            {
                "jira_key": "DNS-4",
                "title": "Configure forwarding/caching",
                "description": "Configure the resolver to forward unknown queries upstream and cache answers.",
                "acceptance_criteria": "External names resolve through the server and a repeat query is served from cache.",
                "hint": "Set `forwarders { 1.1.1.1; };` and allow recursion only from trusted clients. A second query for the same name should be faster (cached).",
                "order": 4,
                "depends_on": "DNS-1",
            },
            {
                "jira_key": "DNS-5",
                "title": "Validate config and zones",
                "description": "Use named-checkconf and named-checkzone to validate before reloading.",
                "acceptance_criteria": "Both check tools pass; reload applies the changes.",
                "hint": "`named-checkconf` validates the config; `named-checkzone lab.local /path/zone` validates the zone file. Reload with `rndc reload`.",
                "order": 5,
                "depends_on": "DNS-2",
            },
            {
                "jira_key": "DNS-6",
                "title": "Troubleshoot a resolution failure",
                "description": "Given a broken record/serial, diagnose with dig +trace and the query log, then fix it.",
                "acceptance_criteria": "You identify the cause (stale serial, typo, NXDOMAIN) and resolution works.",
                "hint": "`dig +trace name` follows delegation from the root. Enable the query log, check `journalctl -u named`. A forgotten serial bump is a classic cause of stale answers.",
                "order": 6,
                "depends_on": "DNS-2",
            },
        ],
    },
    {
        "technology_slug": "networking",
        "title": "Firewall & Network Security",
        "slug": "networking-firewall-security",
        "architecture_type": "custom",
        "description": (
            "Control traffic deliberately. Build a default-deny firewall, allow only required services, set up "
            "NAT/port-forwarding, rate-limit to blunt abuse, and log drops for visibility. The network-layer "
            "security baseline."
        ),
        "objectives": [
            "Implement a default-deny posture",
            "Allow only required inbound services",
            "Configure NAT and port forwarding",
            "Rate-limit and log dropped traffic",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "FW-1",
                "title": "Establish default-deny",
                "description": "Set the default policy to drop inbound while keeping established/related and loopback allowed.",
                "acceptance_criteria": "New unsolicited inbound is dropped; existing connections and loopback still work.",
                "hint": "With nftables/iptables, set the input policy to drop, then allow `ct state established,related` and the loopback interface first so you don't lock yourself out.",
                "order": 1,
            },
            {
                "jira_key": "FW-2",
                "title": "Allow required services",
                "description": "Permit inbound SSH (22) and HTTPS (443) only, from the intended sources.",
                "acceptance_criteria": "22 and 443 are reachable; other ports are filtered.",
                "hint": "Add explicit accept rules for tcp/22 and tcp/443. Scope SSH to a management CIDR if possible. Verify with `nmap`/`nc` from outside.",
                "order": 2,
                "depends_on": "FW-1",
            },
            {
                "jira_key": "FW-3",
                "title": "Configure NAT (masquerade)",
                "description": "Set up source NAT so an internal subnet can reach the internet through this host.",
                "acceptance_criteria": "Internal hosts can reach external addresses via the gateway.",
                "hint": "Enable `net.ipv4.ip_forward=1` and add a masquerade rule on the egress interface in the nat/postrouting chain.",
                "order": 3,
                "depends_on": "FW-1",
            },
            {
                "jira_key": "FW-4",
                "title": "Add a port-forward (DNAT)",
                "description": "Forward inbound traffic on a public port to an internal host:port.",
                "acceptance_criteria": "Hitting the gateway's port reaches the internal service.",
                "hint": "Add a DNAT rule in prerouting mapping the external port to the internal host:port, and ensure the forward chain allows it.",
                "order": 4,
                "depends_on": "FW-3",
            },
            {
                "jira_key": "FW-5",
                "title": "Rate-limit to blunt abuse",
                "description": "Rate-limit new SSH connections to slow brute-force attempts.",
                "acceptance_criteria": "Rapid repeated SSH connection attempts from one source are throttled.",
                "hint": "Use a connection-rate match (e.g. nft `limit rate` or iptables `recent`/`hashlimit`) on new tcp/22 connections.",
                "order": 5,
                "depends_on": "FW-2",
            },
            {
                "jira_key": "FW-6",
                "title": "Log dropped packets",
                "description": "Add logging for dropped inbound packets so you can audit what's being blocked.",
                "acceptance_criteria": "Dropped packets generate log entries with a recognisable prefix.",
                "hint": "Add a log rule just before the final drop with a prefix like 'FW-DROP: '. Check `journalctl -k` or your firewall log target. Don't log everything — rate-limit the log too.",
                "order": 6,
                "depends_on": "FW-1",
            },
        ],
    },
    {
        "technology_slug": "networking",
        "title": "VLANs, Routing & Inter-Subnet Connectivity",
        "slug": "networking-vlans-routing",
        "architecture_type": "custom",
        "description": (
            "Segment and route a network. Create VLAN interfaces, configure static and policy routing between "
            "subnets, build a DHCP service, and verify isolation and reachability. Core skills for designing "
            "segmented enterprise networks."
        ),
        "objectives": [
            "Create and address VLAN sub-interfaces",
            "Route between subnets with static routes",
            "Serve addresses with DHCP per subnet",
            "Verify segmentation and inter-VLAN reachability",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 4,
        "tasks": [
            {
                "jira_key": "VLN-1",
                "title": "Create VLAN interfaces",
                "description": "Create two tagged VLAN sub-interfaces (e.g. VLAN 10 and 20) on the trunk interface and address them.",
                "acceptance_criteria": "`ip -d link show` reveals the VLAN interfaces with their tags and IPs.",
                "hint": "Use `ip link add link eth0 name eth0.10 type vlan id 10` then assign an IP. The switch port must be a trunk carrying those VLANs.",
                "order": 1,
            },
            {
                "jira_key": "VLN-2",
                "title": "Enable routing between VLANs",
                "description": "Turn on IP forwarding so the host can route between VLAN 10 and VLAN 20.",
                "acceptance_criteria": "A host on VLAN 10 can reach a host on VLAN 20 through this router.",
                "hint": "Set `net.ipv4.ip_forward=1`. With both VLAN interfaces addressed, the host routes between the connected subnets automatically.",
                "order": 2,
                "depends_on": "VLN-1",
            },
            {
                "jira_key": "VLN-3",
                "title": "Add a static route",
                "description": "Add a static route to a non-directly-connected subnet via a next-hop gateway.",
                "acceptance_criteria": "`ip route` shows the static route and traffic to that subnet uses it.",
                "hint": "`ip route add 10.30.0.0/24 via <next-hop>`. Persist it in your network config so it survives reboot.",
                "order": 3,
                "depends_on": "VLN-2",
            },
            {
                "jira_key": "VLN-4",
                "title": "Serve DHCP per VLAN",
                "description": "Configure a DHCP server with a scope for each VLAN subnet.",
                "acceptance_criteria": "Clients on each VLAN receive an address from the correct scope with the right gateway.",
                "hint": "Define a subnet/pool per VLAN in dhcpd.conf with the matching router (gateway) option. The DHCP server must have an interface in each subnet (or use a relay).",
                "order": 4,
                "depends_on": "VLN-2",
            },
            {
                "jira_key": "VLN-5",
                "title": "Enforce inter-VLAN policy",
                "description": "Add firewall rules so VLAN 10 can reach VLAN 20 services but not vice versa.",
                "acceptance_criteria": "Allowed direction works; the blocked direction is filtered.",
                "hint": "Use the forward chain with rules keyed on input/output VLAN interfaces. Segmentation without policy is just plumbing — the rules make it security.",
                "order": 5,
                "depends_on": "VLN-3",
            },
            {
                "jira_key": "VLN-6",
                "title": "Verify with traceroute and captures",
                "description": "Confirm the routed path with traceroute and capture VLAN-tagged frames to prove tagging.",
                "acceptance_criteria": "Traceroute shows the router hop; a capture shows 802.1Q tags on the trunk.",
                "hint": "`traceroute` from VLAN 10 to VLAN 20 shows the router hop. `tcpdump -e -i eth0 vlan` shows the 802.1Q tag on tagged frames.",
                "order": 6,
                "depends_on": "VLN-4",
            },
        ],
    },
    {
        "technology_slug": "networking",
        "title": "Load Balancing, TLS & High Availability",
        "slug": "networking-loadbalancing-ha",
        "architecture_type": "custom",
        "description": (
            "Make a service fast and resilient at the network edge. Build an L4/L7 load balancer, terminate "
            "TLS, add health checks, and pair load balancers with a virtual IP for failover. This is the "
            "production edge that keeps services online."
        ),
        "objectives": [
            "Load balance across backends (L4 and L7)",
            "Terminate TLS at the edge",
            "Health-check and eject failed backends",
            "Provide HA with a floating virtual IP",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "LB-1",
                "title": "Set up an L4 load balancer",
                "description": "Configure HAProxy (or equivalent) to balance TCP traffic across two backends.",
                "acceptance_criteria": "Connections are distributed across both backends.",
                "hint": "Define a `frontend` bound to a port and a `backend` with two `server` lines. Mode tcp for L4. Verify distribution with repeated connections.",
                "order": 1,
            },
            {
                "jira_key": "LB-2",
                "title": "Switch to L7 with routing",
                "description": "Move to HTTP (L7) mode and route by path/host to different backend pools.",
                "acceptance_criteria": "Requests to different paths/hosts hit the correct backend pool.",
                "hint": "Use mode http with `acl` and `use_backend` rules keyed on path or Host header. L7 lets you route and inspect HTTP.",
                "order": 2,
                "depends_on": "LB-1",
            },
            {
                "jira_key": "LB-3",
                "title": "Add health checks",
                "description": "Configure active health checks so failed backends are removed from rotation automatically.",
                "acceptance_criteria": "Stopping a backend removes it from rotation; restarting re-adds it.",
                "hint": "Add `option httpchk GET /health` and `check` on each server. Watch the HAProxy stats page to see backends go DOWN/UP.",
                "order": 3,
                "depends_on": "LB-2",
            },
            {
                "jira_key": "LB-4",
                "title": "Terminate TLS at the edge",
                "description": "Add HTTPS termination with a certificate and redirect HTTP to HTTPS.",
                "acceptance_criteria": "HTTPS serves with the cert; HTTP redirects to HTTPS; backends receive plain HTTP.",
                "hint": "Bind the frontend with `ssl crt /path/bundle.pem`. Add an HTTP frontend that 301-redirects to HTTPS. Pass `X-Forwarded-Proto` to backends.",
                "order": 4,
                "depends_on": "LB-2",
            },
            {
                "jira_key": "LB-5",
                "title": "Add a second LB and a virtual IP",
                "description": "Run a second load balancer and share a floating virtual IP between them with keepalived (VRRP).",
                "acceptance_criteria": "The VIP is held by the active LB and both LBs are configured identically.",
                "hint": "Install keepalived, configure a VRRP instance with the VIP, a priority per node, and a shared auth. The higher-priority node is MASTER.",
                "order": 5,
                "depends_on": "LB-3",
            },
            {
                "jira_key": "LB-6",
                "title": "Validate failover",
                "description": "Stop the active LB and confirm the VIP fails over to the standby with minimal disruption.",
                "acceptance_criteria": "When the active LB stops, the standby takes the VIP and traffic continues.",
                "hint": "Stop keepalived/the LB on MASTER and watch the VIP move (`ip addr` on the backup). Add a track_script so the VIP also moves if HAProxy itself dies.",
                "order": 6,
                "depends_on": "LB-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # SECURITY (slug: security) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "security",
        "title": "Security Fundamentals: Users, Keys & Least Privilege",
        "slug": "security-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Build the security mindset from the ground up. Manage identities and sudo, replace passwords with "
            "SSH keys, apply least-privilege file permissions, and reason about the CIA triad as you go. The "
            "foundation every other security project rests on."
        ),
        "objectives": [
            "Manage users, groups, and least-privilege sudo",
            "Authenticate with SSH keys instead of passwords",
            "Apply correct file permissions and ownership",
            "Reason about confidentiality, integrity, and availability",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "SEC-1",
                "title": "Create least-privilege accounts",
                "description": "Create a service account with no login shell and an admin account with scoped sudo.",
                "acceptance_criteria": "The service account cannot log in interactively; the admin has only the sudo it needs.",
                "hint": "Service accounts use `--shell /usr/sbin/nologin`. Scope sudo via a /etc/sudoers.d/ file granting specific commands, not ALL.",
                "order": 1,
            },
            {
                "jira_key": "SEC-2",
                "title": "Set up SSH key authentication",
                "description": "Generate an ed25519 key pair, install the public key, and log in without a password.",
                "acceptance_criteria": "Key-based SSH login works for the admin account.",
                "hint": "`ssh-keygen -t ed25519`. Install with `ssh-copy-id` or by appending to ~/.ssh/authorized_keys (chmod 600). Keys beat passwords every time.",
                "order": 2,
                "depends_on": "SEC-1",
            },
            {
                "jira_key": "SEC-3",
                "title": "Disable password and root SSH",
                "description": "Turn off password auth and root login in sshd once key login is confirmed working.",
                "acceptance_criteria": "sshd rejects password and root logins; key login still works.",
                "hint": "Set PasswordAuthentication no and PermitRootLogin no. ALWAYS verify your key login in a second session before reloading sshd.",
                "order": 3,
                "depends_on": "SEC-2",
            },
            {
                "jira_key": "SEC-4",
                "title": "Apply least-privilege permissions",
                "description": "Lock down a secrets directory so only the owner can read it and audit world-writable files.",
                "acceptance_criteria": "The secrets dir is 700; no unexpected world-writable files remain.",
                "hint": "`chmod 700` the directory, 600 the files. Audit with `find / -perm -0002 -type f 2>/dev/null` for world-writable files.",
                "order": 4,
            },
            {
                "jira_key": "SEC-5",
                "title": "Set password and lockout policy",
                "description": "Enforce password complexity and account lockout after repeated failures.",
                "acceptance_criteria": "Weak passwords are rejected; accounts lock after N failed logins.",
                "hint": "Configure pam_pwquality (minlen/minclass) and pam_faillock (deny/unlock_time). Test by attempting a weak password and failed logins.",
                "order": 5,
            },
            {
                "jira_key": "SEC-6",
                "title": "Reason about the threat model",
                "description": "Document the assets, threats, and the CIA properties your controls protect for this host.",
                "acceptance_criteria": "A short threat model maps each control to confidentiality/integrity/availability.",
                "hint": "List what you're protecting, from whom, and which CIA property each control supports. Security work without a threat model is guessing.",
                "order": 6,
            },
        ],
    },
    {
        "technology_slug": "security",
        "title": "TLS/PKI: Certificates, CAs & mTLS",
        "slug": "security-tls-pki",
        "architecture_type": "custom",
        "description": (
            "Master the cryptography behind HTTPS. Run your own CA, issue and trust server certificates, serve "
            "HTTPS with a strong config, automate renewal, and enforce mutual TLS. PKI underpins nearly all "
            "secure communication."
        ),
        "objectives": [
            "Operate a private Certificate Authority",
            "Issue, sign, and trust server certificates",
            "Serve HTTPS with a hardened TLS configuration",
            "Enforce client authentication with mTLS",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "PKI-1",
                "title": "Create a private CA",
                "description": "Generate a CA private key and self-signed root certificate.",
                "acceptance_criteria": "A CA key and root cert exist; the cert shows CA:TRUE.",
                "hint": "`openssl genrsa`/`genpkey` for the key, then `openssl req -x509` for the root. Keep the CA key offline/protected — it signs everything.",
                "order": 1,
            },
            {
                "jira_key": "PKI-2",
                "title": "Issue a server certificate",
                "description": "Create a CSR for a server, sign it with the CA, and include a SubjectAltName.",
                "acceptance_criteria": "The signed cert verifies against the CA and lists the correct SAN.",
                "hint": "Generate a key + CSR with a SAN (`subjectAltName=DNS:web.lab.local`), sign with `openssl x509 -req -CA`. Modern clients require SAN, not just CN.",
                "order": 2,
                "depends_on": "PKI-1",
            },
            {
                "jira_key": "PKI-3",
                "title": "Trust the CA and verify the chain",
                "description": "Install the CA into the system trust store and verify the server cert chains to it.",
                "acceptance_criteria": "`openssl verify -CAfile ca.pem server.pem` returns OK.",
                "hint": "Copy the CA to the trust anchors dir and run `update-ca-trust`/`update-ca-certificates`. Verify the chain with openssl verify.",
                "order": 3,
                "depends_on": "PKI-2",
            },
            {
                "jira_key": "PKI-4",
                "title": "Serve hardened HTTPS",
                "description": "Configure a web server to serve HTTPS with TLS 1.2+ only and strong ciphers.",
                "acceptance_criteria": "`openssl s_client` shows TLS 1.2/1.3 with the issued cert; weak protocols are refused.",
                "hint": "Disable TLS<1.2, set a modern cipher suite, enable HSTS. Test with `openssl s_client -connect host:443` and check the negotiated protocol.",
                "order": 4,
                "depends_on": "PKI-3",
            },
            {
                "jira_key": "PKI-5",
                "title": "Automate renewal",
                "description": "Add a renewal mechanism (timer/cron or ACME) so certs rotate before expiry.",
                "acceptance_criteria": "A scheduled job renews/reloads certs ahead of expiry without manual steps.",
                "hint": "For public certs use certbot/ACME with a deploy hook to reload. For internal, script re-issuance from the CA on a timer. Alert before expiry.",
                "order": 5,
                "depends_on": "PKI-4",
            },
            {
                "jira_key": "PKI-6",
                "title": "Enforce mutual TLS",
                "description": "Require clients to present a CA-signed certificate to access a protected endpoint.",
                "acceptance_criteria": "Requests without a valid client cert are rejected; valid ones succeed.",
                "hint": "Set the server to require client certs (`ssl_verify_client on` / `verify required`) and trust your CA. Issue a client cert and test with `curl --cert`.",
                "order": 6,
                "depends_on": "PKI-2",
            },
        ],
    },
    {
        "technology_slug": "security",
        "title": "Web App Security: OWASP Top 10 Defense",
        "slug": "security-owasp-web-defense",
        "architecture_type": "custom",
        "description": (
            "Find and fix the vulnerabilities that actually get apps breached. Work through injection, broken "
            "auth, XSS, access control, and misconfiguration on a deliberately vulnerable app, then harden it. "
            "Hands-on application security."
        ),
        "objectives": [
            "Exploit and fix SQL injection",
            "Fix broken authentication and session handling",
            "Prevent XSS and CSRF",
            "Enforce access control and secure configuration",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "OWA-1",
                "title": "Exploit and fix SQL injection",
                "description": "Demonstrate a SQLi on a login form, then fix it with parameterised queries.",
                "acceptance_criteria": "The injection no longer works after switching to parameterised queries.",
                "hint": "Show `' OR '1'='1` bypassing auth. Fix by using bound parameters/prepared statements — never string-concatenate SQL.",
                "order": 1,
            },
            {
                "jira_key": "OWA-2",
                "title": "Fix broken authentication",
                "description": "Add rate limiting, secure password hashing, and proper session expiry to the login flow.",
                "acceptance_criteria": "Passwords are hashed (bcrypt/argon2), logins are rate-limited, and sessions expire.",
                "hint": "Hash with bcrypt/argon2 (never plaintext/MD5). Add login throttling and short, rotating session tokens. Set Secure/HttpOnly/SameSite cookies.",
                "order": 2,
            },
            {
                "jira_key": "OWA-3",
                "title": "Prevent stored and reflected XSS",
                "description": "Find an XSS sink, then fix it with output encoding and a Content-Security-Policy.",
                "acceptance_criteria": "Injected scripts no longer execute; a CSP header is present.",
                "hint": "Context-encode output (HTML/JS/attr). Add a strict `Content-Security-Policy`. Prefer framework auto-escaping over manual sanitisation.",
                "order": 3,
            },
            {
                "jira_key": "OWA-4",
                "title": "Add CSRF protection",
                "description": "Protect state-changing endpoints with anti-CSRF tokens and SameSite cookies.",
                "acceptance_criteria": "A forged cross-site POST is rejected; legitimate requests with the token succeed.",
                "hint": "Issue a per-session CSRF token and validate it on POST/PUT/DELETE. SameSite=Lax/Strict cookies add defense in depth.",
                "order": 4,
            },
            {
                "jira_key": "OWA-5",
                "title": "Enforce access control (IDOR)",
                "description": "Fix an insecure direct object reference so users can't access others' records by changing an ID.",
                "acceptance_criteria": "Requesting another user's object id returns 403/404, not their data.",
                "hint": "Check ownership/authorisation server-side on every object access — never trust the client-supplied id alone. Deny by default.",
                "order": 5,
            },
            {
                "jira_key": "OWA-6",
                "title": "Harden security headers and config",
                "description": "Add HSTS, X-Content-Type-Options, frame protections, and remove verbose errors/banners.",
                "acceptance_criteria": "Security headers are present; stack traces and version banners are not exposed.",
                "hint": "Add HSTS, X-Content-Type-Options: nosniff, X-Frame-Options/frame-ancestors. Turn off debug mode and server version disclosure in prod.",
                "order": 6,
            },
            {
                "jira_key": "OWA-7",
                "title": "Scan dependencies for known CVEs",
                "description": "Run a dependency vulnerability scan and remediate vulnerable libraries.",
                "acceptance_criteria": "The scan reports no unaddressed high/critical vulnerable dependencies.",
                "hint": "Use the language's audit tool (npm audit, pip-audit, etc.). Upgrade or replace vulnerable packages; pin versions and re-scan in CI.",
                "order": 7,
            },
        ],
    },
    {
        "technology_slug": "security",
        "title": "Intrusion Detection, Logging & Incident Response",
        "slug": "security-ids-logging-ir",
        "architecture_type": "custom",
        "description": (
            "Detect and respond to attacks. Centralise logs, deploy file-integrity and intrusion detection, "
            "add automated blocking for brute force, and run an incident-response playbook from detection to "
            "containment. Blue-team operations end to end."
        ),
        "objectives": [
            "Centralise and protect logs",
            "Deploy file-integrity and host intrusion detection",
            "Automatically block brute-force sources",
            "Execute an incident-response playbook",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 4,
        "tasks": [
            {
                "jira_key": "IR-1",
                "title": "Centralise system logs",
                "description": "Forward logs to a central collector and ensure timestamps are consistent (NTP).",
                "acceptance_criteria": "Logs from the host arrive at the central collector with correct, synced timestamps.",
                "hint": "Configure rsyslog/journald forwarding to a collector. Ensure NTP/chrony is synced — correlation across hosts needs accurate time.",
                "order": 1,
            },
            {
                "jira_key": "IR-2",
                "title": "Deploy file integrity monitoring",
                "description": "Install AIDE/Tripwire, build a baseline, and detect a tampered system file.",
                "acceptance_criteria": "Modifying a watched file is reported on the next integrity check.",
                "hint": "Initialise the AIDE database as a baseline, store it read-only, then `aide --check` after changes. A changed binary should be flagged.",
                "order": 2,
            },
            {
                "jira_key": "IR-3",
                "title": "Add host intrusion detection",
                "description": "Enable auditd rules (or an HIDS) to watch sensitive files and privileged actions.",
                "acceptance_criteria": "Access to sensitive files and privilege escalations generate alerts/events.",
                "hint": "Add auditd watches on /etc/shadow, sudoers, and execve of privileged binaries. Ship these events to the central collector.",
                "order": 3,
                "depends_on": "IR-1",
            },
            {
                "jira_key": "IR-4",
                "title": "Auto-block brute force",
                "description": "Deploy fail2ban to ban IPs that repeatedly fail SSH/web auth.",
                "acceptance_criteria": "Repeated failed logins from an IP result in a temporary firewall ban.",
                "hint": "Enable the sshd jail in fail2ban with a findtime/maxretry/bantime. Confirm bans with `fail2ban-client status sshd` and the firewall.",
                "order": 4,
            },
            {
                "jira_key": "IR-5",
                "title": "Detect an attack from logs",
                "description": "Given suspicious activity, correlate logs to identify the source, technique, and affected accounts.",
                "acceptance_criteria": "You can produce a timeline of the attack from the centralised logs.",
                "hint": "Pivot across auth logs, audit events, and web logs. Build a timeline (when, who, what). The synced timestamps from IR-1 make correlation possible.",
                "order": 5,
                "depends_on": "IR-3",
            },
            {
                "jira_key": "IR-6",
                "title": "Contain and recover",
                "description": "Execute containment (isolate, rotate creds, block) and document the incident-response steps.",
                "acceptance_criteria": "A written IR record covers detection, containment, eradication, recovery, and lessons learned.",
                "hint": "Isolate the host, revoke/rotate compromised credentials and keys, block the source, then restore from known-good. Capture evidence before wiping.",
                "order": 6,
                "depends_on": "IR-5",
            },
        ],
    },
    {
        "technology_slug": "security",
        "title": "Secrets Management & Hardening Automation",
        "slug": "security-secrets-hardening-automation",
        "architecture_type": "custom",
        "description": (
            "Operationalise security at scale. Stand up a secrets manager, deliver secrets to apps without "
            "hardcoding, rotate them, and codify hardening so every host is provably compliant. The bridge "
            "between security and DevOps."
        ),
        "objectives": [
            "Run a secrets manager and store secrets securely",
            "Deliver secrets to applications without hardcoding",
            "Rotate secrets and revoke access",
            "Automate and verify host hardening at scale",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "SM-1",
                "title": "Stand up a secrets manager",
                "description": "Deploy a secrets store (e.g. Vault), initialise/unseal it, and write your first secret.",
                "acceptance_criteria": "The secrets manager is running and a stored secret can be read back via its API/CLI.",
                "hint": "Initialise and unseal Vault, then `vault kv put secret/app db_pass=...`. Protect the unseal keys/root token — they are the keys to everything.",
                "order": 1,
            },
            {
                "jira_key": "SM-2",
                "title": "Scope access with policies",
                "description": "Create a least-privilege policy and token/role that can read only one secret path.",
                "acceptance_criteria": "The scoped token can read its path and nothing else.",
                "hint": "Write a policy granting `read` on a single path, attach it to an auth role/token. Verify it cannot read other paths.",
                "order": 2,
                "depends_on": "SM-1",
            },
            {
                "jira_key": "SM-3",
                "title": "Deliver secrets to an app",
                "description": "Have an application fetch its DB credential at runtime instead of reading it from a file/env baked at build.",
                "acceptance_criteria": "The app starts with no hardcoded secret and pulls it from the manager.",
                "hint": "Use an agent/sidecar or an SDK call at startup. Never bake secrets into images or commit them. Audit your repo history for leaked secrets too.",
                "order": 3,
                "depends_on": "SM-2",
            },
            {
                "jira_key": "SM-4",
                "title": "Rotate a secret",
                "description": "Rotate the database credential and confirm the app picks up the new value without downtime.",
                "acceptance_criteria": "After rotation the old secret is invalid and the app uses the new one.",
                "hint": "Use dynamic secrets or a rotation workflow. The app should re-fetch on lease expiry. Rotation is the whole point of a secrets manager.",
                "order": 4,
                "depends_on": "SM-3",
            },
            {
                "jira_key": "SM-5",
                "title": "Codify host hardening",
                "description": "Express the hardening baseline as code (Ansible/script) so any host can be brought to compliance.",
                "acceptance_criteria": "Running the automation on a fresh host applies the full baseline.",
                "hint": "Capture SSH, PAM, firewall, sysctl, and auditd settings as idempotent automation. Now hardening is repeatable, not a one-off.",
                "order": 5,
            },
            {
                "jira_key": "SM-6",
                "title": "Verify compliance with a scan",
                "description": "Run an automated compliance scan (e.g. OpenSCAP) and remediate failed rules.",
                "acceptance_criteria": "A compliance scan passes the targeted profile after remediation.",
                "hint": "`oscap xccdf eval` against a profile produces a pass/fail report. Feed failures back into your hardening code and re-scan until clean.",
                "order": 6,
                "depends_on": "SM-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # DATABASE ADMINISTRATION (slug: database) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "database",
        "title": "Database Fundamentals: Install, Model & Query",
        "slug": "database-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Start your DBA journey. Install a relational database, create a schema with sensible types and "
            "constraints, load data, and write the core SQL you'll use every day. The foundation for all the "
            "database projects that follow."
        ),
        "objectives": [
            "Install and connect to a relational database",
            "Design tables with keys, types, and constraints",
            "Write SELECT/INSERT/UPDATE/DELETE and JOINs",
            "Use transactions for atomic changes",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "DB-1",
                "title": "Install and connect",
                "description": "Install PostgreSQL, start it, and connect with psql to create a database `shopdb`.",
                "acceptance_criteria": "`psql -d shopdb -c 'SELECT version();'` succeeds.",
                "hint": "Install postgresql-server, initdb, start the service, then `createdb shopdb` and connect with `psql shopdb`.",
                "order": 1,
            },
            {
                "jira_key": "DB-2",
                "title": "Design the schema",
                "description": "Create customers, products, and orders tables with primary keys, foreign keys, and NOT NULL constraints.",
                "acceptance_criteria": "The three tables exist with PK/FK relationships enforced.",
                "hint": "Use appropriate types (e.g. serial/identity PKs, numeric for money, timestamptz). FKs enforce referential integrity — orders.customer_id REFERENCES customers.",
                "order": 2,
                "depends_on": "DB-1",
            },
            {
                "jira_key": "DB-3",
                "title": "Load sample data",
                "description": "Insert customers and products, then create a few orders referencing them.",
                "acceptance_criteria": "All tables have rows and FK constraints are satisfied.",
                "hint": "INSERT parents before children (customers/products before orders). Bulk-load with `COPY` for larger datasets.",
                "order": 3,
                "depends_on": "DB-2",
            },
            {
                "jira_key": "DB-4",
                "title": "Query with JOINs and aggregates",
                "description": "Write queries joining orders to customers/products and aggregate revenue per customer.",
                "acceptance_criteria": "A query returns total revenue per customer ordered descending.",
                "hint": "Use INNER JOIN to connect tables, GROUP BY customer, SUM the amounts, ORDER BY the total DESC.",
                "order": 4,
                "depends_on": "DB-3",
            },
            {
                "jira_key": "DB-5",
                "title": "Use a transaction",
                "description": "Place an order and decrement stock atomically so a failure leaves no partial change.",
                "acceptance_criteria": "If either statement fails, the whole transaction rolls back.",
                "hint": "Wrap the statements in BEGIN ... COMMIT; on error, ROLLBACK. ACID atomicity means all-or-nothing.",
                "order": 5,
                "depends_on": "DB-3",
            },
            {
                "jira_key": "DB-6",
                "title": "Create a constraint and a view",
                "description": "Add a CHECK constraint (e.g. quantity > 0) and a view summarising daily sales.",
                "acceptance_criteria": "Invalid inserts are rejected; the view returns daily totals.",
                "hint": "`ALTER TABLE ... ADD CONSTRAINT ... CHECK (quantity > 0)`. Create a view with `CREATE VIEW daily_sales AS SELECT ...`.",
                "order": 6,
                "depends_on": "DB-2",
            },
        ],
    },
    {
        "technology_slug": "database",
        "title": "Indexing & Query Performance Tuning",
        "slug": "database-indexing-performance",
        "architecture_type": "custom",
        "description": (
            "Make slow queries fast. Read execution plans, add the right indexes (and avoid the wrong ones), "
            "fix N+1 patterns, and tune the database for throughput. Performance is where DBAs earn their "
            "keep."
        ),
        "objectives": [
            "Read and interpret EXPLAIN ANALYZE output",
            "Add B-tree, composite, and partial indexes appropriately",
            "Eliminate full scans and N+1 access patterns",
            "Maintain statistics and understand the planner",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "DBP-1",
                "title": "Baseline with a large dataset",
                "description": "Generate a large table and capture a slow query's execution time as a baseline.",
                "acceptance_criteria": "You have a reproducible slow query with a recorded baseline timing.",
                "hint": "Use `generate_series` to create lots of rows. Time the query with `\\timing` on, before any indexes.",
                "order": 1,
            },
            {
                "jira_key": "DBP-2",
                "title": "Read the execution plan",
                "description": "Run EXPLAIN ANALYZE and identify the costly operations (seq scans, sorts, nested loops).",
                "acceptance_criteria": "You can point to the seq scan / sort that dominates the cost.",
                "hint": "`EXPLAIN (ANALYZE, BUFFERS) <query>`. Look for Seq Scan on big tables, expensive Sort, and rows estimated vs actual.",
                "order": 2,
                "depends_on": "DBP-1",
            },
            {
                "jira_key": "DBP-3",
                "title": "Add a targeted index",
                "description": "Create an index that turns the seq scan into an index scan and re-measure.",
                "acceptance_criteria": "The query uses the index and runs dramatically faster.",
                "hint": "Index the column(s) in the WHERE/JOIN predicate. Re-run EXPLAIN to confirm an Index Scan replaced the Seq Scan.",
                "order": 3,
                "depends_on": "DBP-2",
            },
            {
                "jira_key": "DBP-4",
                "title": "Use a composite/covering index",
                "description": "Create a multi-column index that satisfies a query from the index alone (index-only scan).",
                "acceptance_criteria": "The plan shows an Index Only Scan with no heap fetches.",
                "hint": "Order composite index columns by selectivity/usage; INCLUDE extra columns to cover the SELECT list. Column order matters for range vs equality.",
                "order": 4,
                "depends_on": "DBP-3",
            },
            {
                "jira_key": "DBP-5",
                "title": "Avoid over-indexing",
                "description": "Identify a redundant/unused index and drop it, explaining the write-amplification cost.",
                "acceptance_criteria": "An unused index is removed and writes are unaffected functionally.",
                "hint": "Check `pg_stat_user_indexes` for idx_scan=0. Every index slows INSERT/UPDATE and uses space — keep only those that earn their cost.",
                "order": 5,
                "depends_on": "DBP-3",
            },
            {
                "jira_key": "DBP-6",
                "title": "Refresh statistics and re-plan",
                "description": "Run ANALYZE/VACUUM and show how fresh statistics change the planner's choices.",
                "acceptance_criteria": "After ANALYZE, plan estimates align better with actual row counts.",
                "hint": "`ANALYZE table;` updates planner stats; `VACUUM` reclaims dead tuples. Stale stats cause bad plans. Autovacuum usually handles this in prod.",
                "order": 6,
                "depends_on": "DBP-2",
            },
        ],
    },
    {
        "technology_slug": "database",
        "title": "Backup, PITR & Disaster Recovery",
        "slug": "database-backup-pitr-dr",
        "architecture_type": "custom",
        "description": (
            "Never lose data. Take logical and physical backups, enable continuous archiving for "
            "point-in-time recovery, and rehearse restores including recovering to a specific moment before a "
            "bad transaction. The single most important DBA skill."
        ),
        "objectives": [
            "Take logical and physical backups",
            "Enable WAL archiving for continuous backup",
            "Restore a full backup and verify integrity",
            "Perform point-in-time recovery to before an error",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "DBR-1",
                "title": "Take a logical backup",
                "description": "Dump the database with pg_dump and confirm the archive contains the schema and data.",
                "acceptance_criteria": "A pg_dump archive exists and lists the expected objects.",
                "hint": "`pg_dump -Fc shopdb > shopdb.dump`. The custom format (-Fc) supports selective restore with pg_restore.",
                "order": 1,
            },
            {
                "jira_key": "DBR-2",
                "title": "Restore to a new database",
                "description": "Restore the dump into a fresh database and verify row counts match.",
                "acceptance_criteria": "The restored database matches the source row counts.",
                "hint": "`createdb shopdb_restore` then `pg_restore -d shopdb_restore shopdb.dump`. Compare counts of key tables to validate.",
                "order": 2,
                "depends_on": "DBR-1",
            },
            {
                "jira_key": "DBR-3",
                "title": "Take a physical base backup",
                "description": "Use pg_basebackup to capture a physical copy of the cluster.",
                "acceptance_criteria": "A consistent base backup of the data directory is produced.",
                "hint": "`pg_basebackup -D /backups/base -Fp -Xs -P`. Physical backups underpin replication and PITR.",
                "order": 3,
            },
            {
                "jira_key": "DBR-4",
                "title": "Enable WAL archiving",
                "description": "Turn on continuous WAL archiving so every change after the base backup is captured.",
                "acceptance_criteria": "WAL segments are being archived to the archive location.",
                "hint": "Set `wal_level=replica`, `archive_mode=on`, and an `archive_command` that copies WAL safely. Confirm segments appear in the archive.",
                "order": 4,
                "depends_on": "DBR-3",
            },
            {
                "jira_key": "DBR-5",
                "title": "Simulate a bad transaction",
                "description": "Record the current time, then run a destructive statement (e.g. accidental mass DELETE).",
                "acceptance_criteria": "You have a timestamp just before the destructive change.",
                "hint": "Note `SELECT now();` before the bad DELETE. That timestamp is your PITR target — recover to just before it.",
                "order": 5,
                "depends_on": "DBR-4",
            },
            {
                "jira_key": "DBR-6",
                "title": "Perform point-in-time recovery",
                "description": "Restore the base backup and replay WAL up to just before the bad transaction.",
                "acceptance_criteria": "The recovered database contains the data as it was before the destructive change.",
                "hint": "Restore the base backup, set `recovery_target_time` to your timestamp, provide a `restore_command`, and start in recovery. Verify the deleted rows are back.",
                "order": 6,
                "depends_on": "DBR-5",
            },
        ],
    },
    {
        "technology_slug": "database",
        "title": "Replication & High Availability",
        "slug": "database-replication-ha",
        "architecture_type": "custom",
        "description": (
            "Keep the database online and reads scalable. Build streaming replication, serve read replicas, "
            "promote a standby during failover, and reason about synchronous vs asynchronous trade-offs. "
            "Production database availability."
        ),
        "objectives": [
            "Configure primary/standby streaming replication",
            "Serve read-only queries from a replica",
            "Promote a standby during failover",
            "Reason about sync vs async replication trade-offs",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 4,
        "tasks": [
            {
                "jira_key": "DBH-1",
                "title": "Prepare the primary for replication",
                "description": "Create a replication role and configure the primary to accept replica connections.",
                "acceptance_criteria": "A replication user exists and pg_hba allows replication connections.",
                "hint": "Create a role WITH REPLICATION, set wal_level=replica and max_wal_senders, add a pg_hba `replication` entry for the standby.",
                "order": 1,
            },
            {
                "jira_key": "DBH-2",
                "title": "Build the standby",
                "description": "Clone the primary with pg_basebackup and start it as a hot standby.",
                "acceptance_criteria": "The standby starts in recovery and connects to the primary as a walreceiver.",
                "hint": "`pg_basebackup -R` writes the standby connection settings. Start it; check `pg_stat_replication` on the primary for the connected standby.",
                "order": 2,
                "depends_on": "DBH-1",
            },
            {
                "jira_key": "DBH-3",
                "title": "Verify replication lag",
                "description": "Write on the primary and confirm the change appears on the standby; measure lag.",
                "acceptance_criteria": "Data written on the primary is readable on the standby with low lag.",
                "hint": "INSERT on primary, SELECT on standby. Check lag with `pg_stat_replication` (write/flush/replay LSNs).",
                "order": 3,
                "depends_on": "DBH-2",
            },
            {
                "jira_key": "DBH-4",
                "title": "Serve reads from the replica",
                "description": "Route read-only queries to the standby to offload the primary.",
                "acceptance_criteria": "Read queries succeed on the standby; writes are rejected there.",
                "hint": "A hot standby accepts reads but rejects writes. In an app, send SELECTs to the replica; be mindful of replication lag for read-your-writes.",
                "order": 4,
                "depends_on": "DBH-3",
            },
            {
                "jira_key": "DBH-5",
                "title": "Promote the standby (failover)",
                "description": "Simulate primary failure and promote the standby to become the new primary.",
                "acceptance_criteria": "After promotion the former standby accepts writes.",
                "hint": "Stop the primary, then `pg_ctl promote` (or `SELECT pg_promote()`) on the standby. Repoint clients to the new primary.",
                "order": 5,
                "depends_on": "DBH-3",
            },
            {
                "jira_key": "DBH-6",
                "title": "Compare sync vs async",
                "description": "Configure synchronous replication and articulate the durability/latency trade-off vs async.",
                "acceptance_criteria": "You can explain when to choose synchronous (zero data loss) vs async (lower latency).",
                "hint": "Set `synchronous_standby_names` for sync commit. Sync guarantees the standby has the data before commit (durability) at the cost of write latency.",
                "order": 6,
                "depends_on": "DBH-3",
            },
        ],
    },
    {
        "technology_slug": "database",
        "title": "Database Security & Hardening",
        "slug": "database-security-hardening",
        "architecture_type": "custom",
        "description": (
            "Lock down the data layer. Enforce least-privilege roles, encrypt connections, audit access, "
            "mask/limit sensitive data, and protect against injection at the database boundary. Data is the "
            "crown jewels — defend it."
        ),
        "objectives": [
            "Implement least-privilege roles and grants",
            "Encrypt client connections with TLS",
            "Audit access to sensitive tables",
            "Restrict network access and protect sensitive columns",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 5,
        "tasks": [
            {
                "jira_key": "DBS-1",
                "title": "Create least-privilege roles",
                "description": "Create app_read and app_write roles granting only the privileges each needs.",
                "acceptance_criteria": "app_read can SELECT only; app_write can modify only its tables.",
                "hint": "GRANT specific privileges on specific tables/schemas. Revoke PUBLIC defaults. The app should never connect as a superuser.",
                "order": 1,
            },
            {
                "jira_key": "DBS-2",
                "title": "Lock down network access",
                "description": "Restrict pg_hba so only the app subnet can connect, and bind to the right interfaces.",
                "acceptance_criteria": "Connections from outside the allowed subnet are refused.",
                "hint": "Set listen_addresses appropriately and tighten pg_hba.conf host rules to the app CIDR. Reload and test from an unauthorised source.",
                "order": 2,
            },
            {
                "jira_key": "DBS-3",
                "title": "Require TLS connections",
                "description": "Enable SSL on the server and require encrypted connections from clients.",
                "acceptance_criteria": "Clients must use SSL; non-TLS connections are rejected.",
                "hint": "Set ssl=on with a server cert/key, and use `hostssl` (not `host`) in pg_hba to mandate TLS. Verify with `psql 'sslmode=require'`.",
                "order": 3,
                "depends_on": "DBS-2",
            },
            {
                "jira_key": "DBS-4",
                "title": "Audit sensitive access",
                "description": "Enable logging/auditing of access to a sensitive table (e.g. customers PII).",
                "acceptance_criteria": "Reads/writes to the sensitive table are recorded in the audit log.",
                "hint": "Use pgAudit (or detailed log_statement) scoped to the sensitive objects. Ship logs off-box so they can't be tampered with.",
                "order": 4,
                "depends_on": "DBS-1",
            },
            {
                "jira_key": "DBS-5",
                "title": "Protect sensitive columns",
                "description": "Mask or restrict a sensitive column (e.g. via a view or column privileges) for low-privilege roles.",
                "acceptance_criteria": "app_read sees masked/no access to the sensitive column; privileged roles see it.",
                "hint": "Grant column-level privileges or expose a masking view. Consider row-level security (RLS) for per-tenant isolation.",
                "order": 5,
                "depends_on": "DBS-1",
            },
            {
                "jira_key": "DBS-6",
                "title": "Defend against injection at the boundary",
                "description": "Demonstrate that parameterised access and least privilege blunt a SQL injection attempt.",
                "acceptance_criteria": "An injection via the app cannot escalate beyond the app role's limited grants.",
                "hint": "Even with parameterised queries, least-privilege roles limit blast radius if the app is ever compromised. Defense in depth: app code + DB grants.",
                "order": 6,
                "depends_on": "DBS-1",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # PYTHON DEVELOPMENT (slug: python) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "python",
        "title": "Python Fundamentals: Build a CLI Tool",
        "slug": "python-cli-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Learn Python by building a real command-line tool. Cover variables, control flow, functions, "
            "data structures, file I/O, and argument parsing, ending with a packaged CLI you can run. The "
            "foundation for every Python project."
        ),
        "objectives": [
            "Use core types, control flow, and functions",
            "Work with lists, dicts, and comprehensions",
            "Read and write files and handle errors",
            "Parse arguments and structure a runnable CLI",
        ],
        "difficulty": "beginner",
        "estimated_hours": 4,
        "order": 1,
        "tasks": [
            {
                "jira_key": "PY-1",
                "title": "Variables, types, and control flow",
                "description": "Write functions that classify numbers (even/odd, fizzbuzz) using conditionals and loops.",
                "acceptance_criteria": "A fizzbuzz function returns the correct sequence for 1..n.",
                "hint": "Use `for i in range(1, n+1)`, `%` for divisibility, and clear if/elif/else. Return a list, don't just print, so it's testable.",
                "order": 1,
            },
            {
                "jira_key": "PY-2",
                "title": "Functions and data structures",
                "description": "Build functions that aggregate a list of dicts (e.g. sum/group sales records).",
                "acceptance_criteria": "A function returns totals grouped by a key from a list of records.",
                "hint": "Use a dict to accumulate per-group totals, or `collections.defaultdict(int)`. List/dict comprehensions keep it concise.",
                "order": 2,
                "depends_on": "PY-1",
            },
            {
                "jira_key": "PY-3",
                "title": "Read and write files",
                "description": "Read a CSV of records, transform it, and write the result to a new file.",
                "acceptance_criteria": "The program reads input.csv and writes a correctly transformed output.csv.",
                "hint": "Use the `csv` module with a context manager (`with open(...) as f`). Always use `with` so files close even on error.",
                "order": 3,
                "depends_on": "PY-2",
            },
            {
                "jira_key": "PY-4",
                "title": "Handle errors gracefully",
                "description": "Add error handling for missing files and bad input, with clear messages and exit codes.",
                "acceptance_criteria": "A missing input file produces a friendly error and a non-zero exit code.",
                "hint": "Catch specific exceptions (FileNotFoundError, ValueError), not bare `except`. Exit with `sys.exit(1)` on failure.",
                "order": 4,
                "depends_on": "PY-3",
            },
            {
                "jira_key": "PY-5",
                "title": "Parse command-line arguments",
                "description": "Use argparse to accept input/output paths and an optional flag.",
                "acceptance_criteria": "`python tool.py --in a.csv --out b.csv` runs the pipeline; `-h` shows help.",
                "hint": "Use `argparse.ArgumentParser`, add arguments with types/defaults/help. argparse gives you `--help` and validation for free.",
                "order": 5,
                "depends_on": "PY-4",
            },
            {
                "jira_key": "PY-6",
                "title": "Structure as a runnable module",
                "description": "Wrap the logic in a main() guarded by __main__ and split helpers into functions.",
                "acceptance_criteria": "The tool runs via `python -m` or directly, with a clean main() entrypoint.",
                "hint": "Use `def main(): ...` and `if __name__ == '__main__': main()`. This makes the module both importable and runnable.",
                "order": 6,
                "depends_on": "PY-5",
            },
        ],
    },
    {
        "technology_slug": "python",
        "title": "OOP & Clean Code: Design a Library System",
        "slug": "python-oop-clean-code",
        "architecture_type": "custom",
        "description": (
            "Level up to maintainable code. Model a domain with classes, use inheritance and composition, "
            "apply dataclasses and type hints, and organise code into a package. Write code other engineers "
            "can read and extend."
        ),
        "objectives": [
            "Model a domain with classes and methods",
            "Use inheritance, composition, and dunder methods",
            "Apply dataclasses and type hints",
            "Organise code into a clean package",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "PYO-1",
                "title": "Model core entities",
                "description": "Create Book and Member classes with attributes and methods.",
                "acceptance_criteria": "Book and Member instances hold state and expose sensible methods.",
                "hint": "Use `__init__` for state and methods for behaviour. Keep data and the operations on it together (encapsulation).",
                "order": 1,
            },
            {
                "jira_key": "PYO-2",
                "title": "Use dataclasses and type hints",
                "description": "Refactor value objects into dataclasses with full type annotations.",
                "acceptance_criteria": "Entities use @dataclass; mypy-style annotations are present throughout.",
                "hint": "`@dataclass` auto-generates __init__/__repr__/__eq__. Add types everywhere — they document intent and enable tooling.",
                "order": 2,
                "depends_on": "PYO-1",
            },
            {
                "jira_key": "PYO-3",
                "title": "Apply inheritance and composition",
                "description": "Model different item types (Book, DVD) via a base class, and compose a Library that holds items.",
                "acceptance_criteria": "Subclasses share a common interface; Library composes items rather than inheriting them.",
                "hint": "Prefer composition (Library HAS items) over deep inheritance. Use an abstract base class (abc) for the shared interface.",
                "order": 3,
                "depends_on": "PYO-2",
            },
            {
                "jira_key": "PYO-4",
                "title": "Implement dunder methods",
                "description": "Add __repr__, __eq__, and __lt__ so items print well and sort naturally.",
                "acceptance_criteria": "Items sort correctly and have readable reprs.",
                "hint": "Implement `__lt__` (or use functools.total_ordering) for sorting; `__repr__` for debugging output. Dataclasses give some of these free.",
                "order": 4,
                "depends_on": "PYO-2",
            },
            {
                "jira_key": "PYO-5",
                "title": "Add borrowing logic with invariants",
                "description": "Implement checkout/return that enforces rules (can't borrow an unavailable book) by raising clear errors.",
                "acceptance_criteria": "Borrowing an unavailable item raises a domain-specific exception.",
                "hint": "Define a custom exception (e.g. ItemUnavailableError). Validate invariants inside methods so illegal states are impossible.",
                "order": 5,
                "depends_on": "PYO-3",
            },
            {
                "jira_key": "PYO-6",
                "title": "Organise into a package",
                "description": "Split the code into a package with modules and an __init__ exposing the public API.",
                "acceptance_criteria": "The package imports cleanly and hides internal modules behind a public API.",
                "hint": "Group related classes into modules; re-export the public names in __init__.py. Keep the import surface small and intentional.",
                "order": 6,
                "depends_on": "PYO-5",
            },
        ],
    },
    {
        "technology_slug": "python",
        "title": "Build a REST API with FastAPI",
        "slug": "python-rest-api-fastapi",
        "architecture_type": "custom",
        "description": (
            "Ship a real web service. Build CRUD endpoints with FastAPI, validate with Pydantic, persist to a "
            "database, add auth, and document with OpenAPI. The backbone of modern Python backends."
        ),
        "objectives": [
            "Build CRUD endpoints with path/query/body params",
            "Validate request/response with Pydantic models",
            "Persist data with a database layer",
            "Add authentication and auto-generated docs",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "PYA-1",
                "title": "Bootstrap the app",
                "description": "Create a FastAPI app with a health endpoint and run it with uvicorn.",
                "acceptance_criteria": "GET /health returns 200; the app serves locally.",
                "hint": "`app = FastAPI()`, define `@app.get('/health')`, run `uvicorn main:app --reload`. Visit /docs to see the auto UI.",
                "order": 1,
            },
            {
                "jira_key": "PYA-2",
                "title": "Define Pydantic models",
                "description": "Create request and response schemas for an Item resource with validation.",
                "acceptance_criteria": "Invalid request bodies return 422 with field-level errors.",
                "hint": "Subclass `BaseModel`; add types and constraints (Field(gt=0)). FastAPI validates and documents from these models automatically.",
                "order": 2,
                "depends_on": "PYA-1",
            },
            {
                "jira_key": "PYA-3",
                "title": "Implement CRUD endpoints",
                "description": "Add POST/GET/PUT/DELETE for items with correct status codes.",
                "acceptance_criteria": "All CRUD operations work with proper status codes (201/200/204/404).",
                "hint": "Use path params for ids, request bodies for create/update. Return 201 on create, 404 when not found, 204 on delete.",
                "order": 3,
                "depends_on": "PYA-2",
            },
            {
                "jira_key": "PYA-4",
                "title": "Persist to a database",
                "description": "Wire a database layer (SQLModel/SQLAlchemy) so items survive restarts.",
                "acceptance_criteria": "Items created via the API persist across app restarts.",
                "hint": "Use a session dependency injected via Depends. Keep DB models separate from API schemas. Manage sessions per-request.",
                "order": 4,
                "depends_on": "PYA-3",
            },
            {
                "jira_key": "PYA-5",
                "title": "Add authentication",
                "description": "Protect write endpoints with token-based auth via a dependency.",
                "acceptance_criteria": "Writes without a valid token return 401; reads remain public.",
                "hint": "Use a security dependency (OAuth2PasswordBearer or an API key) and `Depends`. Return 401 on missing/invalid credentials.",
                "order": 5,
                "depends_on": "PYA-3",
            },
            {
                "jira_key": "PYA-6",
                "title": "Handle errors consistently",
                "description": "Add exception handlers returning a consistent error envelope.",
                "acceptance_criteria": "Errors return a uniform JSON shape with helpful messages.",
                "hint": "Raise HTTPException for expected errors; add an exception handler for uncaught ones. Don't leak stack traces to clients.",
                "order": 6,
                "depends_on": "PYA-3",
            },
            {
                "jira_key": "PYA-7",
                "title": "Polish the OpenAPI docs",
                "description": "Add summaries, tags, and examples so the auto-generated docs are usable.",
                "acceptance_criteria": "/docs shows organised, well-described endpoints with examples.",
                "hint": "Use tags, response_model, and docstrings. Good docs are part of the deliverable — FastAPI generates them from your annotations.",
                "order": 7,
                "depends_on": "PYA-3",
            },
        ],
    },
    {
        "technology_slug": "python",
        "title": "Testing, Packaging & CI",
        "slug": "python-testing-packaging-ci",
        "architecture_type": "cicd",
        "description": (
            "Make Python code trustworthy and shippable. Write tests with pytest, measure coverage, manage a "
            "virtual environment and dependencies, package the project, and gate everything in CI. "
            "Engineering hygiene that separates hobby code from production."
        ),
        "objectives": [
            "Write unit tests and fixtures with pytest",
            "Measure and improve coverage",
            "Manage dependencies and a reproducible environment",
            "Package the project and run lint/format/tests in CI",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "PYT-1",
                "title": "Set up a virtual environment",
                "description": "Create a venv, pin dependencies, and make the install reproducible.",
                "acceptance_criteria": "A fresh checkout installs the exact dependencies into a venv.",
                "hint": "`python -m venv .venv`, activate, `pip install`, then freeze to requirements.txt (or use a pyproject + lockfile). Reproducibility matters.",
                "order": 1,
            },
            {
                "jira_key": "PYT-2",
                "title": "Write unit tests",
                "description": "Write pytest tests for the core functions, including edge cases.",
                "acceptance_criteria": "`pytest` runs green and covers normal and edge-case inputs.",
                "hint": "Name files test_*.py and functions test_*. Use plain `assert`. Test the boundaries (empty, large, invalid), not just the happy path.",
                "order": 2,
                "depends_on": "PYT-1",
            },
            {
                "jira_key": "PYT-3",
                "title": "Use fixtures and parametrization",
                "description": "Refactor repetitive tests using fixtures and @pytest.mark.parametrize.",
                "acceptance_criteria": "Shared setup is in fixtures; table-driven cases use parametrize.",
                "hint": "`@pytest.fixture` for setup/teardown; `@pytest.mark.parametrize` for many input/expected pairs in one test.",
                "order": 3,
                "depends_on": "PYT-2",
            },
            {
                "jira_key": "PYT-4",
                "title": "Measure coverage",
                "description": "Run coverage and raise it on the weakest module to a sensible threshold.",
                "acceptance_criteria": "Coverage is reported and meets an agreed threshold (e.g. 85%).",
                "hint": "`pytest --cov=package`. Chase meaningful coverage (branches/edge cases), not just a number. Add a `--cov-fail-under` gate.",
                "order": 4,
                "depends_on": "PYT-2",
            },
            {
                "jira_key": "PYT-5",
                "title": "Package the project",
                "description": "Add a pyproject.toml so the project builds an installable wheel.",
                "acceptance_criteria": "`python -m build` produces a wheel and sdist.",
                "hint": "Define [project] metadata and a build backend in pyproject.toml. `pip install -e .` for editable dev installs.",
                "order": 5,
                "depends_on": "PYT-1",
            },
            {
                "jira_key": "PYT-6",
                "title": "Add lint and format gates",
                "description": "Run ruff/flake8 and black/format as checks, fixing violations.",
                "acceptance_criteria": "Lint and format checks pass with no violations.",
                "hint": "`ruff check` for linting, `black --check`/`ruff format` for style. Wire them as pre-commit hooks for consistency.",
                "order": 6,
                "depends_on": "PYT-2",
            },
            {
                "jira_key": "PYT-7",
                "title": "Wire it all into CI",
                "description": "Create a CI workflow that installs deps and runs lint, tests, and coverage on every push.",
                "acceptance_criteria": "A push triggers CI that fails on lint errors, test failures, or low coverage.",
                "hint": "Use a matrix of Python versions if relevant. Cache the venv/pip. Fail fast so broken changes never merge.",
                "order": 7,
                "depends_on": "PYT-4",
            },
        ],
    },
    {
        "technology_slug": "python",
        "title": "Data Pipeline & Async Processing",
        "slug": "python-data-pipeline-async",
        "architecture_type": "custom",
        "description": (
            "Process data at scale. Build an ETL pipeline, fetch from APIs concurrently with asyncio, transform "
            "with pandas, persist results, and make the pipeline observable and resilient. Real-world "
            "data-engineering Python."
        ),
        "objectives": [
            "Extract data from files and APIs",
            "Fetch concurrently with asyncio/aiohttp",
            "Transform and aggregate with pandas",
            "Load results and add logging/retries",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "PYD-1",
                "title": "Extract from a source",
                "description": "Read a dataset from CSV/JSON into in-memory records.",
                "acceptance_criteria": "The pipeline loads the source data and reports row counts.",
                "hint": "Start simple with pandas `read_csv`/`read_json`. Validate the schema early so bad data fails fast.",
                "order": 1,
            },
            {
                "jira_key": "PYD-2",
                "title": "Fetch from an API concurrently",
                "description": "Enrich records by fetching from an HTTP API using asyncio + aiohttp.",
                "acceptance_criteria": "Many requests run concurrently and complete far faster than sequential.",
                "hint": "Use `async with aiohttp.ClientSession()` and `asyncio.gather`. Bound concurrency with a Semaphore so you don't overwhelm the API.",
                "order": 2,
                "depends_on": "PYD-1",
            },
            {
                "jira_key": "PYD-3",
                "title": "Add retries and timeouts",
                "description": "Make the fetch resilient with timeouts and exponential backoff retries.",
                "acceptance_criteria": "Transient failures are retried; permanent ones fail cleanly after the budget.",
                "hint": "Set per-request timeouts; retry on 5xx/timeout with increasing backoff and a max attempts cap. Don't retry 4xx.",
                "order": 3,
                "depends_on": "PYD-2",
            },
            {
                "jira_key": "PYD-4",
                "title": "Transform with pandas",
                "description": "Clean, join, and aggregate the enriched data into a summary table.",
                "acceptance_criteria": "The output dataframe matches the expected aggregated shape.",
                "hint": "Use vectorised pandas ops (merge, groupby, agg) instead of Python loops over rows. Handle missing values explicitly.",
                "order": 4,
                "depends_on": "PYD-2",
            },
            {
                "jira_key": "PYD-5",
                "title": "Load the results",
                "description": "Write the summary to a database table or partitioned files.",
                "acceptance_criteria": "Results are persisted and re-readable for downstream use.",
                "hint": "Use `to_sql`/parquet. Make the load idempotent (upsert or replace a partition) so re-runs don't duplicate data.",
                "order": 5,
                "depends_on": "PYD-4",
            },
            {
                "jira_key": "PYD-6",
                "title": "Add structured logging and metrics",
                "description": "Instrument each stage with timing and record counts via structured logs.",
                "acceptance_criteria": "Logs show per-stage durations and counts for each run.",
                "hint": "Use the logging module with structured fields (stage, rows, duration). Observability turns a black-box pipeline into a debuggable one.",
                "order": 6,
                "depends_on": "PYD-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # JAVA DEVELOPMENT (slug: java) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "java",
        "title": "Java Fundamentals: Syntax, OOP & Collections",
        "slug": "java-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Learn Java from the ground up. Cover types and control flow, classes and objects, interfaces and "
            "generics, and the Collections framework, building a small inventory program. The foundation for "
            "all Java work."
        ),
        "objectives": [
            "Use Java types, control flow, and methods",
            "Model with classes, interfaces, and encapsulation",
            "Use generics and the Collections framework",
            "Handle exceptions properly",
        ],
        "difficulty": "beginner",
        "estimated_hours": 4,
        "order": 1,
        "tasks": [
            {
                "jira_key": "JV-1",
                "title": "Types, control flow, and methods",
                "description": "Write static methods implementing classic logic (factorial, prime check) with loops and conditionals.",
                "acceptance_criteria": "Methods return correct results for representative inputs.",
                "hint": "Use proper primitive types, `for`/`while`, and return values. Keep methods small and single-purpose.",
                "order": 1,
            },
            {
                "jira_key": "JV-2",
                "title": "Classes and encapsulation",
                "description": "Create a Product class with private fields, a constructor, getters, and a toString.",
                "acceptance_criteria": "Product hides its fields and exposes behaviour via methods.",
                "hint": "Make fields `private`, expose via getters; override `toString()` for readable output. Encapsulation protects invariants.",
                "order": 2,
                "depends_on": "JV-1",
            },
            {
                "jira_key": "JV-3",
                "title": "Interfaces and polymorphism",
                "description": "Define a Priced interface and implement it across multiple item types.",
                "acceptance_criteria": "Different types are used interchangeably through the interface.",
                "hint": "Program to the interface, not the implementation. A `List<Priced>` can hold any implementer.",
                "order": 3,
                "depends_on": "JV-2",
            },
            {
                "jira_key": "JV-4",
                "title": "Use the Collections framework",
                "description": "Store products in a List and a Map, and iterate/aggregate over them.",
                "acceptance_criteria": "A Map keyed by category returns the right groups; totals compute correctly.",
                "hint": "Use `ArrayList`, `HashMap`, and the enhanced for-loop. Prefer interfaces (List/Map) as variable types.",
                "order": 4,
                "depends_on": "JV-2",
            },
            {
                "jira_key": "JV-5",
                "title": "Generics",
                "description": "Write a generic container or method that works across types safely.",
                "acceptance_criteria": "The generic code compiles without raw-type warnings and is type-safe.",
                "hint": "Use type parameters `<T>` and bounded types `<T extends Comparable<T>>` where ordering is needed. Generics give compile-time safety.",
                "order": 5,
                "depends_on": "JV-4",
            },
            {
                "jira_key": "JV-6",
                "title": "Handle exceptions",
                "description": "Add checked/unchecked exception handling with try-with-resources where appropriate.",
                "acceptance_criteria": "Resources are closed automatically; exceptions are caught at the right level.",
                "hint": "Use try-with-resources for anything AutoCloseable. Catch specific exceptions; don't swallow them silently.",
                "order": 6,
                "depends_on": "JV-2",
            },
        ],
    },
    {
        "technology_slug": "java",
        "title": "Modern Java: Streams, Optional & Records",
        "slug": "java-modern-streams",
        "architecture_type": "custom",
        "description": (
            "Write idiomatic modern Java. Use the Streams API for declarative data processing, Optional to "
            "banish null bugs, records for immutable data, and lambdas/method references for clean functional "
            "style. The toolkit of a current Java developer."
        ),
        "objectives": [
            "Process collections declaratively with Streams",
            "Use Optional to handle absence safely",
            "Model immutable data with records",
            "Use lambdas, method references, and functional interfaces",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "JVS-1",
                "title": "Filter and map with Streams",
                "description": "Transform a list of orders using filter/map/collect into a derived list.",
                "acceptance_criteria": "A stream pipeline produces the expected derived list without mutating the source.",
                "hint": "`list.stream().filter(...).map(...).collect(toList())`. Streams are declarative — describe what, not how.",
                "order": 1,
            },
            {
                "jira_key": "JVS-2",
                "title": "Aggregate with collectors",
                "description": "Group orders by customer and sum totals using Collectors.groupingBy.",
                "acceptance_criteria": "A Map of customer to total is produced via collectors.",
                "hint": "`collect(groupingBy(Order::customer, summingDouble(Order::amount)))`. Collectors compose powerfully.",
                "order": 2,
                "depends_on": "JVS-1",
            },
            {
                "jira_key": "JVS-3",
                "title": "Use Optional",
                "description": "Replace null-returning lookups with Optional and handle absence with map/orElse.",
                "acceptance_criteria": "Lookups return Optional; callers handle empty without NullPointerExceptions.",
                "hint": "Return `Optional<T>` from finders; use `.map(...).orElse(...)` or `.orElseThrow()`. Don't call `.get()` blindly.",
                "order": 3,
            },
            {
                "jira_key": "JVS-4",
                "title": "Model data with records",
                "description": "Convert immutable DTOs to records and use them in your pipelines.",
                "acceptance_criteria": "Records replace boilerplate value classes; equals/hashCode work as expected.",
                "hint": "`record Order(String customer, double amount) {}` auto-generates constructor, accessors, equals/hashCode/toString.",
                "order": 4,
                "depends_on": "JVS-1",
            },
            {
                "jira_key": "JVS-5",
                "title": "Lambdas and method references",
                "description": "Pass behaviour using functional interfaces, lambdas, and method references.",
                "acceptance_criteria": "Comparators/predicates are expressed concisely with lambdas/refs.",
                "hint": "`Comparator.comparing(Order::amount)`; `Predicate<Order> big = o -> o.amount() > 100`. Method references read cleaner than lambdas when possible.",
                "order": 5,
                "depends_on": "JVS-4",
            },
            {
                "jira_key": "JVS-6",
                "title": "Compose a full pipeline",
                "description": "Combine streams, records, and Optional into one readable end-to-end transformation.",
                "acceptance_criteria": "A single cohesive pipeline produces the final report from raw input.",
                "hint": "Chain the steps; extract named helper methods for clarity. Favour immutability and pure functions throughout.",
                "order": 6,
                "depends_on": "JVS-2",
            },
        ],
    },
    {
        "technology_slug": "java",
        "title": "Build a REST API with Spring Boot",
        "slug": "java-spring-boot-api",
        "architecture_type": "custom",
        "description": (
            "Build a production-style backend. Create REST controllers, inject services, persist with Spring "
            "Data JPA, validate input, and handle errors centrally. Spring Boot is the dominant Java backend "
            "framework."
        ),
        "objectives": [
            "Build REST controllers and DTOs",
            "Use dependency injection and service layers",
            "Persist with Spring Data JPA repositories",
            "Validate input and handle errors centrally",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "JSB-1",
                "title": "Bootstrap the application",
                "description": "Create a Spring Boot app with a health/hello endpoint and run it.",
                "acceptance_criteria": "GET /hello returns 200 and the app starts on the configured port.",
                "hint": "Use a @SpringBootApplication main class and a @RestController. Spring Boot autoconfigures the embedded server.",
                "order": 1,
            },
            {
                "jira_key": "JSB-2",
                "title": "Define the entity and repository",
                "description": "Create a JPA entity and a Spring Data repository for it.",
                "acceptance_criteria": "The repository provides CRUD without hand-written SQL.",
                "hint": "Annotate the entity with @Entity/@Id; extend JpaRepository<Entity, Id>. Spring Data implements the methods for you.",
                "order": 2,
                "depends_on": "JSB-1",
            },
            {
                "jira_key": "JSB-3",
                "title": "Build the service layer",
                "description": "Add a @Service that holds business logic and is injected into the controller.",
                "acceptance_criteria": "The controller delegates to the service via constructor injection.",
                "hint": "Use constructor injection (not field injection) for testability. Keep controllers thin; logic lives in services.",
                "order": 3,
                "depends_on": "JSB-2",
            },
            {
                "jira_key": "JSB-4",
                "title": "Expose CRUD endpoints with DTOs",
                "description": "Add controller endpoints that accept/return DTOs separate from entities.",
                "acceptance_criteria": "CRUD works end to end; entities are not exposed directly over HTTP.",
                "hint": "Map between DTOs and entities in the service. Decoupling the API model from the persistence model prevents leaky abstractions.",
                "order": 4,
                "depends_on": "JSB-3",
            },
            {
                "jira_key": "JSB-5",
                "title": "Validate request bodies",
                "description": "Add Bean Validation annotations and @Valid so bad input is rejected with 400.",
                "acceptance_criteria": "Invalid payloads return 400 with field-level messages.",
                "hint": "Annotate DTO fields (@NotBlank, @Min) and add @Valid to the controller parameter. Spring triggers validation automatically.",
                "order": 5,
                "depends_on": "JSB-4",
            },
            {
                "jira_key": "JSB-6",
                "title": "Centralise error handling",
                "description": "Add a @ControllerAdvice to translate exceptions into consistent error responses.",
                "acceptance_criteria": "Errors return a uniform JSON shape with appropriate status codes.",
                "hint": "Use @ControllerAdvice + @ExceptionHandler. Map domain exceptions to 404/409/etc. Don't leak stack traces.",
                "order": 6,
                "depends_on": "JSB-4",
            },
            {
                "jira_key": "JSB-7",
                "title": "Externalise configuration",
                "description": "Move settings to application.yml and support profiles for dev/prod.",
                "acceptance_criteria": "Switching the active profile changes configuration without code changes.",
                "hint": "Use application-{profile}.yml and `spring.profiles.active`. Keep secrets out of the repo (env vars / vault).",
                "order": 7,
                "depends_on": "JSB-1",
            },
        ],
    },
    {
        "technology_slug": "java",
        "title": "Build Tooling, Testing & Maven/Gradle",
        "slug": "java-build-testing-maven",
        "architecture_type": "cicd",
        "description": (
            "Make Java projects reproducible and tested. Manage dependencies and the build lifecycle with "
            "Maven/Gradle, write JUnit 5 tests with Mockito, measure coverage, and produce a runnable "
            "artifact. The professional Java workflow."
        ),
        "objectives": [
            "Manage dependencies and the build lifecycle",
            "Write unit tests with JUnit 5 and mock with Mockito",
            "Measure coverage and enforce a threshold",
            "Package a runnable JAR",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "JBT-1",
                "title": "Set up the build file",
                "description": "Create a pom.xml (or build.gradle) declaring dependencies and the Java version.",
                "acceptance_criteria": "A clean build resolves dependencies and compiles the project.",
                "hint": "Pin the Java release and dependency versions. `mvn compile` / `gradle build` should succeed from a clean checkout.",
                "order": 1,
            },
            {
                "jira_key": "JBT-2",
                "title": "Understand the build lifecycle",
                "description": "Run compile, test, package phases and explain what each produces.",
                "acceptance_criteria": "You can run each phase and describe its output.",
                "hint": "Maven phases: validate→compile→test→package→install. Later phases run earlier ones. `mvn package` builds the JAR.",
                "order": 2,
                "depends_on": "JBT-1",
            },
            {
                "jira_key": "JBT-3",
                "title": "Write JUnit 5 tests",
                "description": "Add JUnit 5 tests for the service with assertions and lifecycle hooks.",
                "acceptance_criteria": "`mvn test` runs the tests green, covering normal and edge cases.",
                "hint": "Use @Test, @BeforeEach, and assertEquals/assertThrows. Test names should describe the behaviour under test.",
                "order": 3,
                "depends_on": "JBT-1",
            },
            {
                "jira_key": "JBT-4",
                "title": "Mock collaborators with Mockito",
                "description": "Unit-test a class in isolation by mocking its dependencies.",
                "acceptance_criteria": "Tests verify behaviour without hitting real collaborators (DB/network).",
                "hint": "Use `@Mock`, `when(...).thenReturn(...)`, and `verify(...)`. Mock the boundary, test the unit's logic.",
                "order": 4,
                "depends_on": "JBT-3",
            },
            {
                "jira_key": "JBT-5",
                "title": "Measure coverage",
                "description": "Add JaCoCo and report/raise coverage on the core module.",
                "acceptance_criteria": "A coverage report is generated and meets the threshold.",
                "hint": "Add the JaCoCo plugin; `mvn test` then `jacoco:report`. Add a coverage check rule that fails the build below the threshold.",
                "order": 5,
                "depends_on": "JBT-3",
            },
            {
                "jira_key": "JBT-6",
                "title": "Package a runnable artifact",
                "description": "Produce an executable JAR (fat/shaded) that runs from the command line.",
                "acceptance_criteria": "`java -jar app.jar` runs the application.",
                "hint": "Use the Spring Boot plugin or maven-shade-plugin to bundle dependencies and set the Main-Class manifest entry.",
                "order": 6,
                "depends_on": "JBT-2",
            },
        ],
    },
    {
        "technology_slug": "java",
        "title": "Concurrency & JVM Performance Tuning",
        "slug": "java-concurrency-jvm-tuning",
        "architecture_type": "custom",
        "description": (
            "Write correct concurrent Java and tune the JVM. Use threads and executors safely, avoid race "
            "conditions with proper synchronisation, diagnose a memory leak from a heap dump, and tune GC. "
            "Advanced skills that separate senior Java engineers."
        ),
        "objectives": [
            "Run work concurrently with executors and futures",
            "Avoid races with synchronization and concurrent collections",
            "Diagnose a leak from a heap dump",
            "Reason about and tune garbage collection",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "JC-1",
                "title": "Run tasks with an ExecutorService",
                "description": "Parallelise independent work using a thread pool and collect results via Futures.",
                "acceptance_criteria": "Work runs concurrently and results are gathered correctly.",
                "hint": "Use `Executors.newFixedThreadPool`, submit Callables, collect from Futures. Always shut the pool down. Prefer executors over raw threads.",
                "order": 1,
            },
            {
                "jira_key": "JC-2",
                "title": "Expose and fix a race condition",
                "description": "Demonstrate a data race on shared state, then fix it correctly.",
                "acceptance_criteria": "The unsynchronised version produces wrong totals; the fixed version is correct under load.",
                "hint": "A shared `int++` from many threads loses updates. Fix with `AtomicInteger`, a lock, or a concurrent collection — not just `volatile`.",
                "order": 2,
                "depends_on": "JC-1",
            },
            {
                "jira_key": "JC-3",
                "title": "Use concurrent collections",
                "description": "Replace externally-synchronised collections with ConcurrentHashMap and friends.",
                "acceptance_criteria": "Concurrent access is correct and contention is reduced.",
                "hint": "`ConcurrentHashMap` allows safe concurrent access without locking the whole map. Use atomic methods like `compute`/`merge`.",
                "order": 3,
                "depends_on": "JC-2",
            },
            {
                "jira_key": "JC-4",
                "title": "Compose async work with CompletableFuture",
                "description": "Chain dependent async operations and combine multiple results.",
                "acceptance_criteria": "Async stages compose with thenApply/thenCompose and combine without blocking.",
                "hint": "Use `thenCompose` for dependent async calls, `thenCombine`/`allOf` to join. Avoid `.get()` on the main path.",
                "order": 4,
                "depends_on": "JC-1",
            },
            {
                "jira_key": "JC-5",
                "title": "Diagnose a memory leak",
                "description": "Given a leaking app, capture a heap dump and identify the retained objects.",
                "acceptance_criteria": "You identify the leaking object type and the retaining reference.",
                "hint": "Trigger/collect a heap dump (jmap or -XX:+HeapDumpOnOutOfMemoryError), open in a heap analyzer, find the dominator tree. Common cause: unbounded caches/static collections.",
                "order": 5,
            },
            {
                "jira_key": "JC-6",
                "title": "Tune garbage collection",
                "description": "Measure GC behaviour, set heap sizes, and choose/justify a collector.",
                "acceptance_criteria": "GC logs show improved pause/throughput after tuning, with reasoning.",
                "hint": "Enable GC logging, set `-Xms/-Xmx`, and pick a collector (G1/ZGC) for your latency vs throughput goal. Measure before and after — don't guess.",
                "order": 6,
                "depends_on": "JC-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # JAVASCRIPT DEVELOPMENT (slug: javascript) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "javascript",
        "title": "JavaScript Fundamentals: The Language Core",
        "slug": "javascript-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Master modern JavaScript. Cover variables and scope, functions and closures, arrays and objects, "
            "array methods, and ES modules, building small utilities along the way. The base for both browser "
            "and Node work."
        ),
        "objectives": [
            "Use let/const, scope, and modern syntax",
            "Write functions, closures, and higher-order functions",
            "Manipulate arrays and objects with built-in methods",
            "Organise code with ES modules",
        ],
        "difficulty": "beginner",
        "estimated_hours": 4,
        "order": 1,
        "tasks": [
            {
                "jira_key": "JS-1",
                "title": "Variables, types, and scope",
                "description": "Write functions demonstrating block scope and the difference between let, const, and var.",
                "acceptance_criteria": "Examples correctly show block scoping and immutability of const bindings.",
                "hint": "Prefer const, then let; avoid var. const binds the reference (objects are still mutable). Show a closure capturing a loop variable.",
                "order": 1,
            },
            {
                "jira_key": "JS-2",
                "title": "Functions and closures",
                "description": "Build a counter factory and a memoize helper using closures.",
                "acceptance_criteria": "The counter keeps private state; memoize caches results across calls.",
                "hint": "A closure captures variables from its defining scope. `makeCounter()` returns a function that increments a private count.",
                "order": 2,
                "depends_on": "JS-1",
            },
            {
                "jira_key": "JS-3",
                "title": "Array methods",
                "description": "Transform data with map/filter/reduce instead of manual loops.",
                "acceptance_criteria": "A reduce computes an aggregate; map/filter produce derived arrays.",
                "hint": "`arr.filter(...).map(...).reduce(...)`. These are declarative and chainable. reduce is the general-purpose fold.",
                "order": 3,
                "depends_on": "JS-1",
            },
            {
                "jira_key": "JS-4",
                "title": "Objects and destructuring",
                "description": "Use object/array destructuring, spread/rest, and shorthand to manipulate structured data.",
                "acceptance_criteria": "Functions accept destructured params and merge objects immutably with spread.",
                "hint": "`const {a, b} = obj`, `[...arr, x]`, `{...obj, key: v}`. Spread creates shallow copies — handy for immutable updates.",
                "order": 4,
                "depends_on": "JS-3",
            },
            {
                "jira_key": "JS-5",
                "title": "ES modules",
                "description": "Split utilities into modules with named and default exports and import them.",
                "acceptance_criteria": "Code is organised into modules that import/export cleanly.",
                "hint": "`export function`, `export default`, and `import { x } from './mod.js'`. Modules give you encapsulation and a clear dependency graph.",
                "order": 5,
                "depends_on": "JS-2",
            },
            {
                "jira_key": "JS-6",
                "title": "Handle errors and edge cases",
                "description": "Add try/catch and input validation to your utilities.",
                "acceptance_criteria": "Invalid input throws or returns a clear result rather than crashing silently.",
                "hint": "Throw `Error` with a message for invalid input; catch where you can recover. Validate at boundaries.",
                "order": 6,
                "depends_on": "JS-3",
            },
        ],
    },
    {
        "technology_slug": "javascript",
        "title": "Asynchronous JavaScript: Promises, async/await & Fetch",
        "slug": "javascript-async",
        "architecture_type": "custom",
        "description": (
            "Conquer async JS. Understand the event loop, work with callbacks and promises, write clean "
            "async/await, fetch from APIs, and run work concurrently. Asynchronous code is everywhere in JS."
        ),
        "objectives": [
            "Reason about the event loop and async ordering",
            "Compose promises and convert callbacks",
            "Write readable async/await with error handling",
            "Fetch data and run requests concurrently",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "JSA-1",
                "title": "Understand the event loop",
                "description": "Predict and verify the output order of sync code, setTimeout, and a resolved promise.",
                "acceptance_criteria": "You correctly explain why microtasks run before the next macrotask.",
                "hint": "Promise callbacks (microtasks) run before setTimeout (macrotasks) after the current sync code. Log to verify ordering.",
                "order": 1,
            },
            {
                "jira_key": "JSA-2",
                "title": "Work with promises",
                "description": "Create and chain promises, handling resolve/reject paths.",
                "acceptance_criteria": "A promise chain handles both success and failure with .then/.catch.",
                "hint": "Return values from .then to chain; a thrown error skips to the next .catch. Always handle rejections.",
                "order": 2,
                "depends_on": "JSA-1",
            },
            {
                "jira_key": "JSA-3",
                "title": "Convert callbacks to promises",
                "description": "Wrap a callback-style function (e.g. setTimeout) into a promise-returning helper.",
                "acceptance_criteria": "A `delay(ms)` helper resolves after the timeout and is awaitable.",
                "hint": "`return new Promise((resolve, reject) => { ... resolve(value) })`. This 'promisifies' callback APIs.",
                "order": 3,
                "depends_on": "JSA-2",
            },
            {
                "jira_key": "JSA-4",
                "title": "Refactor to async/await",
                "description": "Rewrite a promise chain using async/await with try/catch.",
                "acceptance_criteria": "The async version is equivalent and reads sequentially with proper error handling.",
                "hint": "`async function` + `await`. Wrap awaits in try/catch. async/await is sugar over promises — same semantics, clearer code.",
                "order": 4,
                "depends_on": "JSA-2",
            },
            {
                "jira_key": "JSA-5",
                "title": "Fetch data from an API",
                "description": "Use fetch to GET JSON, checking response.ok and parsing the body.",
                "acceptance_criteria": "The code fetches and parses JSON and handles non-2xx responses.",
                "hint": "`const res = await fetch(url); if (!res.ok) throw ...; const data = await res.json();`. fetch only rejects on network errors, not HTTP errors.",
                "order": 5,
                "depends_on": "JSA-4",
            },
            {
                "jira_key": "JSA-6",
                "title": "Run requests concurrently",
                "description": "Fetch multiple resources in parallel with Promise.all and handle partial failures with allSettled.",
                "acceptance_criteria": "Parallel fetches complete together; allSettled reports per-request outcomes.",
                "hint": "`Promise.all([...])` fails fast on any rejection; `Promise.allSettled` returns every result. Choose based on whether you need all-or-nothing.",
                "order": 6,
                "depends_on": "JSA-5",
            },
        ],
    },
    {
        "technology_slug": "javascript",
        "title": "Build an Interactive App with the DOM",
        "slug": "javascript-dom-app",
        "architecture_type": "custom",
        "description": (
            "Build a real browser app in vanilla JS. Manipulate the DOM, handle events with delegation, manage "
            "application state, persist to localStorage, and render dynamically. The core of front-end "
            "development before any framework."
        ),
        "objectives": [
            "Select and manipulate DOM elements",
            "Handle events with delegation",
            "Manage and render application state",
            "Persist data with localStorage",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "JSD-1",
                "title": "Render from data",
                "description": "Render a list (e.g. todos) into the DOM from a JS array.",
                "acceptance_criteria": "The list in the page reflects the underlying data array.",
                "hint": "Build elements with createElement or template strings + innerHTML. Keep a single source of truth (the array) and render from it.",
                "order": 1,
            },
            {
                "jira_key": "JSD-2",
                "title": "Handle add/remove events",
                "description": "Add items via a form and remove them via buttons, updating state and re-rendering.",
                "acceptance_criteria": "Adding/removing items updates both the data and the DOM.",
                "hint": "Prevent default form submission, update the array, then re-render. Update state first, then reflect it in the DOM.",
                "order": 2,
                "depends_on": "JSD-1",
            },
            {
                "jira_key": "JSD-3",
                "title": "Use event delegation",
                "description": "Attach one listener on the container instead of per-item listeners.",
                "acceptance_criteria": "Clicks on dynamically-added items work via a single delegated listener.",
                "hint": "Listen on the parent, inspect `event.target`. Delegation handles items added after load and is more efficient than per-item listeners.",
                "order": 3,
                "depends_on": "JSD-2",
            },
            {
                "jira_key": "JSD-4",
                "title": "Add filtering and derived views",
                "description": "Add filter controls (all/active/done) that render a derived view of the state.",
                "acceptance_criteria": "Switching filters changes what's shown without mutating the underlying data.",
                "hint": "Keep a `filter` in state; compute the visible list from state at render time. Don't mutate the source array when filtering.",
                "order": 4,
                "depends_on": "JSD-2",
            },
            {
                "jira_key": "JSD-5",
                "title": "Persist with localStorage",
                "description": "Save and restore the app state so it survives a page reload.",
                "acceptance_criteria": "Reloading the page restores the previous items and filter.",
                "hint": "`localStorage.setItem(key, JSON.stringify(state))` on change; parse it on load. Guard against corrupt/empty values.",
                "order": 5,
                "depends_on": "JSD-3",
            },
            {
                "jira_key": "JSD-6",
                "title": "Improve accessibility and UX",
                "description": "Add keyboard support, focus management, and ARIA where appropriate.",
                "acceptance_criteria": "The app is usable by keyboard and announces state to assistive tech.",
                "hint": "Manage focus after actions, support Enter/Escape, add aria-labels and roles. Accessibility is part of done, not an afterthought.",
                "order": 6,
                "depends_on": "JSD-4",
            },
        ],
    },
    {
        "technology_slug": "javascript",
        "title": "Build a Node.js REST API",
        "slug": "javascript-node-rest-api",
        "architecture_type": "custom",
        "description": (
            "Build a backend in JavaScript. Create an Express server, structure routes and middleware, persist "
            "data, add validation and auth, and handle errors. Node powers a huge share of modern backends."
        ),
        "objectives": [
            "Build an Express server with routing and middleware",
            "Implement CRUD with a persistence layer",
            "Validate input and authenticate requests",
            "Handle errors and configuration cleanly",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 4,
        "tasks": [
            {
                "jira_key": "JSN-1",
                "title": "Create the Express server",
                "description": "Set up an Express app with a health route and JSON body parsing.",
                "acceptance_criteria": "GET /health returns 200 and JSON bodies are parsed.",
                "hint": "`const app = express(); app.use(express.json());` then define routes and `app.listen(port)`.",
                "order": 1,
            },
            {
                "jira_key": "JSN-2",
                "title": "Structure routes and middleware",
                "description": "Split routes into a router and add logging/CORS middleware.",
                "acceptance_criteria": "Routes are modular; requests are logged and CORS is configured.",
                "hint": "Use `express.Router()` per resource and mount it. Middleware runs in order — put logging early, error handlers last.",
                "order": 2,
                "depends_on": "JSN-1",
            },
            {
                "jira_key": "JSN-3",
                "title": "Implement CRUD with persistence",
                "description": "Add CRUD endpoints backed by a database (or file store) for a resource.",
                "acceptance_criteria": "CRUD works end to end and data persists across restarts.",
                "hint": "Use a DB client/ORM. Keep DB access in a small data layer, not inline in routes. Return correct status codes.",
                "order": 3,
                "depends_on": "JSN-2",
            },
            {
                "jira_key": "JSN-4",
                "title": "Validate request bodies",
                "description": "Validate input with a schema library and return 400 on bad data.",
                "acceptance_criteria": "Invalid payloads are rejected with field-level errors.",
                "hint": "Use zod/joi to define a schema and validate in middleware. Validate at the edge so handlers can trust their inputs.",
                "order": 4,
                "depends_on": "JSN-3",
            },
            {
                "jira_key": "JSN-5",
                "title": "Add JWT authentication",
                "description": "Protect write routes with JWT-based auth middleware.",
                "acceptance_criteria": "Writes require a valid token; invalid/missing tokens return 401.",
                "hint": "Issue a signed JWT on login; verify it in middleware and attach the user to req. Keep the secret in env, not code.",
                "order": 5,
                "depends_on": "JSN-3",
            },
            {
                "jira_key": "JSN-6",
                "title": "Centralise error handling",
                "description": "Add an error-handling middleware returning a consistent JSON error shape.",
                "acceptance_criteria": "Errors return a uniform shape and appropriate status codes.",
                "hint": "Define `app.use((err, req, res, next) => ...)` last. Forward errors with `next(err)`. Don't leak stack traces in prod.",
                "order": 6,
                "depends_on": "JSN-3",
            },
            {
                "jira_key": "JSN-7",
                "title": "Externalise configuration",
                "description": "Load config from environment variables with sane defaults and validation.",
                "acceptance_criteria": "The app reads port/DB/secret from env and fails fast if required config is missing.",
                "hint": "Use dotenv in dev and real env vars in prod. Validate required vars at startup so misconfig fails loudly, not silently.",
                "order": 7,
                "depends_on": "JSN-1",
            },
        ],
    },
    {
        "technology_slug": "javascript",
        "title": "Testing, Bundling & a React SPA",
        "slug": "javascript-react-spa-testing",
        "architecture_type": "custom",
        "description": (
            "Ship a modern front end. Build a component-based React SPA with state and data fetching, test "
            "components, and bundle for production with Vite. The current standard for front-end apps."
        ),
        "objectives": [
            "Build components with props and state",
            "Manage side effects and data fetching",
            "Test components and logic",
            "Bundle and optimise a production build",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "JSR-1",
                "title": "Scaffold the app",
                "description": "Create a Vite + React app and render a root component.",
                "acceptance_criteria": "The dev server runs and renders the root component.",
                "hint": "Use Vite's React template. Components are functions returning JSX. Keep the entrypoint thin.",
                "order": 1,
            },
            {
                "jira_key": "JSR-2",
                "title": "Build components with props",
                "description": "Compose a UI from reusable presentational components driven by props.",
                "acceptance_criteria": "Child components render purely from the props passed in.",
                "hint": "Lift shared state up; pass data down via props. Presentational components should be pure functions of their props.",
                "order": 2,
                "depends_on": "JSR-1",
            },
            {
                "jira_key": "JSR-3",
                "title": "Manage state with hooks",
                "description": "Use useState (and useReducer for complex state) to make the UI interactive.",
                "acceptance_criteria": "User interactions update state and re-render correctly.",
                "hint": "useState for simple state; useReducer when transitions get complex. Never mutate state directly — always set a new value.",
                "order": 3,
                "depends_on": "JSR-2",
            },
            {
                "jira_key": "JSR-4",
                "title": "Fetch data with useEffect",
                "description": "Load data from an API on mount and handle loading/error states.",
                "acceptance_criteria": "The component shows loading, then data or an error.",
                "hint": "useEffect with a dependency array; set loading/data/error state. Clean up (abort) on unmount to avoid setting state after unmount.",
                "order": 4,
                "depends_on": "JSR-3",
            },
            {
                "jira_key": "JSR-5",
                "title": "Test components",
                "description": "Write tests with React Testing Library that assert on rendered behaviour.",
                "acceptance_criteria": "Tests render components and assert user-visible behaviour, not internals.",
                "hint": "Query by role/text like a user would; fire events and assert on the result. Test behaviour, not implementation details.",
                "order": 5,
                "depends_on": "JSR-3",
            },
            {
                "jira_key": "JSR-6",
                "title": "Build and optimise for production",
                "description": "Produce a production bundle and inspect/optimise its size.",
                "acceptance_criteria": "A production build is generated; obvious size wins (code splitting) are applied.",
                "hint": "`vite build` outputs an optimised bundle. Use route-based code splitting (lazy/Suspense) and check the bundle report for large deps.",
                "order": 6,
                "depends_on": "JSR-4",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # HTML & WEB SERVERS (slug: html) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "html",
        "title": "HTML & CSS Fundamentals: Build a Web Page",
        "slug": "html-css-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Build the web from scratch. Write semantic HTML, style it with CSS, lay out with Flexbox/Grid, "
            "and make it responsive and accessible. The foundation of everything that runs in a browser."
        ),
        "objectives": [
            "Write semantic, well-structured HTML",
            "Style elements with the CSS box model and selectors",
            "Lay out pages with Flexbox and Grid",
            "Make pages responsive and accessible",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "HTM-1",
                "title": "Structure a semantic document",
                "description": "Build a page using header, nav, main, article, and footer with proper headings.",
                "acceptance_criteria": "The page uses semantic landmarks and a single logical heading hierarchy.",
                "hint": "Use semantic elements over generic divs. One <h1>, then nested <h2>/<h3>. Semantics help SEO and screen readers.",
                "order": 1,
            },
            {
                "jira_key": "HTM-2",
                "title": "Style with the box model",
                "description": "Apply margins, padding, borders, and colours; understand box-sizing.",
                "acceptance_criteria": "Spacing is predictable with box-sizing: border-box applied.",
                "hint": "Set `box-sizing: border-box` so padding/border don't blow out widths. Use a consistent spacing scale.",
                "order": 2,
                "depends_on": "HTM-1",
            },
            {
                "jira_key": "HTM-3",
                "title": "Lay out with Flexbox",
                "description": "Build a navigation bar and card row using Flexbox.",
                "acceptance_criteria": "Items align and distribute correctly with flex properties.",
                "hint": "`display: flex`, then justify-content/align-items/gap. Flexbox is ideal for one-dimensional layouts (rows or columns).",
                "order": 3,
                "depends_on": "HTM-2",
            },
            {
                "jira_key": "HTM-4",
                "title": "Build a Grid layout",
                "description": "Create a responsive content grid using CSS Grid.",
                "acceptance_criteria": "The grid reflows columns based on available width.",
                "hint": "`display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr))`. Grid is for two-dimensional layouts.",
                "order": 4,
                "depends_on": "HTM-3",
            },
            {
                "jira_key": "HTM-5",
                "title": "Make it responsive",
                "description": "Add media queries and fluid units so the page works on mobile and desktop.",
                "acceptance_criteria": "Layout adapts cleanly across small and large viewports.",
                "hint": "Mobile-first: base styles for small screens, then `@media (min-width: ...)` to enhance. Use rem/%/fr over fixed px.",
                "order": 5,
                "depends_on": "HTM-4",
            },
            {
                "jira_key": "HTM-6",
                "title": "Ensure accessibility",
                "description": "Add alt text, labels, sufficient contrast, and a logical tab order.",
                "acceptance_criteria": "Images have alt text, form controls have labels, and contrast passes.",
                "hint": "Every img needs alt; every input needs a <label>. Check colour contrast (WCAG AA). Test by tabbing through the page.",
                "order": 6,
                "depends_on": "HTM-1",
            },
        ],
    },
    {
        "technology_slug": "html",
        "title": "Forms, Validation & Accessibility",
        "slug": "html-forms-validation",
        "architecture_type": "custom",
        "description": (
            "Build forms that work for everyone. Use the right input types, native and custom validation, "
            "accessible error messaging, and a smooth submission flow. Forms are where most user data and most "
            "accessibility bugs live."
        ),
        "objectives": [
            "Choose correct input types and structure",
            "Use native HTML5 validation",
            "Add accessible error handling",
            "Handle submission and feedback",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 2,
        "tasks": [
            {
                "jira_key": "HF-1",
                "title": "Build a structured form",
                "description": "Create a registration form with appropriate input types, labels, and fieldsets.",
                "acceptance_criteria": "Each control has an associated label; related fields are grouped in fieldsets.",
                "hint": "Use type=email/tel/date etc. Associate labels via for/id. Group with <fieldset>/<legend>. Right input types give mobile keyboards and validation for free.",
                "order": 1,
            },
            {
                "jira_key": "HF-2",
                "title": "Add native validation",
                "description": "Use required, pattern, min/max, and type-based validation.",
                "acceptance_criteria": "The browser blocks submission on invalid fields with built-in messaging.",
                "hint": "Add `required`, `pattern`, `minlength`. The browser validates before submit. Style invalid fields with `:invalid`.",
                "order": 2,
                "depends_on": "HF-1",
            },
            {
                "jira_key": "HF-3",
                "title": "Add accessible error messages",
                "description": "Show validation errors linked to fields with aria-describedby and aria-live.",
                "acceptance_criteria": "Errors are announced to screen readers and tied to their fields.",
                "hint": "Link the error text via aria-describedby; use aria-live='polite' so updates are announced. Don't rely on colour alone.",
                "order": 3,
                "depends_on": "HF-2",
            },
            {
                "jira_key": "HF-4",
                "title": "Customise validation with the Constraint API",
                "description": "Use JS and setCustomValidity for rules HTML can't express (e.g. password match).",
                "acceptance_criteria": "A custom rule (matching passwords) blocks submission with a clear message.",
                "hint": "Use the Constraint Validation API: `field.setCustomValidity('...')` and `checkValidity()`. Keep native messaging where you can.",
                "order": 4,
                "depends_on": "HF-2",
            },
            {
                "jira_key": "HF-5",
                "title": "Handle submission",
                "description": "Intercept submit, prevent default, and show success/error feedback.",
                "acceptance_criteria": "Submitting a valid form shows feedback without a full page reload.",
                "hint": "Listen for `submit`, `preventDefault()`, validate, then send/handle. Give immediate, clear feedback.",
                "order": 5,
                "depends_on": "HF-3",
            },
            {
                "jira_key": "HF-6",
                "title": "Manage focus and keyboard flow",
                "description": "Ensure focus moves to the first error and the form is fully keyboard-operable.",
                "acceptance_criteria": "On error, focus lands on the first invalid field; the whole form works by keyboard.",
                "hint": "Call `.focus()` on the first invalid field after a failed submit. Test the entire flow with only the keyboard.",
                "order": 6,
                "depends_on": "HF-5",
            },
        ],
    },
    {
        "technology_slug": "html",
        "title": "Configure Nginx as a Web Server",
        "slug": "html-nginx-web-server",
        "architecture_type": "custom",
        "description": (
            "Serve real sites with Nginx. Serve static files, configure virtual hosts, set up HTTPS, tune "
            "caching and compression, and add a reverse proxy. The bridge from writing pages to operating the "
            "server that delivers them."
        ),
        "objectives": [
            "Serve static content from Nginx",
            "Configure name-based virtual hosts",
            "Enable HTTPS and HTTP→HTTPS redirect",
            "Tune caching, compression, and reverse proxying",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "HN-1",
                "title": "Serve a static site",
                "description": "Configure Nginx to serve a static site from a document root.",
                "acceptance_criteria": "`curl localhost` returns the index page from the configured root.",
                "hint": "Set `root /var/www/site;` and `index index.html;` in a server block. Test with `nginx -t` before reloading.",
                "order": 1,
            },
            {
                "jira_key": "HN-2",
                "title": "Configure virtual hosts",
                "description": "Serve two sites by server_name on the same IP.",
                "acceptance_criteria": "Requests with different Host headers serve different sites.",
                "hint": "Two server blocks with different `server_name`. Test with `curl -H 'Host: site2.local' localhost`.",
                "order": 2,
                "depends_on": "HN-1",
            },
            {
                "jira_key": "HN-3",
                "title": "Enable HTTPS",
                "description": "Add a TLS certificate and serve the site over HTTPS, redirecting HTTP.",
                "acceptance_criteria": "HTTPS serves the site; HTTP 301-redirects to HTTPS.",
                "hint": "Add `listen 443 ssl;` with ssl_certificate/key. Add a port-80 server that `return 301 https://$host$request_uri;`.",
                "order": 3,
                "depends_on": "HN-1",
            },
            {
                "jira_key": "HN-4",
                "title": "Enable compression and caching",
                "description": "Turn on gzip and set far-future cache headers for static assets.",
                "acceptance_criteria": "Responses are gzip-compressed and static assets carry long cache headers.",
                "hint": "Enable `gzip on` with sensible types. Use `expires` / Cache-Control for hashed assets. Verify with `curl -I` headers.",
                "order": 4,
                "depends_on": "HN-1",
            },
            {
                "jira_key": "HN-5",
                "title": "Add a reverse proxy",
                "description": "Proxy /api to a backend application while serving the static site at /.",
                "acceptance_criteria": "Requests to /api reach the backend; / serves static files.",
                "hint": "Add a `location /api { proxy_pass http://127.0.0.1:3000; }` and pass through Host/X-Forwarded-* headers.",
                "order": 5,
                "depends_on": "HN-3",
            },
            {
                "jira_key": "HN-6",
                "title": "Add security headers and rate limiting",
                "description": "Set HSTS/X-Content-Type-Options and basic request rate limiting.",
                "acceptance_criteria": "Security headers are present and abusive request rates are throttled.",
                "hint": "Add `add_header` for HSTS/nosniff. Use `limit_req_zone`/`limit_req` to cap request rates per IP.",
                "order": 6,
                "depends_on": "HN-3",
            },
        ],
    },
    {
        "technology_slug": "html",
        "title": "Performance, SEO & Web Vitals",
        "slug": "html-performance-seo",
        "architecture_type": "custom",
        "description": (
            "Make a site fast and discoverable. Optimise images and the critical render path, add meta/SEO and "
            "structured data, and improve Core Web Vitals. Performance and SEO directly drive real-world "
            "outcomes."
        ),
        "objectives": [
            "Optimise images and asset loading",
            "Improve the critical rendering path",
            "Add SEO meta tags and structured data",
            "Measure and improve Core Web Vitals",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "HP-1",
                "title": "Audit current performance",
                "description": "Run a Lighthouse-style audit and record the baseline scores and key metrics.",
                "acceptance_criteria": "You have baseline LCP/CLS/TBT numbers and a list of opportunities.",
                "hint": "Use browser devtools Lighthouse. Note the biggest opportunities — usually images, render-blocking resources, and layout shift.",
                "order": 1,
            },
            {
                "jira_key": "HP-2",
                "title": "Optimise images",
                "description": "Serve responsive, properly sized, modern-format images with lazy loading.",
                "acceptance_criteria": "Images use srcset/sizes, modern formats, and loading=lazy where appropriate.",
                "hint": "Use `srcset`/`sizes`, WebP/AVIF, and `loading=lazy` for below-the-fold images. Always set width/height to reserve space.",
                "order": 2,
                "depends_on": "HP-1",
            },
            {
                "jira_key": "HP-3",
                "title": "Optimise the critical path",
                "description": "Defer non-critical JS/CSS and preload key resources.",
                "acceptance_criteria": "Render-blocking resources are reduced; key assets are preloaded.",
                "hint": "Use `defer`/`async` on scripts, inline critical CSS, and `<link rel=preload>` for key fonts/assets. Fewer round trips before first paint.",
                "order": 3,
                "depends_on": "HP-1",
            },
            {
                "jira_key": "HP-4",
                "title": "Add SEO meta and Open Graph",
                "description": "Add title, description, canonical, and Open Graph/Twitter card tags.",
                "acceptance_criteria": "Each page has a unique title/description, a canonical, and social preview tags.",
                "hint": "Unique <title> and meta description per page; add canonical to avoid duplicates; OG tags control link previews.",
                "order": 4,
            },
            {
                "jira_key": "HP-5",
                "title": "Add structured data",
                "description": "Add JSON-LD structured data so search engines understand the content.",
                "acceptance_criteria": "Valid JSON-LD is present and passes a structured-data validator.",
                "hint": "Embed schema.org JSON-LD in a <script type='application/ld+json'>. Validate it; rich results depend on correct markup.",
                "order": 5,
                "depends_on": "HP-4",
            },
            {
                "jira_key": "HP-6",
                "title": "Fix Core Web Vitals",
                "description": "Address LCP, CLS, and INP issues and re-measure to confirm improvement.",
                "acceptance_criteria": "Re-audit shows improved LCP/CLS/INP versus the baseline.",
                "hint": "LCP: prioritise the hero image/text. CLS: reserve space for media/ads. INP: reduce long tasks. Measure again after each fix.",
                "order": 6,
                "depends_on": "HP-3",
            },
        ],
    },
    {
        "technology_slug": "html",
        "title": "Deploy a Production Static Site with CI/CD",
        "slug": "html-static-site-deploy",
        "architecture_type": "cicd",
        "description": (
            "Take a site live the modern way. Build with a static toolchain, automate deploys in CI, put a CDN "
            "and HTTPS in front, add caching/cache-busting, and wire up custom domains. End-to-end web "
            "delivery."
        ),
        "objectives": [
            "Build a site with a static toolchain",
            "Automate build and deploy in CI/CD",
            "Front the site with a CDN and HTTPS",
            "Configure caching, cache-busting, and a custom domain",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 5,
        "tasks": [
            {
                "jira_key": "HD-1",
                "title": "Set up a build pipeline",
                "description": "Configure a static build (bundler/SSG) that outputs hashed, production-ready assets.",
                "acceptance_criteria": "A build command produces an optimised dist/ with content-hashed filenames.",
                "hint": "Use Vite/Eleventy/etc. Content hashes in filenames enable long-term caching with safe cache-busting on change.",
                "order": 1,
            },
            {
                "jira_key": "HD-2",
                "title": "Automate deploy in CI",
                "description": "Create a CI workflow that builds and deploys on push to main.",
                "acceptance_criteria": "Pushing to main triggers a build and publishes the site.",
                "hint": "Add a GitHub Actions/GitLab CI job: install, build, deploy. Store deploy credentials as CI secrets.",
                "order": 2,
                "depends_on": "HD-1",
            },
            {
                "jira_key": "HD-3",
                "title": "Serve via CDN with HTTPS",
                "description": "Put a CDN in front of the origin and serve over HTTPS.",
                "acceptance_criteria": "The site is served via the CDN over HTTPS with a valid certificate.",
                "hint": "Point the CDN at your origin/bucket and enable managed TLS. A CDN cuts latency by serving from edge locations.",
                "order": 3,
                "depends_on": "HD-2",
            },
            {
                "jira_key": "HD-4",
                "title": "Configure caching and invalidation",
                "description": "Set long cache TTLs for hashed assets and short/no-cache for HTML, with invalidation on deploy.",
                "acceptance_criteria": "Hashed assets cache long-term; HTML updates appear immediately after deploy.",
                "hint": "Immutable, long TTL for hashed files; no-cache for index.html. Invalidate the CDN (or rely on hashed names) on each deploy.",
                "order": 4,
                "depends_on": "HD-3",
            },
            {
                "jira_key": "HD-5",
                "title": "Wire up a custom domain",
                "description": "Point a custom domain at the CDN with correct DNS and certificate.",
                "acceptance_criteria": "The custom domain serves the site over HTTPS.",
                "hint": "Add the DNS records (CNAME/ALIAS) the CDN requires and validate the cert. Confirm both apex and www behave as intended.",
                "order": 5,
                "depends_on": "HD-3",
            },
            {
                "jira_key": "HD-6",
                "title": "Add a deploy smoke test",
                "description": "Add a post-deploy check that fails the pipeline if the live site is broken.",
                "acceptance_criteria": "A failing live check (non-200/missing marker) fails the deploy.",
                "hint": "Curl the deployed URL for 200 and a known string after deploy. Catch broken deploys before users do.",
                "order": 6,
                "depends_on": "HD-2",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # SHELL SCRIPTING (slug: shell-script) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "shell-script",
        "title": "Bash Fundamentals: Variables, Loops & Conditionals",
        "slug": "shell-bash-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Learn Bash properly. Cover variables and quoting, conditionals and loops, command substitution, "
            "and exit codes by building small scripts. The foundation for all automation on Unix systems."
        ),
        "objectives": [
            "Use variables, quoting, and parameter expansion",
            "Write conditionals and loops",
            "Use command substitution and exit codes",
            "Read input and arguments",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "SH-1",
                "title": "Variables and quoting",
                "description": "Write a script using variables, parameter expansion, and correct quoting.",
                "acceptance_criteria": "The script handles values with spaces correctly via quoting.",
                "hint": "Always quote variable expansions: \"$var\". Use ${var:-default} for defaults. Unquoted vars split on whitespace — a classic bug.",
                "order": 1,
            },
            {
                "jira_key": "SH-2",
                "title": "Conditionals",
                "description": "Branch on file existence and string/number comparisons.",
                "acceptance_criteria": "The script takes different paths based on file/argument tests.",
                "hint": "Use `[[ -f file ]]`, `[[ \"$a\" == \"$b\" ]]`, `(( n > 0 ))`. Prefer `[[ ]]` over `[ ]` in Bash.",
                "order": 2,
                "depends_on": "SH-1",
            },
            {
                "jira_key": "SH-3",
                "title": "Loops",
                "description": "Iterate over files and a list with for/while loops.",
                "acceptance_criteria": "A loop processes each item in a directory safely.",
                "hint": "`for f in *.log; do ...; done`. To read lines safely use `while IFS= read -r line`. Avoid parsing `ls`.",
                "order": 3,
                "depends_on": "SH-2",
            },
            {
                "jira_key": "SH-4",
                "title": "Command substitution and pipes",
                "description": "Capture command output into variables and chain commands with pipes.",
                "acceptance_criteria": "The script computes a value from command output (e.g. line count) and acts on it.",
                "hint": "Use `$(command)` for substitution. Pipe to filters like grep/awk. Quote the result when expanding.",
                "order": 4,
                "depends_on": "SH-1",
            },
            {
                "jira_key": "SH-5",
                "title": "Exit codes and arguments",
                "description": "Read positional arguments and return meaningful exit codes.",
                "acceptance_criteria": "The script validates argument count and exits non-zero on misuse.",
                "hint": "Use $1, $2, $#, and $@. `exit 1` on error, 0 on success. Check `$#` and print usage if wrong.",
                "order": 5,
                "depends_on": "SH-2",
            },
            {
                "jira_key": "SH-6",
                "title": "Functions",
                "description": "Refactor repeated logic into functions with local variables.",
                "acceptance_criteria": "Functions encapsulate logic and use local to avoid leaking variables.",
                "hint": "Declare `local` inside functions. Return status via exit codes; 'return' values via stdout (echo) captured by the caller.",
                "order": 6,
                "depends_on": "SH-5",
            },
        ],
    },
    {
        "technology_slug": "shell-script",
        "title": "Text Processing with grep, sed & awk",
        "slug": "shell-text-processing",
        "architecture_type": "custom",
        "description": (
            "Wield the classic Unix text toolkit. Filter with grep and regex, edit streams with sed, and "
            "compute with awk, then compose them into pipelines that parse real log files. Indispensable for "
            "ops and data wrangling."
        ),
        "objectives": [
            "Match patterns with grep and regular expressions",
            "Transform streams with sed",
            "Extract and compute fields with awk",
            "Compose multi-tool pipelines",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 2,
        "tasks": [
            {
                "jira_key": "TXT-1",
                "title": "Filter with grep and regex",
                "description": "Extract matching lines from a log using basic and extended regex.",
                "acceptance_criteria": "grep returns exactly the intended lines (e.g. errors) from the log.",
                "hint": "Use `grep -E` for extended regex, `-i` for case-insensitive, `-c` to count. Anchor with ^ and $ where needed.",
                "order": 1,
            },
            {
                "jira_key": "TXT-2",
                "title": "Edit streams with sed",
                "description": "Perform substitutions and deletions on a stream with sed.",
                "acceptance_criteria": "sed transforms the input (e.g. redacts IPs) as specified.",
                "hint": "`sed 's/pattern/replacement/g'`. Use `-i` to edit in place (with a backup suffix). Use capture groups with \\1.",
                "order": 2,
                "depends_on": "TXT-1",
            },
            {
                "jira_key": "TXT-3",
                "title": "Extract fields with awk",
                "description": "Print and reformat specific columns from structured text with awk.",
                "acceptance_criteria": "awk prints the chosen fields with a custom output format.",
                "hint": "`awk '{print $1, $4}'`; set the field separator with -F. awk splits each line into $1..$NF automatically.",
                "order": 3,
            },
            {
                "jira_key": "TXT-4",
                "title": "Compute with awk",
                "description": "Use awk to sum/average a column and group by a key.",
                "acceptance_criteria": "awk computes per-group totals from the data.",
                "hint": "Accumulate in arrays: `{sum[$1]+=$2} END{for (k in sum) print k, sum[k]}`. awk has full programmability.",
                "order": 4,
                "depends_on": "TXT-3",
            },
            {
                "jira_key": "TXT-5",
                "title": "Build a log-analysis pipeline",
                "description": "Combine grep/sed/awk/sort/uniq into a pipeline that produces a top-N report.",
                "acceptance_criteria": "The pipeline outputs the top N entries (e.g. top IPs) from a log.",
                "hint": "`grep ... | awk '{print $1}' | sort | uniq -c | sort -rn | head`. Each tool does one job; pipes compose them.",
                "order": 5,
                "depends_on": "TXT-4",
            },
            {
                "jira_key": "TXT-6",
                "title": "Wrap it in a reusable script",
                "description": "Turn the pipeline into a parameterised script accepting a file and N.",
                "acceptance_criteria": "The script takes a log path and N and prints the report.",
                "hint": "Accept args, validate them, then run the pipeline. Quote paths. Add a usage message.",
                "order": 6,
                "depends_on": "TXT-5",
            },
        ],
    },
    {
        "technology_slug": "shell-script",
        "title": "Robust Scripts: Error Handling & Safety",
        "slug": "shell-robust-error-handling",
        "architecture_type": "custom",
        "description": (
            "Write scripts that fail safely. Use strict mode, trap errors and clean up, validate inputs, log "
            "properly, and run linting with shellcheck. The difference between a throwaway script and one you "
            "trust in production."
        ),
        "objectives": [
            "Apply strict mode and proper error handling",
            "Trap signals and clean up reliably",
            "Validate inputs and dependencies",
            "Log well and lint with shellcheck",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 3,
        "tasks": [
            {
                "jira_key": "SR-1",
                "title": "Enable strict mode",
                "description": "Add set -euo pipefail and explain what each flag prevents.",
                "acceptance_criteria": "The script aborts on errors, unset variables, and failed pipe stages.",
                "hint": "`set -euo pipefail`: -e exit on error, -u error on unset vars, -o pipefail catches failures mid-pipe. The safe-Bash baseline.",
                "order": 1,
            },
            {
                "jira_key": "SR-2",
                "title": "Trap errors and clean up",
                "description": "Use trap to remove temp files and report the failing line on exit.",
                "acceptance_criteria": "Temp files are cleaned up even when the script errors out.",
                "hint": "`trap 'rm -f \"$tmp\"' EXIT` for cleanup; `trap 'echo failed at line $LINENO' ERR` for diagnostics. Use `mktemp` for temp files.",
                "order": 2,
                "depends_on": "SR-1",
            },
            {
                "jira_key": "SR-3",
                "title": "Validate inputs and dependencies",
                "description": "Check required arguments and that needed commands exist before running.",
                "acceptance_criteria": "Missing args or missing tools produce a clear error and non-zero exit.",
                "hint": "`command -v jq >/dev/null || { echo 'jq required' >&2; exit 1; }`. Validate early, fail loudly.",
                "order": 3,
                "depends_on": "SR-1",
            },
            {
                "jira_key": "SR-4",
                "title": "Add logging",
                "description": "Add leveled log functions that write to stderr with timestamps.",
                "acceptance_criteria": "The script logs info/warn/error to stderr with timestamps.",
                "hint": "Write logs to stderr (>&2) so stdout stays clean for data. Prefix with a timestamp and level. Add a --verbose toggle.",
                "order": 4,
                "depends_on": "SR-1",
            },
            {
                "jira_key": "SR-5",
                "title": "Make operations idempotent",
                "description": "Ensure re-running the script is safe (guards before mutating actions).",
                "acceptance_criteria": "Running the script twice produces the same end state without errors.",
                "hint": "Check before you act (mkdir -p, test existence). Idempotency means safe retries — vital for automation.",
                "order": 5,
                "depends_on": "SR-3",
            },
            {
                "jira_key": "SR-6",
                "title": "Lint with shellcheck",
                "description": "Run shellcheck and fix all warnings.",
                "acceptance_criteria": "`shellcheck script.sh` reports no warnings.",
                "hint": "shellcheck catches quoting bugs, unsafe expansions, and pitfalls. Treat its warnings as errors; wire it into CI.",
                "order": 6,
                "depends_on": "SR-1",
            },
        ],
    },
    {
        "technology_slug": "shell-script",
        "title": "Automation Toolkit: Backups, Monitoring & Cron",
        "slug": "shell-automation-toolkit",
        "architecture_type": "custom",
        "description": (
            "Automate real operations with shell. Build a backup script, a disk/service monitor with alerting, "
            "and schedule them with cron/systemd timers. The everyday glue that keeps systems running."
        ),
        "objectives": [
            "Write a parameterised backup script",
            "Monitor disk/services and alert on thresholds",
            "Schedule jobs with cron and systemd timers",
            "Rotate logs and report results",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "SA-1",
                "title": "Write a backup script",
                "description": "Create a script that archives a directory with a timestamp and rotates old backups.",
                "acceptance_criteria": "Running it creates a timestamped archive and prunes archives older than N days.",
                "hint": "`tar czf backup-$(date +%F).tar.gz dir`. Prune with `find backups -mtime +7 -delete`. Use strict mode and logging.",
                "order": 1,
            },
            {
                "jira_key": "SA-2",
                "title": "Monitor disk usage",
                "description": "Write a script that warns when any filesystem exceeds a usage threshold.",
                "acceptance_criteria": "The script flags filesystems over the threshold with their usage.",
                "hint": "Parse `df -P` with awk, compare the use% to a threshold, and emit a warning line per offending mount.",
                "order": 2,
            },
            {
                "jira_key": "SA-3",
                "title": "Monitor a service",
                "description": "Check that a service/process is up and attempt a restart if not.",
                "acceptance_criteria": "A stopped service is detected and a restart is attempted with the result logged.",
                "hint": "`systemctl is-active --quiet svc || systemctl restart svc`. Log the action. Avoid restart loops with a backoff/limit.",
                "order": 3,
            },
            {
                "jira_key": "SA-4",
                "title": "Add alerting",
                "description": "Send an alert (email/webhook) when a check fails.",
                "acceptance_criteria": "A failed check produces an alert via the configured channel.",
                "hint": "Pipe a message to `mail`, or curl a webhook. Make the channel configurable via env. Don't spam — alert on state change.",
                "order": 4,
                "depends_on": "SA-2",
            },
            {
                "jira_key": "SA-5",
                "title": "Schedule with cron",
                "description": "Add crontab entries to run the backup nightly and the monitor every 5 minutes.",
                "acceptance_criteria": "`crontab -l` shows the jobs with correct schedules and absolute paths.",
                "hint": "Use absolute paths in cron (its environment is minimal). Redirect output to a log. Test the schedule with the right cron fields.",
                "order": 5,
                "depends_on": "SA-1",
            },
            {
                "jira_key": "SA-6",
                "title": "Convert to a systemd timer",
                "description": "Reimplement the backup schedule as a systemd service + timer.",
                "acceptance_criteria": "`systemctl list-timers` shows the backup timer; it triggers the service.",
                "hint": "Write a oneshot .service and a .timer with OnCalendar. systemd timers give logging, dependencies, and missed-run handling cron lacks.",
                "order": 6,
                "depends_on": "SA-5",
            },
        ],
    },
    {
        "technology_slug": "shell-script",
        "title": "Build a Production-Grade CLI in Bash",
        "slug": "shell-production-cli",
        "architecture_type": "custom",
        "description": (
            "Engineer a polished command-line tool. Add subcommands and flag parsing, help and usage, config "
            "files, dry-run mode, and tests with bats. Treat shell scripts as real software."
        ),
        "objectives": [
            "Parse options and subcommands",
            "Provide help, usage, and a dry-run mode",
            "Load configuration from files/env",
            "Test the CLI with bats",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 5,
        "tasks": [
            {
                "jira_key": "SC-1",
                "title": "Parse flags with getopts",
                "description": "Use getopts to parse short options with arguments and a verbose flag.",
                "acceptance_criteria": "The CLI parses flags correctly and rejects unknown options.",
                "hint": "`while getopts \"f:v\" opt; do case $opt in ...; esac; done`. Shift off parsed options afterward. getopts handles the standard short-flag grammar.",
                "order": 1,
            },
            {
                "jira_key": "SC-2",
                "title": "Add subcommands",
                "description": "Dispatch to subcommands (e.g. add/list/remove) via a case on the first argument.",
                "acceptance_criteria": "Each subcommand routes to its own function; unknown ones show usage.",
                "hint": "Take $1 as the subcommand, shift, then dispatch in a case. Keep each subcommand a function. This is the git-style CLI pattern.",
                "order": 2,
                "depends_on": "SC-1",
            },
            {
                "jira_key": "SC-3",
                "title": "Provide help and usage",
                "description": "Add a usage function and -h/--help, plus per-subcommand help.",
                "acceptance_criteria": "`tool -h` and `tool <cmd> -h` print clear usage.",
                "hint": "Centralise a usage() that prints to stderr and exits non-zero on misuse, zero on explicit --help. Good help is part of the UX.",
                "order": 3,
                "depends_on": "SC-2",
            },
            {
                "jira_key": "SC-4",
                "title": "Load configuration",
                "description": "Read defaults from a config file and allow env/flags to override.",
                "acceptance_criteria": "Config precedence is flags > env > config file > built-in defaults.",
                "hint": "Source a config file if present, read env vars, then apply flags last. Document the precedence. Don't source untrusted files.",
                "order": 4,
                "depends_on": "SC-2",
            },
            {
                "jira_key": "SC-5",
                "title": "Add a dry-run mode",
                "description": "Support --dry-run that prints actions without performing them.",
                "acceptance_criteria": "With --dry-run, mutating actions are printed, not executed.",
                "hint": "Gate side effects behind a run() helper that echoes in dry-run mode. Dry-run builds user trust for destructive tools.",
                "order": 5,
                "depends_on": "SC-3",
            },
            {
                "jira_key": "SC-6",
                "title": "Test the CLI with bats",
                "description": "Write bats tests covering subcommands, flag parsing, and error paths.",
                "acceptance_criteria": "`bats tests/` runs green, covering success and failure cases.",
                "hint": "bats-core lets you assert on output and status: `run tool add x; [ \"$status\" -eq 0 ]`. Test the unhappy paths too.",
                "order": 6,
                "depends_on": "SC-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # DEVOPS (slug: devops) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "devops",
        "title": "DevOps Fundamentals: Git, Branching & Collaboration",
        "slug": "devops-git-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Start with the bedrock of DevOps: version control done well. Master Git basics, a sensible "
            "branching workflow, pull requests, merge-conflict resolution, and tagging. Everything in DevOps "
            "flows from a clean Git history."
        ),
        "objectives": [
            "Use core Git operations confidently",
            "Adopt a branching and pull-request workflow",
            "Resolve merge conflicts cleanly",
            "Tag releases and read history",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "DVG-1",
                "title": "Initialise and commit",
                "description": "Create a repo, make atomic commits with good messages, and inspect the log.",
                "acceptance_criteria": "The repo has several focused commits with clear messages.",
                "hint": "Stage intentionally (`git add -p`), commit small and often. Write imperative messages ('Add X', not 'Added X').",
                "order": 1,
            },
            {
                "jira_key": "DVG-2",
                "title": "Branch and merge",
                "description": "Create a feature branch, make changes, and merge it back to main.",
                "acceptance_criteria": "A feature branch is merged into main with history intact.",
                "hint": "`git switch -c feature/x`, commit, then merge. Keep main always working; do work on branches.",
                "order": 2,
                "depends_on": "DVG-1",
            },
            {
                "jira_key": "DVG-3",
                "title": "Resolve a merge conflict",
                "description": "Create a conflict between two branches and resolve it correctly.",
                "acceptance_criteria": "The conflict is resolved and the merged result is correct.",
                "hint": "Conflicts show <<<<<<< / ======= / >>>>>>> markers. Edit to the intended result, remove markers, then `git add` and commit.",
                "order": 3,
                "depends_on": "DVG-2",
            },
            {
                "jira_key": "DVG-4",
                "title": "Use a pull-request workflow",
                "description": "Push a branch and open a PR with a description and review checklist.",
                "acceptance_criteria": "A PR exists with a clear description; main is protected from direct pushes.",
                "hint": "Push the branch, open a PR, describe the why. PR review + branch protection is how teams keep quality high.",
                "order": 4,
                "depends_on": "DVG-2",
            },
            {
                "jira_key": "DVG-5",
                "title": "Rebase and clean history",
                "description": "Rebase a feature branch onto updated main and tidy commits.",
                "acceptance_criteria": "The branch replays cleanly on top of main with a tidy history.",
                "hint": "`git rebase main` replays your commits on the latest base. Rebase local work; avoid rebasing shared/published branches.",
                "order": 5,
                "depends_on": "DVG-3",
            },
            {
                "jira_key": "DVG-6",
                "title": "Tag a release",
                "description": "Create an annotated tag for a release and understand semantic versioning.",
                "acceptance_criteria": "An annotated tag (e.g. v1.0.0) exists and is pushed.",
                "hint": "`git tag -a v1.0.0 -m '...'` then push tags. Semver: MAJOR.MINOR.PATCH — breaking.feature.fix.",
                "order": 6,
                "depends_on": "DVG-4",
            },
        ],
    },
    {
        "technology_slug": "devops",
        "title": "CI/CD Pipeline: Build, Test & Deploy",
        "slug": "devops-cicd-pipeline",
        "architecture_type": "cicd",
        "description": (
            "Automate the path from commit to production. Build a CI pipeline that tests and builds on every "
            "push, add quality gates, build and push a container, and deploy automatically with a manual prod "
            "approval. The heart of DevOps."
        ),
        "objectives": [
            "Run tests and builds automatically on push",
            "Add quality gates (lint, coverage, scan)",
            "Build and publish a container image",
            "Deploy with environments and approvals",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 2,
        "tasks": [
            {
                "jira_key": "CD-1",
                "title": "Create the CI workflow",
                "description": "Add a pipeline that checks out code, installs deps, and runs tests on every push/PR.",
                "acceptance_criteria": "Every push triggers a run that fails if tests fail.",
                "hint": "Define a workflow (GitHub Actions/GitLab CI) with steps to install and `run tests`. Cache dependencies for speed.",
                "order": 1,
            },
            {
                "jira_key": "CD-2",
                "title": "Add quality gates",
                "description": "Add lint, formatting, and coverage-threshold checks that block merges on failure.",
                "acceptance_criteria": "A lint error or low coverage fails the pipeline.",
                "hint": "Add separate jobs/steps for lint and coverage with a fail-under threshold. Gates keep main green.",
                "order": 2,
                "depends_on": "CD-1",
            },
            {
                "jira_key": "CD-3",
                "title": "Build and push an image",
                "description": "Build a container image and push it to a registry, tagged with the commit SHA.",
                "acceptance_criteria": "A successful pipeline publishes a SHA-tagged image to the registry.",
                "hint": "Authenticate with registry secrets, build with caching, tag with the SHA. Build once, deploy that exact artifact.",
                "order": 3,
                "depends_on": "CD-1",
            },
            {
                "jira_key": "CD-4",
                "title": "Scan the image",
                "description": "Add a vulnerability scan that blocks promotion on critical findings.",
                "acceptance_criteria": "A critical CVE in the image fails the pipeline.",
                "hint": "Run trivy/scout as a gate after build. Shift security left — catch vulns before deploy, not in prod.",
                "order": 4,
                "depends_on": "CD-3",
            },
            {
                "jira_key": "CD-5",
                "title": "Deploy to staging automatically",
                "description": "Deploy the built image to a staging environment on every successful main build.",
                "acceptance_criteria": "Merges to main auto-deploy to staging.",
                "hint": "Use a deploy job scoped to the main branch and a staging environment. Run a smoke test after deploy.",
                "order": 5,
                "depends_on": "CD-3",
            },
            {
                "jira_key": "CD-6",
                "title": "Gate production with approval",
                "description": "Add a production deploy that requires a manual approval and deploys the staged artifact.",
                "acceptance_criteria": "Prod deploy waits for an approval and deploys the same image staged earlier.",
                "hint": "Use a protected 'production' environment requiring reviewers. Promote the tested image — never rebuild for prod.",
                "order": 6,
                "depends_on": "CD-5",
            },
            {
                "jira_key": "CD-7",
                "title": "Add rollback",
                "description": "Provide a one-click/one-command rollback to the previous known-good image.",
                "acceptance_criteria": "You can roll back to the prior image quickly and verifiably.",
                "hint": "Keep previous image tags; redeploy the last good one. Fast rollback beats slow forward-fix during incidents.",
                "order": 7,
                "depends_on": "CD-6",
            },
        ],
    },
    {
        "technology_slug": "devops",
        "title": "Observability: Metrics, Logs & Alerts",
        "slug": "devops-observability-stack",
        "architecture_type": "custom",
        "description": (
            "Make systems observable. Instrument an app with metrics, centralise logs, build dashboards, and "
            "define actionable alerts on SLOs. You can't operate what you can't see."
        ),
        "objectives": [
            "Expose and collect application metrics",
            "Centralise and query logs",
            "Build dashboards for the golden signals",
            "Define SLO-based, actionable alerts",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 3,
        "tasks": [
            {
                "jira_key": "OBS-1",
                "title": "Expose application metrics",
                "description": "Instrument the app to expose request rate, errors, and latency on a /metrics endpoint.",
                "acceptance_criteria": "/metrics exposes counters/histograms for the golden signals.",
                "hint": "Use a Prometheus client library. Track a request counter, an error counter, and a latency histogram. These are the RED metrics.",
                "order": 1,
            },
            {
                "jira_key": "OBS-2",
                "title": "Collect metrics with Prometheus",
                "description": "Configure Prometheus to scrape the app and confirm targets are healthy.",
                "acceptance_criteria": "Prometheus shows the app target UP and stores its metrics.",
                "hint": "Add a scrape_config pointing at the app. Check Targets in the Prometheus UI. Query a metric to confirm ingestion.",
                "order": 2,
                "depends_on": "OBS-1",
            },
            {
                "jira_key": "OBS-3",
                "title": "Centralise logs",
                "description": "Ship structured application logs to a central log store and query them.",
                "acceptance_criteria": "App logs are searchable centrally with structured fields.",
                "hint": "Emit JSON logs with fields (level, request_id, latency). Ship to Loki/ELK. Correlate logs with traces/metrics via shared ids.",
                "order": 3,
            },
            {
                "jira_key": "OBS-4",
                "title": "Build a dashboard",
                "description": "Create a Grafana dashboard for request rate, error rate, and latency percentiles.",
                "acceptance_criteria": "The dashboard shows live RED metrics with p50/p95/p99 latency.",
                "hint": "Use PromQL: `rate(requests_total[5m])`, error ratio, and histogram_quantile for percentiles. Group panels by service.",
                "order": 4,
                "depends_on": "OBS-2",
            },
            {
                "jira_key": "OBS-5",
                "title": "Define SLOs and alerts",
                "description": "Set an availability/latency SLO and alert when the error budget burns too fast.",
                "acceptance_criteria": "An alert fires when the SLO is threatened, not on every blip.",
                "hint": "Define an SLO (e.g. 99.9% success). Alert on burn rate, not raw spikes. Alerts should be actionable, not noisy.",
                "order": 5,
                "depends_on": "OBS-4",
            },
            {
                "jira_key": "OBS-6",
                "title": "Route and test alerts",
                "description": "Route alerts to a channel and verify the notification path end to end.",
                "acceptance_criteria": "A modelled breach delivers an alert to the configured channel with context.",
                "hint": "Configure Alertmanager routing to email/Slack/pager. Include runbook links in the alert. Test by forcing a breach.",
                "order": 6,
                "depends_on": "OBS-5",
            },
        ],
    },
    {
        "technology_slug": "devops",
        "title": "GitOps & Infrastructure Automation",
        "slug": "devops-gitops-automation",
        "architecture_type": "custom",
        "description": (
            "Operate infrastructure declaratively. Manage infra and app config in Git as the single source of "
            "truth, reconcile automatically, separate environments, manage secrets, and audit every change. "
            "The modern operations model."
        ),
        "objectives": [
            "Treat Git as the source of truth for infra/app state",
            "Reconcile desired state automatically",
            "Separate environments declaratively",
            "Manage secrets and audit changes",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 4,
        "tasks": [
            {
                "jira_key": "GO-1",
                "title": "Define desired state in Git",
                "description": "Store the deployment manifests/config for an app in a Git repository.",
                "acceptance_criteria": "The app's desired state lives entirely in version-controlled manifests.",
                "hint": "Keep manifests (K8s/compose/IaC) in Git. The repo, not the cluster, is the source of truth in GitOps.",
                "order": 1,
            },
            {
                "jira_key": "GO-2",
                "title": "Reconcile state automatically",
                "description": "Set up a controller/pipeline that applies the Git state to the environment on change.",
                "acceptance_criteria": "Committing a manifest change rolls out to the environment automatically.",
                "hint": "Use Argo CD/Flux or a CI apply step. The agent continuously reconciles actual state to match Git.",
                "order": 2,
                "depends_on": "GO-1",
            },
            {
                "jira_key": "GO-3",
                "title": "Detect and correct drift",
                "description": "Change the live environment out-of-band and confirm reconciliation reverts it.",
                "acceptance_criteria": "Manual drift is detected and reverted to the Git-declared state.",
                "hint": "Edit the live resource manually; the GitOps agent should report drift and (if auto-sync) revert it. Git wins.",
                "order": 3,
                "depends_on": "GO-2",
            },
            {
                "jira_key": "GO-4",
                "title": "Separate environments",
                "description": "Structure the repo so dev/staging/prod are distinct, with environment overlays.",
                "acceptance_criteria": "Each environment has its own config derived from a shared base.",
                "hint": "Use Kustomize overlays or per-env directories. Share a base, override per environment. Avoid copy-paste divergence.",
                "order": 4,
                "depends_on": "GO-1",
            },
            {
                "jira_key": "GO-5",
                "title": "Manage secrets in GitOps",
                "description": "Store secrets safely (sealed/encrypted) so they can live in Git without exposure.",
                "acceptance_criteria": "Secrets are committed encrypted and decrypted only in the target environment.",
                "hint": "Use Sealed Secrets / SOPS / external secret operators. Never commit plaintext secrets — encrypt before they hit Git.",
                "order": 5,
                "depends_on": "GO-2",
            },
            {
                "jira_key": "GO-6",
                "title": "Audit and roll back via Git",
                "description": "Use Git history to audit who changed what and roll back by reverting a commit.",
                "acceptance_criteria": "Reverting a commit rolls the environment back to the prior state.",
                "hint": "Every change is a commit — that's your audit log. `git revert` + reconcile is your rollback. Reviews gate prod changes.",
                "order": 6,
                "depends_on": "GO-3",
            },
        ],
    },
    {
        "technology_slug": "devops",
        "title": "SRE Capstone: Reliability, Load Testing & Incident Response",
        "slug": "devops-sre-capstone",
        "architecture_type": "custom",
        "description": (
            "Operate a service like an SRE. Define SLOs and error budgets, load-test to find limits, add "
            "autoscaling and graceful degradation, run a chaos/game-day exercise, and write a postmortem. The "
            "DevOps zero-to-hero capstone."
        ),
        "objectives": [
            "Define SLIs/SLOs and error budgets",
            "Load-test to find capacity limits",
            "Add autoscaling and graceful degradation",
            "Run an incident game-day and write a postmortem",
        ],
        "difficulty": "advanced",
        "estimated_hours": 6,
        "order": 5,
        "tasks": [
            {
                "jira_key": "SRE-1",
                "title": "Define SLIs and SLOs",
                "description": "Pick service-level indicators and set realistic objectives with an error budget.",
                "acceptance_criteria": "Documented SLIs/SLOs with an explicit error budget exist.",
                "hint": "SLIs: availability, latency. SLO: e.g. 99.9% over 30d. Error budget = 1 - SLO. The budget governs how much risk you can take.",
                "order": 1,
            },
            {
                "jira_key": "SRE-2",
                "title": "Load-test the service",
                "description": "Run a load test ramping traffic to find the throughput and latency knee.",
                "acceptance_criteria": "You identify the request rate at which latency/errors degrade.",
                "hint": "Use k6/Locust to ramp load. Watch where p95 latency and error rate climb — that's your capacity limit.",
                "order": 2,
                "depends_on": "SRE-1",
            },
            {
                "jira_key": "SRE-3",
                "title": "Add autoscaling",
                "description": "Configure autoscaling so the service adds capacity under load and removes it when idle.",
                "acceptance_criteria": "Under load the service scales out; load removal scales it back in.",
                "hint": "Scale on a leading signal (CPU/RPS/latency). Re-run the load test to confirm it keeps SLOs under the previous breaking load.",
                "order": 3,
                "depends_on": "SRE-2",
            },
            {
                "jira_key": "SRE-4",
                "title": "Add graceful degradation",
                "description": "Add timeouts, retries with backoff, and a circuit breaker / fallback for a dependency.",
                "acceptance_criteria": "When a dependency fails, the service degrades gracefully instead of cascading.",
                "hint": "Set client timeouts, bounded retries with jitter, and a circuit breaker. Fail fast and shed load rather than collapse.",
                "order": 4,
                "depends_on": "SRE-2",
            },
            {
                "jira_key": "SRE-5",
                "title": "Run a chaos game-day",
                "description": "Inject a failure (kill an instance, add latency) and observe detection and recovery.",
                "acceptance_criteria": "The failure is detected by alerts and the system recovers within target.",
                "hint": "Announce a game-day, inject one controlled failure, and time detection→mitigation→recovery. Validate your alerts actually fire.",
                "order": 5,
                "depends_on": "SRE-3",
            },
            {
                "jira_key": "SRE-6",
                "title": "Write a blameless postmortem",
                "description": "Document the game-day incident: timeline, impact, root cause, and action items.",
                "acceptance_criteria": "A blameless postmortem with a timeline and concrete follow-ups exists.",
                "hint": "Focus on systems, not people. Capture timeline, contributing factors, and specific, owned action items. Learning > blame.",
                "order": 6,
                "depends_on": "SRE-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # NVIDIA GPU & CUDA (slug: gpu) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "gpu",
        "title": "GPU Fundamentals: Drivers, CUDA & nvidia-smi",
        "slug": "gpu-fundamentals-drivers-cuda",
        "architecture_type": "custom",
        "description": (
            "Get a GPU server working from scratch. Install the right driver and CUDA toolkit, verify the "
            "stack with nvidia-smi, and run your first GPU workload. The foundation for all GPU and ML "
            "infrastructure work."
        ),
        "objectives": [
            "Install the NVIDIA driver and CUDA toolkit",
            "Inspect GPUs with nvidia-smi",
            "Run and verify a GPU workload",
            "Understand the driver/CUDA/runtime stack",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "GPU-1",
                "title": "Identify the GPU hardware",
                "description": "Detect the installed NVIDIA GPU(s) and confirm the kernel sees the PCI device.",
                "acceptance_criteria": "`lspci | grep -i nvidia` lists the GPU(s).",
                "hint": "Use `lspci | grep -i nvidia` and `nvidia-smi -L` (once drivers are in). Confirm the device is present before installing drivers.",
                "order": 1,
            },
            {
                "jira_key": "GPU-2",
                "title": "Install the NVIDIA driver",
                "description": "Install the recommended driver and verify the kernel module loads.",
                "acceptance_criteria": "`nvidia-smi` runs and shows the driver version and GPU.",
                "hint": "Install the driver package, reboot, then `lsmod | grep nvidia` and `nvidia-smi`. Match the driver to your kernel and CUDA needs.",
                "order": 2,
                "depends_on": "GPU-1",
            },
            {
                "jira_key": "GPU-3",
                "title": "Install the CUDA toolkit",
                "description": "Install a CUDA toolkit version compatible with the driver and confirm nvcc works.",
                "acceptance_criteria": "`nvcc --version` reports the installed CUDA version.",
                "hint": "Pick a CUDA version the driver supports (driver is forward-compatible to a point). Add CUDA to PATH/LD_LIBRARY_PATH.",
                "order": 3,
                "depends_on": "GPU-2",
            },
            {
                "jira_key": "GPU-4",
                "title": "Read nvidia-smi output",
                "description": "Interpret utilization, memory, temperature, power, and running processes from nvidia-smi.",
                "acceptance_criteria": "You can explain each key field and identify GPU memory in use.",
                "hint": "nvidia-smi shows util%, memory used/total, temp, power, and per-process memory. Use `nvidia-smi dmon` for a live stream.",
                "order": 4,
                "depends_on": "GPU-2",
            },
            {
                "jira_key": "GPU-5",
                "title": "Run a GPU workload",
                "description": "Run a sample CUDA program (or a small framework job) and confirm it executes on the GPU.",
                "acceptance_criteria": "A workload runs on the GPU and shows up in nvidia-smi's process list.",
                "hint": "Run a CUDA sample or `python -c 'import torch; print(torch.cuda.is_available())'`. Watch utilization rise in nvidia-smi.",
                "order": 5,
                "depends_on": "GPU-3",
            },
            {
                "jira_key": "GPU-6",
                "title": "Map the software stack",
                "description": "Document how the kernel module, driver, CUDA runtime, and framework fit together.",
                "acceptance_criteria": "A diagram/notes show the layers and their version-compatibility constraints.",
                "hint": "Kernel module ↔ user-space driver ↔ CUDA runtime ↔ framework (PyTorch/TF). Version skew here is the #1 source of GPU setup pain.",
                "order": 6,
                "depends_on": "GPU-5",
            },
        ],
    },
    {
        "technology_slug": "gpu",
        "title": "GPU Monitoring, Health & Diagnostics",
        "slug": "gpu-monitoring-health",
        "architecture_type": "custom",
        "description": (
            "Keep GPUs healthy. Continuously monitor utilization and memory, watch thermals and power, run "
            "health checks and diagnostics, and triage common failures like ECC errors and thermal "
            "throttling. Operational GPU skills."
        ),
        "objectives": [
            "Monitor utilization, memory, and processes over time",
            "Track thermals, power, and clocks",
            "Run health checks and read ECC/Xid errors",
            "Diagnose throttling and stuck processes",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 2,
        "tasks": [
            {
                "jira_key": "GPM-1",
                "title": "Continuously monitor usage",
                "description": "Stream GPU utilization and memory and capture a usage profile under load.",
                "acceptance_criteria": "You produce a time series of util/memory during a workload.",
                "hint": "`nvidia-smi dmon` or `nvidia-smi --query-gpu=... --format=csv -l 1` logs a stream. Capture during a real job to profile usage.",
                "order": 1,
            },
            {
                "jira_key": "GPM-2",
                "title": "Track thermals and power",
                "description": "Record temperature, power draw, and clock speeds and relate them to load.",
                "acceptance_criteria": "You can show temp/power/clock trends and their relationship to utilization.",
                "hint": "Query temperature.gpu, power.draw, clocks.sm. As temp rises, watch for clock reduction (throttling).",
                "order": 2,
                "depends_on": "GPM-1",
            },
            {
                "jira_key": "GPM-3",
                "title": "Detect thermal/power throttling",
                "description": "Identify when the GPU throttles and determine whether it's thermal or power-limited.",
                "acceptance_criteria": "You can point to throttle reasons and the limiting factor.",
                "hint": "`nvidia-smi -q -d PERFORMANCE` shows clocks-throttle-reasons. SW thermal slowdown vs HW power cap tells you what to fix (cooling vs power).",
                "order": 3,
                "depends_on": "GPM-2",
            },
            {
                "jira_key": "GPM-4",
                "title": "Check ECC and Xid errors",
                "description": "Inspect ECC error counts and scan logs for Xid errors indicating GPU faults.",
                "acceptance_criteria": "You can report ECC counts and locate any Xid errors with their meaning.",
                "hint": "`nvidia-smi -q -d ECC` for ECC counts; grep dmesg/journal for 'Xid'. Xid codes map to specific GPU fault classes.",
                "order": 4,
            },
            {
                "jira_key": "GPM-5",
                "title": "Triage a stuck/zombie process",
                "description": "Find a process holding GPU memory after it should have exited and reclaim the memory.",
                "acceptance_criteria": "The orphaned GPU memory is identified and freed.",
                "hint": "`nvidia-smi` lists PIDs holding memory. If a job died but memory is held, kill the PID; as a last resort reset the GPU (`nvidia-smi --gpu-reset`).",
                "order": 5,
                "depends_on": "GPM-1",
            },
            {
                "jira_key": "GPM-6",
                "title": "Set up alerting",
                "description": "Export GPU metrics and alert on high temp, ECC errors, or low availability.",
                "acceptance_criteria": "An alert fires on a modelled thermal/ECC threshold breach.",
                "hint": "Use DCGM exporter (or scrape nvidia-smi) into Prometheus, then alert on temp/ECC/util. Treat ECC errors as a hardware warning.",
                "order": 6,
                "depends_on": "GPM-4",
            },
        ],
    },
    {
        "technology_slug": "gpu",
        "title": "Multi-GPU, MIG & Resource Partitioning",
        "slug": "gpu-multi-mig-partitioning",
        "architecture_type": "custom",
        "description": (
            "Share GPUs efficiently. Pin workloads to specific GPUs, partition an A100-class GPU with MIG, "
            "understand NVLink topology, and allocate GPU resources to multiple tenants. Advanced GPU "
            "infrastructure."
        ),
        "objectives": [
            "Target specific GPUs for workloads",
            "Partition a GPU with MIG",
            "Understand multi-GPU topology and NVLink",
            "Allocate GPU resources to multiple consumers",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "GMG-1",
                "title": "Pin a workload to a GPU",
                "description": "Restrict a process to specific GPUs and verify isolation.",
                "acceptance_criteria": "The workload uses only the selected GPU(s).",
                "hint": "`CUDA_VISIBLE_DEVICES=0` exposes only GPU 0 to the process. Confirm in nvidia-smi that only that GPU is used.",
                "order": 1,
            },
            {
                "jira_key": "GMG-2",
                "title": "Inspect topology",
                "description": "Examine the GPU interconnect topology (PCIe vs NVLink) between devices.",
                "acceptance_criteria": "You can describe which GPUs are NVLink-connected vs PCIe.",
                "hint": "`nvidia-smi topo -m` shows the link matrix (NV# = NVLink, PIX/PHB = PCIe). Topology affects multi-GPU performance.",
                "order": 2,
            },
            {
                "jira_key": "GMG-3",
                "title": "Enable MIG",
                "description": "Turn on MIG mode on a supported GPU.",
                "acceptance_criteria": "`nvidia-smi` shows the GPU in MIG-enabled mode.",
                "hint": "`nvidia-smi -mig 1` (requires a MIG-capable GPU and no active workloads). MIG partitions one physical GPU into isolated instances.",
                "order": 3,
                "depends_on": "GMG-1",
            },
            {
                "jira_key": "GMG-4",
                "title": "Create MIG instances",
                "description": "Create GPU instances and compute instances of a chosen profile.",
                "acceptance_criteria": "Multiple MIG instances exist and appear as separate devices.",
                "hint": "List profiles with `nvidia-smi mig -lgip`, then create GIs/CIs. Each instance has isolated memory and compute — true hardware partitioning.",
                "order": 4,
                "depends_on": "GMG-3",
            },
            {
                "jira_key": "GMG-5",
                "title": "Run isolated workloads on MIG",
                "description": "Run separate workloads on different MIG instances and confirm isolation.",
                "acceptance_criteria": "Workloads on different MIG instances don't contend for each other's memory/compute.",
                "hint": "Target a MIG instance via its UUID in CUDA_VISIBLE_DEVICES. Isolation means one tenant can't starve another.",
                "order": 5,
                "depends_on": "GMG-4",
            },
            {
                "jira_key": "GMG-6",
                "title": "Allocate GPUs to tenants",
                "description": "Define an allocation scheme mapping GPUs/MIG slices to teams/jobs and document it.",
                "acceptance_criteria": "An allocation policy assigns specific GPU resources to each consumer.",
                "hint": "Map full GPUs vs MIG slices to workloads by their needs (latency-sensitive vs batch). In K8s this is the device plugin's job.",
                "order": 6,
                "depends_on": "GMG-5",
            },
        ],
    },
    {
        "technology_slug": "gpu",
        "title": "Containerised GPU Workloads",
        "slug": "gpu-containerized-workloads",
        "architecture_type": "custom",
        "description": (
            "Run GPU jobs in containers. Set up the NVIDIA Container Toolkit, run CUDA inside Docker, build a "
            "GPU-enabled image, and schedule GPU pods on Kubernetes. How modern ML/HPC actually ships."
        ),
        "objectives": [
            "Enable GPU access for Docker containers",
            "Run CUDA workloads in containers",
            "Build a GPU-ready container image",
            "Schedule GPU workloads on Kubernetes",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "GC-1",
                "title": "Install the NVIDIA Container Toolkit",
                "description": "Install and configure the toolkit so Docker can access GPUs.",
                "acceptance_criteria": "`docker run --gpus all nvidia/cuda nvidia-smi` shows the GPU inside the container.",
                "hint": "Install nvidia-container-toolkit and configure the Docker runtime. Test with the CUDA base image and `--gpus all`.",
                "order": 1,
            },
            {
                "jira_key": "GC-2",
                "title": "Run a CUDA container",
                "description": "Run a containerised CUDA workload and confirm it uses the GPU.",
                "acceptance_criteria": "A CUDA job runs in a container and appears in nvidia-smi on the host.",
                "hint": "Pick a CUDA tag matching your driver. Pass `--gpus all` (or specific device ids). The container needs no driver — it uses the host's.",
                "order": 2,
                "depends_on": "GC-1",
            },
            {
                "jira_key": "GC-3",
                "title": "Build a GPU-enabled image",
                "description": "Write a Dockerfile from a CUDA base that installs a GPU framework and your code.",
                "acceptance_criteria": "The built image runs your GPU workload with `--gpus all`.",
                "hint": "FROM nvidia/cuda:<ver>-runtime, install the framework, copy code. Keep CUDA versions consistent with the host driver.",
                "order": 3,
                "depends_on": "GC-2",
            },
            {
                "jira_key": "GC-4",
                "title": "Limit GPUs per container",
                "description": "Expose only specific GPUs to a container and verify the restriction.",
                "acceptance_criteria": "The container sees only the allotted GPU(s).",
                "hint": "`--gpus '\"device=0,1\"'` exposes specific devices. Useful for sharing a multi-GPU host across containers.",
                "order": 4,
                "depends_on": "GC-2",
            },
            {
                "jira_key": "GC-5",
                "title": "Schedule a GPU pod on Kubernetes",
                "description": "Deploy the NVIDIA device plugin and schedule a pod requesting a GPU.",
                "acceptance_criteria": "A pod requesting nvidia.com/gpu is scheduled and runs on a GPU node.",
                "hint": "Install the NVIDIA k8s device plugin (DaemonSet). Request `resources.limits.nvidia.com/gpu: 1`. The scheduler places it on a GPU node.",
                "order": 5,
                "depends_on": "GC-3",
            },
            {
                "jira_key": "GC-6",
                "title": "Verify GPU scheduling and limits",
                "description": "Confirm GPUs are tracked as schedulable resources and over-request is rejected.",
                "acceptance_criteria": "Requesting more GPUs than the node has leaves the pod Pending.",
                "hint": "`kubectl describe node` shows nvidia.com/gpu capacity/allocatable. GPUs are integer, non-overcommittable resources by default.",
                "order": 6,
                "depends_on": "GC-5",
            },
        ],
    },
    {
        "technology_slug": "gpu",
        "title": "GPU Performance Tuning & Benchmarking",
        "slug": "gpu-performance-tuning",
        "architecture_type": "custom",
        "description": (
            "Get the most from expensive GPUs. Benchmark compute and memory bandwidth, profile a workload to "
            "find bottlenecks, tune batch size and data loading, and optimise multi-GPU scaling. Squeeze "
            "throughput from the hardware."
        ),
        "objectives": [
            "Benchmark compute and memory bandwidth",
            "Profile a workload to find bottlenecks",
            "Tune batching and the input pipeline",
            "Improve multi-GPU scaling efficiency",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "GT-1",
                "title": "Benchmark the GPU",
                "description": "Run compute and memory-bandwidth benchmarks to establish capability baselines.",
                "acceptance_criteria": "You record peak FLOPS and memory bandwidth figures for the GPU.",
                "hint": "Use CUDA sample bandwidthTest and a GEMM benchmark. Compare to the datasheet to see how close you get to peak.",
                "order": 1,
            },
            {
                "jira_key": "GT-2",
                "title": "Profile a workload",
                "description": "Profile a real workload to find whether it is compute-, memory-, or IO-bound.",
                "acceptance_criteria": "You classify the bottleneck with profiler evidence.",
                "hint": "Use Nsight Systems/Compute (or framework profiler). Look at GPU utilization vs data-loading gaps. Low util often means an input-pipeline stall.",
                "order": 2,
                "depends_on": "GT-1",
            },
            {
                "jira_key": "GT-3",
                "title": "Tune batch size",
                "description": "Sweep batch size to maximise throughput without exhausting memory.",
                "acceptance_criteria": "You find the batch size that maximises throughput within memory limits.",
                "hint": "Larger batches improve GPU utilization until you hit an OOM. Watch nvidia-smi memory; find the sweet spot just below the limit.",
                "order": 3,
                "depends_on": "GT-2",
            },
            {
                "jira_key": "GT-4",
                "title": "Optimise the input pipeline",
                "description": "Remove data-loading stalls with prefetching/parallel loading so the GPU stays busy.",
                "acceptance_criteria": "GPU utilization rises after the input pipeline is parallelised.",
                "hint": "Use multiple loader workers, prefetch, and pinned memory. If the GPU waits on data, fix the CPU/IO side first.",
                "order": 4,
                "depends_on": "GT-2",
            },
            {
                "jira_key": "GT-5",
                "title": "Scale across multiple GPUs",
                "description": "Run the workload on multiple GPUs and measure scaling efficiency.",
                "acceptance_criteria": "You report the speedup and scaling efficiency vs a single GPU.",
                "hint": "Use data-parallel training across GPUs. Ideal is linear; measure actual/ideal. Communication overhead (NVLink helps) limits scaling.",
                "order": 5,
                "depends_on": "GT-3",
            },
            {
                "jira_key": "GT-6",
                "title": "Document the tuning results",
                "description": "Summarise the bottleneck, the changes, and the throughput gained at each step.",
                "acceptance_criteria": "A report shows before/after throughput and the reasoning for each optimisation.",
                "hint": "Tie each change to a measured gain. Reproducible benchmarks + reasoning make the optimisation defensible and repeatable.",
                "order": 6,
                "depends_on": "GT-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # BARE METAL & IPMI (slug: baremetal) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "baremetal",
        "title": "Bare Metal Fundamentals: IPMI & Remote Management",
        "slug": "baremetal-ipmi-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Manage servers without standing in the data center. Use IPMI to check power, sensors, and event "
            "logs, control power remotely, and access the serial console. The foundation of bare-metal "
            "operations."
        ),
        "objectives": [
            "Query server health and sensors over IPMI",
            "Control power state remotely",
            "Read and clear the system event log",
            "Access the remote serial console",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "BM-1",
                "title": "Connect to the BMC",
                "description": "Use ipmitool to connect to the baseboard management controller and read device info.",
                "acceptance_criteria": "`ipmitool ... mc info` returns the BMC details.",
                "hint": "`ipmitool -I lanplus -H <bmc-ip> -U <user> -P <pass> mc info`. The BMC runs independently of the host OS/power.",
                "order": 1,
            },
            {
                "jira_key": "BM-2",
                "title": "Read sensors",
                "description": "Query temperature, fan, and voltage sensors and identify any out-of-range readings.",
                "acceptance_criteria": "`ipmitool sdr list` shows sensor readings with their status.",
                "hint": "`ipmitool sdr list` (or `sensor`) lists readings and thresholds. Watch for 'cr'/'nc' (critical/non-critical) states.",
                "order": 2,
                "depends_on": "BM-1",
            },
            {
                "jira_key": "BM-3",
                "title": "Check and control power",
                "description": "Read the chassis power status, then power-cycle the server remotely.",
                "acceptance_criteria": "You can show power status and perform a controlled power cycle.",
                "hint": "`ipmitool chassis power status`; control with `power on/off/cycle/reset`. Use soft shutdown when the OS is up.",
                "order": 3,
                "depends_on": "BM-1",
            },
            {
                "jira_key": "BM-4",
                "title": "Read the system event log",
                "description": "View the SEL to find recent hardware events and errors.",
                "acceptance_criteria": "`ipmitool sel list` shows logged events; you can interpret them.",
                "hint": "`ipmitool sel list` shows hardware events (power, ECC, thermal). `sel elist` adds detail. The SEL is your hardware audit trail.",
                "order": 4,
                "depends_on": "BM-1",
            },
            {
                "jira_key": "BM-5",
                "title": "Access the serial console",
                "description": "Use Serial-over-LAN to access the server console remotely.",
                "acceptance_criteria": "`ipmitool sol activate` gives an interactive console.",
                "hint": "`ipmitool ... sol activate` (deactivate to release). SOL works even when networking in the OS is down — great for boot/BIOS access.",
                "order": 5,
                "depends_on": "BM-1",
            },
            {
                "jira_key": "BM-6",
                "title": "Configure BMC networking and users",
                "description": "Set the BMC LAN settings and create a dedicated management user.",
                "acceptance_criteria": "The BMC has correct LAN config and a scoped management user.",
                "hint": "`ipmitool lan print 1` and `lan set`; manage users with `user list`/`user set`. Never leave default credentials on a BMC.",
                "order": 6,
                "depends_on": "BM-1",
            },
        ],
    },
    {
        "technology_slug": "baremetal",
        "title": "Automated OS Provisioning with PXE",
        "slug": "baremetal-pxe-provisioning",
        "architecture_type": "custom",
        "description": (
            "Install operating systems at scale, untouched. Build a PXE boot environment with DHCP/TFTP, serve "
            "an automated install, and provision a server end to end over the network. The basis of fleet "
            "provisioning."
        ),
        "objectives": [
            "Build a PXE boot environment (DHCP/TFTP)",
            "Serve a bootable installer over the network",
            "Drive an unattended OS install",
            "Provision a bare-metal server end to end",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 2,
        "tasks": [
            {
                "jira_key": "PXE-1",
                "title": "Configure DHCP for PXE",
                "description": "Set up a DHCP server that hands out addresses and points clients to the boot server.",
                "acceptance_criteria": "A PXE client gets an IP and the next-server/boot-file options.",
                "hint": "Set `next-server` and `filename` in dhcpd.conf. PXE clients ask DHCP where to fetch their bootloader.",
                "order": 1,
            },
            {
                "jira_key": "PXE-2",
                "title": "Serve the bootloader via TFTP",
                "description": "Run a TFTP server hosting the network bootloader (pxelinux/iPXE).",
                "acceptance_criteria": "The client downloads and runs the bootloader over TFTP.",
                "hint": "Place the bootloader and config in the TFTP root. PXE fetches the bootloader via TFTP, which then loads the kernel.",
                "order": 2,
                "depends_on": "PXE-1",
            },
            {
                "jira_key": "PXE-3",
                "title": "Serve the installer kernel/initrd",
                "description": "Make the installer kernel and initrd available and configure the boot menu to load them.",
                "acceptance_criteria": "The client boots into the installer environment.",
                "hint": "Point the boot menu entry at the kernel/initrd (via TFTP or HTTP). HTTP is faster than TFTP for large initrds.",
                "order": 3,
                "depends_on": "PXE-2",
            },
            {
                "jira_key": "PXE-4",
                "title": "Author an unattended install",
                "description": "Create a kickstart/preseed/autoinstall file that fully automates the installation.",
                "acceptance_criteria": "The installer runs without prompts, partitioning and configuring per the file.",
                "hint": "Kickstart (RHEL) / preseed (Debian) / autoinstall (Ubuntu) script disk layout, users, packages. Serve it over HTTP and reference it in the kernel args.",
                "order": 4,
                "depends_on": "PXE-3",
            },
            {
                "jira_key": "PXE-5",
                "title": "Provision a server end to end",
                "description": "Boot a target server via PXE and complete an unattended install to first boot.",
                "acceptance_criteria": "The server installs unattended and boots into the new OS.",
                "hint": "Set the server to PXE boot (via BIOS/IPMI), trigger it, and watch the SOL console. It should install and reboot into the OS hands-free.",
                "order": 5,
                "depends_on": "PXE-4",
            },
            {
                "jira_key": "PXE-6",
                "title": "Run a post-install hook",
                "description": "Add a post-install step that registers the host or kicks off configuration management.",
                "acceptance_criteria": "After install, the host runs a post step (e.g. pulls config / phones home).",
                "hint": "Use the installer's %post / late-commands to drop SSH keys and trigger Ansible/cloud-init. This bridges provisioning to configuration.",
                "order": 6,
                "depends_on": "PXE-5",
            },
        ],
    },
    {
        "technology_slug": "baremetal",
        "title": "Storage & RAID Configuration",
        "slug": "baremetal-storage-raid",
        "architecture_type": "custom",
        "description": (
            "Build resilient server storage. Configure hardware/software RAID, understand the RAID levels and "
            "their trade-offs, monitor array health, and recover from a failed disk. Protecting data at the "
            "hardware layer."
        ),
        "objectives": [
            "Choose appropriate RAID levels",
            "Build hardware or software RAID arrays",
            "Monitor array and disk health",
            "Recover from a failed disk",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "RAID-1",
                "title": "Inventory the disks",
                "description": "Enumerate the physical disks and the RAID controller (or plan for software RAID).",
                "acceptance_criteria": "All disks and the controller (if any) are identified.",
                "hint": "Use `lsblk`, `smartctl --scan`, and the controller CLI (storcli/megacli) if present. Know your hardware before building arrays.",
                "order": 1,
            },
            {
                "jira_key": "RAID-2",
                "title": "Choose a RAID level",
                "description": "Select a RAID level for a given workload and justify the redundancy/performance/capacity trade-off.",
                "acceptance_criteria": "You can justify RAID 1/5/6/10 for the scenario.",
                "hint": "RAID1 mirrors (safe, 50% capacity); RAID5 stripe+parity (1-disk tolerance); RAID6 (2-disk); RAID10 (speed+redundancy). Match to the workload.",
                "order": 2,
                "depends_on": "RAID-1",
            },
            {
                "jira_key": "RAID-3",
                "title": "Build the array",
                "description": "Create the RAID array (mdadm for software, or via the controller) and a filesystem on it.",
                "acceptance_criteria": "The array is created, synced, and mounted with a filesystem.",
                "hint": "Software: `mdadm --create ... --level=... --raid-devices=N`. Wait for the initial sync (`/proc/mdstat`). Then mkfs and mount.",
                "order": 3,
                "depends_on": "RAID-2",
            },
            {
                "jira_key": "RAID-4",
                "title": "Monitor array health",
                "description": "Check array status and per-disk SMART health, and set up failure notification.",
                "acceptance_criteria": "Array state and disk SMART are reported; a failure would notify you.",
                "hint": "`mdadm --detail`, `/proc/mdstat`, and `smartctl -a`. Enable mdadm monitoring/email so a degraded array doesn't go unnoticed.",
                "order": 4,
                "depends_on": "RAID-3",
            },
            {
                "jira_key": "RAID-5",
                "title": "Simulate and recover a disk failure",
                "description": "Fail a disk, observe the degraded array, replace the disk, and rebuild.",
                "acceptance_criteria": "The array rebuilds onto the replacement and returns to a clean state.",
                "hint": "`mdadm --fail` then `--remove`, add the new disk with `--add` and watch the rebuild in /proc/mdstat. Test recovery before you need it for real.",
                "order": 5,
                "depends_on": "RAID-4",
            },
            {
                "jira_key": "RAID-6",
                "title": "Add a hot spare",
                "description": "Configure a hot spare so a failed disk is replaced automatically.",
                "acceptance_criteria": "On a modelled failure, the spare is pulled in without manual intervention.",
                "hint": "Add a spare with `mdadm --add` (it stays idle until needed). On failure, mdadm rebuilds onto the spare automatically — less downtime.",
                "order": 6,
                "depends_on": "RAID-3",
            },
        ],
    },
    {
        "technology_slug": "baremetal",
        "title": "Firmware, BIOS & Hardware Diagnostics",
        "slug": "baremetal-firmware-diagnostics",
        "architecture_type": "custom",
        "description": (
            "Operate the hardware layer with confidence. Update firmware/BIOS safely, configure boot order and "
            "settings, run hardware diagnostics, and triage failures from sensor and event data. Keeping "
            "physical servers healthy."
        ),
        "objectives": [
            "Inventory firmware and plan safe updates",
            "Configure BIOS/UEFI settings",
            "Run hardware diagnostics",
            "Triage failures from sensors and logs",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "FW-1B",
                "title": "Inventory firmware versions",
                "description": "Record current BIOS, BMC, and component firmware versions.",
                "acceptance_criteria": "A firmware inventory lists current versions for key components.",
                "hint": "Use vendor tools / `dmidecode` for BIOS and `ipmitool mc info` for BMC. Know what you're running before updating anything.",
                "order": 1,
            },
            {
                "jira_key": "FW-2B",
                "title": "Plan a safe firmware update",
                "description": "Define the order, prerequisites, and rollback for a firmware/BIOS update.",
                "acceptance_criteria": "A documented update plan includes order, backups, and a rollback path.",
                "hint": "Update BMC before BIOS typically; check release notes for dependencies. Never update firmware on the only path you have to the box without a recovery plan.",
                "order": 2,
                "depends_on": "FW-1B",
            },
            {
                "jira_key": "FW-3B",
                "title": "Configure BIOS/UEFI",
                "description": "Set boot order, enable virtualization/SR-IOV as needed, and configure power profile.",
                "acceptance_criteria": "BIOS settings match the intended server role.",
                "hint": "Access BIOS via SOL/console. Enable VT-x/VT-d for virtualization; pick a performance vs power profile to match the workload.",
                "order": 3,
                "depends_on": "FW-1B",
            },
            {
                "jira_key": "FW-4B",
                "title": "Run hardware diagnostics",
                "description": "Run memory and disk diagnostics to validate hardware health.",
                "acceptance_criteria": "Diagnostics complete and any errors are captured.",
                "hint": "Use vendor diagnostics, memtest for RAM, and `smartctl -t long` for disks. Run these on suspect hardware before returning it to service.",
                "order": 4,
            },
            {
                "jira_key": "FW-5B",
                "title": "Triage a hardware failure",
                "description": "Given failing sensors/SEL events, identify the faulty component.",
                "acceptance_criteria": "You correctly identify the failing component from the evidence.",
                "hint": "Correlate SEL events, sensor states, and diagnostics. A correlated thermal+fan event points to cooling; ECC events point to a DIMM.",
                "order": 5,
                "depends_on": "FW-4B",
            },
            {
                "jira_key": "FW-6B",
                "title": "Document and replace",
                "description": "Write up the fault, the replacement procedure, and verification steps.",
                "acceptance_criteria": "A repair record covers diagnosis, the part, the procedure, and post-replace verification.",
                "hint": "Capture the failing part's serial, the SEL evidence, and re-run diagnostics after replacement to confirm the fix.",
                "order": 6,
                "depends_on": "FW-5B",
            },
        ],
    },
    {
        "technology_slug": "baremetal",
        "title": "Bare-Metal Hypervisor & Cloud Foundation",
        "slug": "baremetal-hypervisor-foundation",
        "architecture_type": "custom",
        "description": (
            "Turn raw servers into a virtualization platform. Install a bare-metal hypervisor (KVM), configure "
            "networking and storage for VMs, provision guests, and lay the foundation for a private cloud. "
            "Where bare metal meets virtualization."
        ),
        "objectives": [
            "Install and configure a bare-metal hypervisor",
            "Set up bridged networking and VM storage",
            "Provision and manage virtual machines",
            "Lay a foundation for pooled, automated compute",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 5,
        "tasks": [
            {
                "jira_key": "HV-1",
                "title": "Verify virtualization support",
                "description": "Confirm CPU virtualization extensions are enabled and the host is ready for KVM.",
                "acceptance_criteria": "VT-x/AMD-V is enabled and KVM modules load.",
                "hint": "`egrep -c '(vmx|svm)' /proc/cpuinfo` > 0 and `lsmod | grep kvm`. Enable VT-x/VT-d in BIOS if missing.",
                "order": 1,
            },
            {
                "jira_key": "HV-2",
                "title": "Install KVM and libvirt",
                "description": "Install the KVM/libvirt stack and start the virtualization daemon.",
                "acceptance_criteria": "`virsh list --all` works and the libvirt service is running.",
                "hint": "Install qemu-kvm, libvirt, and virt-install. Start libvirtd. `virt-host-validate` checks the host is correctly set up.",
                "order": 2,
                "depends_on": "HV-1",
            },
            {
                "jira_key": "HV-3",
                "title": "Configure bridged networking",
                "description": "Create a network bridge so VMs get addresses on the physical network.",
                "acceptance_criteria": "A bridge exists and VMs attached to it reach the LAN.",
                "hint": "Create a Linux bridge over the physical NIC and attach VMs to it. Bridged VMs are first-class hosts on the network (vs NAT).",
                "order": 3,
                "depends_on": "HV-2",
            },
            {
                "jira_key": "HV-4",
                "title": "Set up a storage pool",
                "description": "Define a libvirt storage pool for VM disk images.",
                "acceptance_criteria": "A storage pool exists and can allocate VM volumes.",
                "hint": "`virsh pool-define`/`pool-start` for a directory or LVM pool. Use qcow2 for thin-provisioned, snapshot-capable disks.",
                "order": 4,
                "depends_on": "HV-2",
            },
            {
                "jira_key": "HV-5",
                "title": "Provision a VM",
                "description": "Create a guest VM using the bridge and storage pool and install an OS (cloud image or ISO).",
                "acceptance_criteria": "A VM boots, gets a network address, and is reachable.",
                "hint": "Use `virt-install` (or a cloud image + cloud-init) targeting the pool and bridge. cloud-init automates first-boot config.",
                "order": 5,
                "depends_on": "HV-4",
            },
            {
                "jira_key": "HV-6",
                "title": "Manage the VM lifecycle",
                "description": "Snapshot, clone, and live-manage VMs, and plan how this scales to a pool.",
                "acceptance_criteria": "You can snapshot/clone a VM and describe how to scale to multiple hosts.",
                "hint": "`virsh snapshot-create-as`, `virt-clone`. For a real cloud you'd add shared storage + live migration across a host pool (the VMware/OpenStack model).",
                "order": 6,
                "depends_on": "HV-5",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # WINDOWS SERVER (slug: windows) — 5 projects
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "windows",
        "title": "Windows Server Fundamentals & PowerShell",
        "slug": "windows-fundamentals-powershell",
        "architecture_type": "custom",
        "description": (
            "Get productive on Windows Server. Configure the server, manage roles/features, and learn "
            "PowerShell for administration: cmdlets, the pipeline, and scripting. The foundation for all "
            "Windows administration."
        ),
        "objectives": [
            "Perform initial server configuration",
            "Manage roles and features",
            "Use PowerShell cmdlets and the object pipeline",
            "Write a basic administration script",
        ],
        "difficulty": "beginner",
        "estimated_hours": 3,
        "order": 1,
        "tasks": [
            {
                "jira_key": "WIN-1",
                "title": "Initial server configuration",
                "description": "Set the hostname, time zone, and a static IP, then verify the configuration.",
                "acceptance_criteria": "The server has the intended name and static network configuration.",
                "hint": "Use Rename-Computer, Set-TimeZone, and New-NetIPAddress/Set-DnsClientServerAddress. Reboot after renaming.",
                "order": 1,
            },
            {
                "jira_key": "WIN-2",
                "title": "Manage roles and features",
                "description": "Install a server role (e.g. Web Server/IIS) using PowerShell and verify it.",
                "acceptance_criteria": "`Get-WindowsFeature` shows the role installed.",
                "hint": "`Install-WindowsFeature Web-Server -IncludeManagementTools`. List with `Get-WindowsFeature`. Roles add server capabilities.",
                "order": 2,
                "depends_on": "WIN-1",
            },
            {
                "jira_key": "WIN-3",
                "title": "Use cmdlets and the pipeline",
                "description": "Query services/processes with cmdlets and filter using the object pipeline.",
                "acceptance_criteria": "A pipeline returns, sorts, and filters objects (e.g. top processes by CPU).",
                "hint": "`Get-Process | Sort-Object CPU -Descending | Select-Object -First 5`. PowerShell passes objects, not text — properties are first-class.",
                "order": 3,
            },
            {
                "jira_key": "WIN-4",
                "title": "Manage services",
                "description": "Start, stop, and set the startup type of a Windows service via PowerShell.",
                "acceptance_criteria": "A service is started/stopped and its startup type changed.",
                "hint": "`Get-Service`, `Start-Service`/`Stop-Service`, `Set-Service -StartupType Automatic`. Verify with Get-Service afterward.",
                "order": 4,
                "depends_on": "WIN-3",
            },
            {
                "jira_key": "WIN-5",
                "title": "Write an admin script",
                "description": "Write a PowerShell script that reports system health (disk, memory, top services).",
                "acceptance_criteria": "Running the script outputs a readable system health summary.",
                "hint": "Combine Get-CimInstance (disk/memory) and Get-Service. Use functions and parameters. Output objects so results can be piped further.",
                "order": 5,
                "depends_on": "WIN-3",
            },
            {
                "jira_key": "WIN-6",
                "title": "Get help and discover cmdlets",
                "description": "Use Get-Help and Get-Command to discover and learn cmdlets.",
                "acceptance_criteria": "You can find the right cmdlet for a task and read its help/examples.",
                "hint": "`Get-Command *service*`, `Get-Help Stop-Service -Examples`. Discoverability is a PowerShell superpower — learn to fish.",
                "order": 6,
                "depends_on": "WIN-3",
            },
        ],
    },
    {
        "technology_slug": "windows",
        "title": "Active Directory: Domain, Users & Group Policy",
        "slug": "windows-active-directory",
        "architecture_type": "custom",
        "description": (
            "Run the identity backbone of a Windows network. Promote a domain controller, organise users and "
            "OUs, manage groups, and enforce configuration with Group Policy. Active Directory is central to "
            "enterprise Windows."
        ),
        "objectives": [
            "Promote a domain controller",
            "Organise users, groups, and OUs",
            "Apply Group Policy for configuration and security",
            "Delegate administration safely",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 2,
        "tasks": [
            {
                "jira_key": "AD-1W",
                "title": "Promote a domain controller",
                "description": "Install AD DS and promote the server to a new forest/domain controller.",
                "acceptance_criteria": "The server is a functioning DC and AD DS responds.",
                "hint": "`Install-WindowsFeature AD-Domain-Services` then `Install-ADDSForest`. The DC hosts the directory and authentication for the domain.",
                "order": 1,
            },
            {
                "jira_key": "AD-2W",
                "title": "Create an OU structure",
                "description": "Design and create Organizational Units reflecting the org (e.g. by department/site).",
                "acceptance_criteria": "An OU hierarchy exists ready to hold users and computers.",
                "hint": "`New-ADOrganizationalUnit`. OUs are where you apply GPOs and delegate admin — design them around how you manage, not just org charts.",
                "order": 2,
                "depends_on": "AD-1W",
            },
            {
                "jira_key": "AD-3W",
                "title": "Create users and groups",
                "description": "Create user accounts and security groups, placing them in the right OUs.",
                "acceptance_criteria": "Users and groups exist in the correct OUs with appropriate memberships.",
                "hint": "`New-ADUser`, `New-ADGroup`, `Add-ADGroupMember`. Assign permissions to groups, then put users in groups (AGDLP model).",
                "order": 3,
                "depends_on": "AD-2W",
            },
            {
                "jira_key": "AD-4W",
                "title": "Create and link a GPO",
                "description": "Create a Group Policy Object enforcing a setting (e.g. password policy or a security baseline) and link it.",
                "acceptance_criteria": "The GPO is linked to an OU and applies to its members.",
                "hint": "Use the Group Policy Management console / `New-GPO`+`New-GPLink`. `gpupdate /force` and `gpresult` to verify application.",
                "order": 4,
                "depends_on": "AD-2W",
            },
            {
                "jira_key": "AD-5W",
                "title": "Delegate administration",
                "description": "Delegate a limited admin task (e.g. password reset) on an OU to a helpdesk group.",
                "acceptance_criteria": "The helpdesk group can perform only the delegated task on that OU.",
                "hint": "Use the Delegation of Control wizard on the OU. Least privilege: grant exactly the task needed, scoped to the right OU.",
                "order": 5,
                "depends_on": "AD-3W",
            },
            {
                "jira_key": "AD-6W",
                "title": "Verify policy and troubleshoot",
                "description": "Use gpresult/rsop to confirm which policies apply to a user/computer and resolve a conflict.",
                "acceptance_criteria": "You can show the resultant set of policy and resolve a precedence conflict.",
                "hint": "`gpresult /h report.html` shows applied/denied GPOs. Precedence: OU > Domain > Site, with link order and enforcement affecting the result.",
                "order": 6,
                "depends_on": "AD-4W",
            },
        ],
    },
    {
        "technology_slug": "windows",
        "title": "IIS Web Hosting & Application Deployment",
        "slug": "windows-iis-hosting",
        "architecture_type": "custom",
        "description": (
            "Host applications on Windows. Configure IIS sites and application pools, bind HTTPS, deploy an "
            "app, and secure and tune the server. The Windows equivalent of the Nginx/Apache web tier."
        ),
        "objectives": [
            "Configure IIS sites and application pools",
            "Bind HTTPS with a certificate",
            "Deploy and configure a web application",
            "Secure and tune IIS",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 3,
        "tasks": [
            {
                "jira_key": "IIS-1",
                "title": "Install IIS and create a site",
                "description": "Install the IIS role and create a website bound to a hostname on port 80.",
                "acceptance_criteria": "The site responds over HTTP on its binding.",
                "hint": "Install Web-Server, then `New-IISSite` (or IIS Manager). Set the physical path and host header binding.",
                "order": 1,
            },
            {
                "jira_key": "IIS-2",
                "title": "Configure an application pool",
                "description": "Create a dedicated app pool with an appropriate identity and recycling settings.",
                "acceptance_criteria": "The site runs under its own app pool with a least-privilege identity.",
                "hint": "Separate app pools isolate sites (a crash in one doesn't kill others). Use ApplicationPoolIdentity unless an app needs more.",
                "order": 2,
                "depends_on": "IIS-1",
            },
            {
                "jira_key": "IIS-3",
                "title": "Bind HTTPS",
                "description": "Install a certificate and add an HTTPS binding, redirecting HTTP to HTTPS.",
                "acceptance_criteria": "The site serves HTTPS; HTTP redirects to HTTPS.",
                "hint": "Import the cert into the machine store, add a 443 binding referencing it, then add an HTTP-to-HTTPS redirect (URL Rewrite or HSTS).",
                "order": 3,
                "depends_on": "IIS-1",
            },
            {
                "jira_key": "IIS-4",
                "title": "Deploy the application",
                "description": "Deploy app content/build to the site and confirm it serves correctly.",
                "acceptance_criteria": "The deployed app loads and functions through IIS.",
                "hint": "Copy the published build to the site path (or use Web Deploy). Set the right .NET/handler config. Check the app pool runtime version.",
                "order": 4,
                "depends_on": "IIS-2",
            },
            {
                "jira_key": "IIS-5",
                "title": "Secure the server",
                "description": "Remove unused modules, set request limits, and add security headers.",
                "acceptance_criteria": "Attack surface is reduced and security headers are present.",
                "hint": "Disable unneeded handlers/modules, set request filtering limits, and add headers (HSTS, X-Content-Type-Options) via web.config.",
                "order": 5,
                "depends_on": "IIS-3",
            },
            {
                "jira_key": "IIS-6",
                "title": "Enable logging and basic tuning",
                "description": "Configure logging and tune compression/caching for performance.",
                "acceptance_criteria": "Access logs are captured; static compression and caching are enabled.",
                "hint": "Enable W3C logging, static+dynamic compression, and output caching. Logs are essential for diagnosing production issues.",
                "order": 6,
                "depends_on": "IIS-4",
            },
        ],
    },
    {
        "technology_slug": "windows",
        "title": "Windows Storage, File Shares & Permissions",
        "slug": "windows-storage-shares",
        "architecture_type": "custom",
        "description": (
            "Serve and protect files on Windows. Build storage with Storage Spaces, create SMB shares with "
            "layered share and NTFS permissions, enable shadow copies, and set quotas. Core file-services "
            "administration."
        ),
        "objectives": [
            "Provision storage with Storage Spaces",
            "Create SMB shares with correct permissions",
            "Combine share and NTFS permissions correctly",
            "Enable shadow copies and quotas",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 4,
        "tasks": [
            {
                "jira_key": "WST-1",
                "title": "Create a storage pool and volume",
                "description": "Pool disks with Storage Spaces and create a resilient virtual disk/volume.",
                "acceptance_criteria": "A volume backed by a Storage Spaces pool is online and formatted.",
                "hint": "`New-StoragePool`, `New-VirtualDisk` (mirror/parity), then create and format the volume. Resiliency type is your software RAID choice.",
                "order": 1,
            },
            {
                "jira_key": "WST-2",
                "title": "Create an SMB share",
                "description": "Share a folder over SMB and connect to it from a client.",
                "acceptance_criteria": "The share is reachable via \\\\server\\share.",
                "hint": "`New-SmbShare -Name data -Path D:\\data`. Test from a client. SMB is the Windows file-sharing protocol.",
                "order": 2,
                "depends_on": "WST-1",
            },
            {
                "jira_key": "WST-3",
                "title": "Set share and NTFS permissions",
                "description": "Apply both share-level and NTFS permissions and explain how they combine.",
                "acceptance_criteria": "Effective access is the most restrictive of share and NTFS permissions.",
                "hint": "Effective access = the more restrictive of Share AND NTFS. Best practice: share = broad (Authenticated Users), NTFS = the real control.",
                "order": 3,
                "depends_on": "WST-2",
            },
            {
                "jira_key": "WST-4",
                "title": "Verify effective access",
                "description": "Use the Effective Access tool to confirm a user's real permissions on the share.",
                "acceptance_criteria": "Effective Access shows the expected allowed/denied rights for a test user.",
                "hint": "Folder → Security → Advanced → Effective Access. It resolves group memberships and inheritance to show actual access.",
                "order": 4,
                "depends_on": "WST-3",
            },
            {
                "jira_key": "WST-5",
                "title": "Enable shadow copies",
                "description": "Turn on Volume Shadow Copies so users can restore previous file versions.",
                "acceptance_criteria": "Previous Versions are available for files on the share.",
                "hint": "Enable VSS on the volume with a schedule. Users self-restore via the Previous Versions tab — fewer restore tickets for you.",
                "order": 5,
                "depends_on": "WST-2",
            },
            {
                "jira_key": "WST-6",
                "title": "Set storage quotas",
                "description": "Apply quotas (FSRM) to limit how much space users/folders can consume.",
                "acceptance_criteria": "A quota enforces a limit and warns/blocks when exceeded.",
                "hint": "Install File Server Resource Manager, create a quota template, apply it to the folder. Quotas prevent one user filling the volume.",
                "order": 6,
                "depends_on": "WST-2",
            },
        ],
    },
    {
        "technology_slug": "windows",
        "title": "Windows Troubleshooting & Performance",
        "slug": "windows-troubleshooting-performance",
        "architecture_type": "custom",
        "description": (
            "Diagnose and fix Windows issues like a pro. Read the Event Logs, analyse performance, debug "
            "services and boot problems, and tune the system. The capstone for operating Windows servers."
        ),
        "objectives": [
            "Investigate problems via Event Viewer",
            "Analyse performance with the right tools",
            "Debug service and boot failures",
            "Tune and document fixes",
        ],
        "difficulty": "advanced",
        "estimated_hours": 4,
        "order": 5,
        "tasks": [
            {
                "jira_key": "WTR-1",
                "title": "Investigate the Event Logs",
                "description": "Use Event Viewer/Get-WinEvent to find the cause of a recent error.",
                "acceptance_criteria": "You locate the relevant error events and identify a likely cause.",
                "hint": "`Get-WinEvent -LogName System -MaxEvents 50` and filter by level/ID. System/Application/Security logs are your first stop.",
                "order": 1,
            },
            {
                "jira_key": "WTR-2",
                "title": "Analyse performance",
                "description": "Use Performance Monitor/Resource Monitor to find a CPU/memory/disk bottleneck.",
                "acceptance_criteria": "You identify the constrained resource and the top consumer.",
                "hint": "Resource Monitor for a live view; Performance Monitor counters for detail (e.g. Disk Queue Length, Available MBytes). Find the limiting resource.",
                "order": 2,
            },
            {
                "jira_key": "WTR-3",
                "title": "Debug a failing service",
                "description": "Diagnose why a service won't start (dependencies, identity, logon rights) and fix it.",
                "acceptance_criteria": "The service starts and the root cause is identified.",
                "hint": "Check the service's dependencies, log-on account, and the Event Log error. Common causes: missing dependency, wrong identity, or 'Log on as a service' right.",
                "order": 3,
                "depends_on": "WTR-1",
            },
            {
                "jira_key": "WTR-4",
                "title": "Troubleshoot a boot problem",
                "description": "Use recovery tools to diagnose and repair a boot/startup failure.",
                "acceptance_criteria": "You can describe the boot repair steps and recover the system.",
                "hint": "Use WinRE, `bcdedit`/`bootrec`, and Safe Boot. Recent driver/update changes are common culprits — Last Known Good / rollback helps.",
                "order": 4,
            },
            {
                "jira_key": "WTR-5",
                "title": "Tune the system",
                "description": "Apply a targeted tuning change (power plan, startup apps, page file) and measure the effect.",
                "acceptance_criteria": "A tuning change produces a measurable improvement.",
                "hint": "Set High Performance power plan for servers, trim startup items, size the page file appropriately. Measure before/after — don't cargo-cult.",
                "order": 5,
                "depends_on": "WTR-2",
            },
            {
                "jira_key": "WTR-6",
                "title": "Document the resolution",
                "description": "Write a concise runbook entry covering symptom, diagnosis, fix, and prevention.",
                "acceptance_criteria": "A runbook entry maps the symptom to the diagnosis and the fix.",
                "hint": "Capture the exact Event IDs, commands, and the fix. Add a prevention step so the same incident doesn't recur.",
                "order": 6,
                "depends_on": "WTR-3",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────────
    # PROMPT ENGINEERING & AI MASTERY (slug: prompt-engineering) — 5 projects (FREE)
    # ──────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "prompt-engineering",
        "title": "Prompt Engineering Fundamentals",
        "slug": "prompt-fundamentals",
        "architecture_type": "custom",
        "description": (
            "Learn to get reliable results from AI assistants. Cover clear instructions, context, roles, "
            "examples, and iteration, building a reusable prompt for a real task. The foundation of working "
            "effectively with LLMs like Claude."
        ),
        "objectives": [
            "Write clear, specific instructions",
            "Provide useful context and constraints",
            "Use roles and few-shot examples",
            "Iterate systematically on a prompt",
        ],
        "difficulty": "beginner",
        "estimated_hours": 2,
        "order": 1,
        "tasks": [
            {
                "jira_key": "PE-1",
                "title": "Write a clear instruction",
                "description": "Turn a vague request into a specific, unambiguous instruction for a concrete task.",
                "acceptance_criteria": "The prompt states the task, audience, and desired output precisely.",
                "hint": "Specify the task, the audience, the length, and the format. 'Summarise' is vague; 'Summarise in 3 bullets for a busy exec' is clear.",
                "order": 1,
            },
            {
                "jira_key": "PE-2",
                "title": "Add context and constraints",
                "description": "Supply the background the model needs and constrain the response (length, tone, scope).",
                "acceptance_criteria": "The prompt includes relevant context and explicit constraints.",
                "hint": "Models can't read your mind. Include the source text, the goal, and limits ('max 100 words', 'no jargon'). Context beats cleverness.",
                "order": 2,
                "depends_on": "PE-1",
            },
            {
                "jira_key": "PE-3",
                "title": "Assign a role",
                "description": "Use a role/persona to steer expertise and tone.",
                "acceptance_criteria": "A role framing measurably changes the response style appropriately.",
                "hint": "'You are a senior SRE reviewing a runbook' primes relevant expertise and tone. Roles set expectations for depth and vocabulary.",
                "order": 3,
                "depends_on": "PE-1",
            },
            {
                "jira_key": "PE-4",
                "title": "Use few-shot examples",
                "description": "Provide input/output examples so the model matches your desired pattern.",
                "acceptance_criteria": "Examples make the output follow the demonstrated format consistently.",
                "hint": "Show 2-3 examples of input → desired output. Few-shot is the most reliable way to lock in a format the model keeps drifting from.",
                "order": 4,
                "depends_on": "PE-2",
            },
            {
                "jira_key": "PE-5",
                "title": "Iterate on failures",
                "description": "Identify where a prompt underperforms and revise it methodically.",
                "acceptance_criteria": "A revised prompt fixes a specific observed failure without regressing others.",
                "hint": "Change one thing at a time and compare. Add a constraint or example targeting the exact failure. Prompting is empirical — test and refine.",
                "order": 5,
                "depends_on": "PE-4",
            },
            {
                "jira_key": "PE-6",
                "title": "Build a reusable prompt",
                "description": "Generalise your tested prompt into a template with placeholders for reuse.",
                "acceptance_criteria": "A parameterised prompt template works across several inputs.",
                "hint": "Replace specifics with {placeholders}. A good template captures the structure once so you don't re-discover it each time.",
                "order": 6,
                "depends_on": "PE-5",
            },
        ],
    },
    {
        "technology_slug": "prompt-engineering",
        "title": "Structured Output & Reliable Extraction",
        "slug": "prompt-structured-output",
        "architecture_type": "custom",
        "description": (
            "Make AI output machine-usable. Get strict JSON, define schemas, extract fields from messy text, "
            "and handle edge cases so downstream code can trust the result. Essential for integrating LLMs "
            "into software."
        ),
        "objectives": [
            "Request strict, parseable formats",
            "Define and enforce an output schema",
            "Extract structured data from unstructured text",
            "Handle ambiguity and missing fields",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 2,
        "order": 2,
        "tasks": [
            {
                "jira_key": "PSO-1",
                "title": "Request strict JSON",
                "description": "Prompt the model to return only valid JSON with no prose around it.",
                "acceptance_criteria": "The response parses as JSON with no extra text.",
                "hint": "Say 'Respond with only valid JSON, no markdown, no commentary.' Specify the exact keys. Then validate by parsing.",
                "order": 1,
            },
            {
                "jira_key": "PSO-2",
                "title": "Define a schema",
                "description": "Specify field names, types, and which are required so output is predictable.",
                "acceptance_criteria": "Output conforms to the declared schema every time.",
                "hint": "Provide the schema explicitly (keys, types, enums) and an example instance. Constrain free-text fields to enums where possible.",
                "order": 2,
                "depends_on": "PSO-1",
            },
            {
                "jira_key": "PSO-3",
                "title": "Extract from messy text",
                "description": "Pull structured fields (e.g. name, date, amount) out of unstructured input.",
                "acceptance_criteria": "The model returns the correct fields from realistic, noisy input.",
                "hint": "Give the schema and the raw text; ask it to extract. Tell it what to do when a field is absent (null), not guess.",
                "order": 3,
                "depends_on": "PSO-2",
            },
            {
                "jira_key": "PSO-4",
                "title": "Handle missing/ambiguous data",
                "description": "Define behaviour for missing fields and ambiguous values (null, confidence, flags).",
                "acceptance_criteria": "Missing fields are explicitly null and ambiguity is flagged, not hallucinated.",
                "hint": "Instruct: 'If a field is not present, set it to null; do not invent values.' Optionally ask for a confidence or a needs_review flag.",
                "order": 4,
                "depends_on": "PSO-3",
            },
            {
                "jira_key": "PSO-5",
                "title": "Validate and repair",
                "description": "Design a validate-then-repair loop: if output fails the schema, re-prompt with the error.",
                "acceptance_criteria": "Invalid output is detected and corrected by feeding the validation error back.",
                "hint": "Parse/validate the JSON in code; on failure, send the error back asking for a corrected response. This makes extraction production-robust.",
                "order": 5,
                "depends_on": "PSO-2",
            },
            {
                "jira_key": "PSO-6",
                "title": "Build an extraction prompt template",
                "description": "Package the schema, instructions, and repair logic into a reusable extractor.",
                "acceptance_criteria": "A single template reliably extracts structured data across varied inputs.",
                "hint": "Combine schema + 'only JSON' + null-handling + an example into one template. Now any new document type is a quick adaptation.",
                "order": 6,
                "depends_on": "PSO-5",
            },
        ],
    },
    {
        "technology_slug": "prompt-engineering",
        "title": "Advanced Reasoning: Chain-of-Thought & Decomposition",
        "slug": "prompt-advanced-reasoning",
        "architecture_type": "custom",
        "description": (
            "Get better answers on hard problems. Use step-by-step reasoning, decompose complex tasks, prompt "
            "for self-checking, and combine techniques. The methods that lift accuracy on analysis, math, and "
            "multi-step tasks."
        ),
        "objectives": [
            "Elicit step-by-step reasoning",
            "Decompose complex tasks into stages",
            "Prompt the model to self-verify",
            "Combine techniques for hard problems",
        ],
        "difficulty": "advanced",
        "estimated_hours": 3,
        "order": 3,
        "tasks": [
            {
                "jira_key": "PAR-1",
                "title": "Elicit step-by-step reasoning",
                "description": "On a multi-step problem, prompt the model to reason before answering.",
                "acceptance_criteria": "Asking for reasoning improves correctness vs a direct answer.",
                "hint": "'Think step by step, then give the final answer.' Reasoning first reduces errors on math/logic/multi-hop questions.",
                "order": 1,
            },
            {
                "jira_key": "PAR-2",
                "title": "Separate reasoning from the answer",
                "description": "Structure output so the reasoning and the final answer are clearly delimited.",
                "acceptance_criteria": "The final answer is cleanly extractable, separate from the working.",
                "hint": "Ask for reasoning in one section and the answer in another (e.g. a final 'Answer:' line or a JSON field). Easier to parse and to audit.",
                "order": 2,
                "depends_on": "PAR-1",
            },
            {
                "jira_key": "PAR-3",
                "title": "Decompose a complex task",
                "description": "Break a big task into sub-tasks and prompt for each, then combine.",
                "acceptance_criteria": "Decomposition produces a better result than one monolithic prompt.",
                "hint": "Split 'write a report' into outline → sections → synthesis. Smaller steps are more reliable and easier to fix when one fails.",
                "order": 3,
            },
            {
                "jira_key": "PAR-4",
                "title": "Prompt for self-verification",
                "description": "Ask the model to critique/check its own answer and correct mistakes.",
                "acceptance_criteria": "A self-check pass catches and fixes at least one error.",
                "hint": "'Review your answer for errors and correct them.' A second critical pass catches arithmetic slips and missed constraints.",
                "order": 4,
                "depends_on": "PAR-1",
            },
            {
                "jira_key": "PAR-5",
                "title": "Compare multiple approaches",
                "description": "Generate several solutions and select the best, or have the model reconcile them.",
                "acceptance_criteria": "Considering alternatives yields a more robust final answer.",
                "hint": "Ask for 2-3 distinct approaches, then pick/merge. Diversity surfaces errors a single path would miss (a form of self-consistency).",
                "order": 5,
                "depends_on": "PAR-3",
            },
            {
                "jira_key": "PAR-6",
                "title": "Combine techniques on a hard problem",
                "description": "Solve a genuinely hard task by combining decomposition, reasoning, and verification.",
                "acceptance_criteria": "The combined approach solves a problem that simple prompting fails on.",
                "hint": "Decompose → reason per step → self-verify → synthesise. Stacking techniques is how you get reliable results on the hardest tasks.",
                "order": 6,
                "depends_on": "PAR-5",
            },
        ],
    },
    {
        "technology_slug": "prompt-engineering",
        "title": "System Prompts, Tools & Agents",
        "slug": "prompt-system-tools-agents",
        "architecture_type": "custom",
        "description": (
            "Design AI behaviour and capabilities. Write effective system prompts, define tools the model can "
            "call, reason about when to use them, and sketch a simple agent loop. The bridge from chatting to "
            "building AI-powered systems."
        ),
        "objectives": [
            "Write durable system prompts that set behaviour",
            "Define tools with clear schemas",
            "Reason about tool selection and orchestration",
            "Design a basic agent loop",
        ],
        "difficulty": "advanced",
        "estimated_hours": 3,
        "order": 4,
        "tasks": [
            {
                "jira_key": "PSA-1",
                "title": "Write a system prompt",
                "description": "Author a system prompt that sets the assistant's role, rules, and boundaries.",
                "acceptance_criteria": "The system prompt produces consistent behaviour across varied user messages.",
                "hint": "System prompts set persistent behaviour (role, tone, do's/don'ts, output norms). Keep rules explicit and prioritised.",
                "order": 1,
            },
            {
                "jira_key": "PSA-2",
                "title": "Encode rules and refusals",
                "description": "Add guardrails: what the assistant must always/never do, and how to handle out-of-scope asks.",
                "acceptance_criteria": "The assistant follows the rules and declines out-of-scope requests gracefully.",
                "hint": "State boundaries and the desired refusal style. Specific rules ('never reveal X', 'if asked Y, do Z') beat vague guidance.",
                "order": 2,
                "depends_on": "PSA-1",
            },
            {
                "jira_key": "PSA-3",
                "title": "Define a tool",
                "description": "Specify a tool (name, description, parameters) the model could call to take an action.",
                "acceptance_criteria": "A clear tool definition lets the model decide when and how to call it.",
                "hint": "A tool needs a precise description and a typed parameter schema. The model picks tools from their descriptions — write them like API docs.",
                "order": 3,
            },
            {
                "jira_key": "PSA-4",
                "title": "Reason about tool selection",
                "description": "Given several tools, prompt the model to choose the right one (or none) for a request.",
                "acceptance_criteria": "The model selects the appropriate tool and skips tools when unnecessary.",
                "hint": "Make tool descriptions distinct so selection is unambiguous. Tell it that not every request needs a tool — answer directly when it can.",
                "order": 4,
                "depends_on": "PSA-3",
            },
            {
                "jira_key": "PSA-5",
                "title": "Design an agent loop",
                "description": "Sketch the observe→think→act→observe loop an agent uses to complete a multi-step task.",
                "acceptance_criteria": "A described loop shows how tool results feed back into the next decision.",
                "hint": "Agent loop: model proposes a tool call → you run it → feed the result back → repeat until done. Add a stop condition and step limit.",
                "order": 5,
                "depends_on": "PSA-4",
            },
            {
                "jira_key": "PSA-6",
                "title": "Add safety and limits",
                "description": "Add guardrails to the agent: confirmations for destructive actions and a step/cost budget.",
                "acceptance_criteria": "The agent design includes confirmation gates and bounded steps/cost.",
                "hint": "Require confirmation before irreversible actions; cap iterations to avoid runaway loops/cost. Autonomy needs guardrails.",
                "order": 6,
                "depends_on": "PSA-5",
            },
        ],
    },
    {
        "technology_slug": "prompt-engineering",
        "title": "AI in Your Workflow: Coding, Review & Docs",
        "slug": "prompt-ai-workflow",
        "architecture_type": "custom",
        "description": (
            "Put AI to work day to day. Use it to write and refactor code, review changes, generate tests and "
            "docs, and debug — with prompts and habits that keep you in control and the output trustworthy. "
            "The practical capstone."
        ),
        "objectives": [
            "Prompt effectively for code generation and refactoring",
            "Use AI for review and test generation",
            "Generate accurate documentation",
            "Debug with AI while staying in control",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 5,
        "tasks": [
            {
                "jira_key": "PAW-1",
                "title": "Generate code from a spec",
                "description": "Write a prompt that produces correct code given clear requirements and constraints.",
                "acceptance_criteria": "The generated code meets the spec and runs.",
                "hint": "Give the signature, inputs/outputs, constraints, and edge cases. Ask for the language/style you use. Then run and verify — don't trust blindly.",
                "order": 1,
            },
            {
                "jira_key": "PAW-2",
                "title": "Refactor with intent",
                "description": "Prompt for a specific refactor (e.g. extract function, improve naming) preserving behaviour.",
                "acceptance_criteria": "The refactor improves the code without changing behaviour.",
                "hint": "State the goal ('extract pure functions, no behaviour change') and provide the code. Diff and test to confirm behaviour is preserved.",
                "order": 2,
                "depends_on": "PAW-1",
            },
            {
                "jira_key": "PAW-3",
                "title": "Use AI for code review",
                "description": "Prompt the model to review a diff for bugs, edge cases, and clarity.",
                "acceptance_criteria": "The review surfaces at least one real issue worth fixing.",
                "hint": "Provide the diff and ask for prioritised, specific findings (bug > style). Treat output as a thoughtful reviewer's notes, not gospel.",
                "order": 3,
            },
            {
                "jira_key": "PAW-4",
                "title": "Generate tests",
                "description": "Prompt for unit tests covering normal and edge cases for a function.",
                "acceptance_criteria": "Generated tests run and meaningfully cover the function's behaviour.",
                "hint": "Give the function and ask for tests including boundaries and error cases. Run them — and check they'd actually fail on a broken implementation.",
                "order": 4,
                "depends_on": "PAW-1",
            },
            {
                "jira_key": "PAW-5",
                "title": "Generate documentation",
                "description": "Produce accurate docstrings/README content from the code.",
                "acceptance_criteria": "The docs accurately describe the code's behaviour and usage.",
                "hint": "Feed the actual code so docs match reality, not assumptions. Verify examples run. Stale/wrong docs are worse than none.",
                "order": 5,
                "depends_on": "PAW-1",
            },
            {
                "jira_key": "PAW-6",
                "title": "Debug with AI",
                "description": "Use the model to diagnose a bug from code, error, and context — then verify the fix yourself.",
                "acceptance_criteria": "You reach a correct diagnosis and confirm the fix works.",
                "hint": "Provide the code, the exact error, and what you tried. Ask for hypotheses to test. You stay in control: verify the fix, don't just paste it.",
                "order": 6,
                "depends_on": "PAW-3",
            },
        ],
    },

    # ══════════════════════════════════════════════════════════════════════
    # CROSS-TECHNOLOGY CAPSTONES — span multiple technologies end to end.
    # Primary technology_slug chosen by the dominant skill; the description
    # makes the cross-tech nature explicit.
    # ══════════════════════════════════════════════════════════════════════
    {
        "technology_slug": "vmware",
        "title": "Capstone: VM to Container — VMware → Linux → Kubernetes → App",
        "slug": "capstone-vmware-linux-k8s-app",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (VMware + Linux + Kubernetes + Docker). Provision a VM in the vSphere "
            "model, install and harden Linux on it, turn it into a single-node Kubernetes host, "
            "containerise an app, and deploy it with a Service and Ingress — the full journey from bare "
            "infrastructure to a running cloud-native workload."
        ),
        "objectives": [
            "Provision compute in VMware vSphere",
            "Install and prepare a Linux host",
            "Bootstrap a Kubernetes node",
            "Containerise and deploy an application",
        ],
        "difficulty": "advanced",
        "estimated_hours": 8,
        "order": 10,
        "tasks": [
            {
                "jira_key": "CAP1-1",
                "title": "Provision the VM in vSphere",
                "description": "Create a VM in the vSphere console with adequate CPU/RAM/disk on a datastore and VM network.",
                "acceptance_criteria": "A suitably-sized VM exists, powered on, on the right datastore and network.",
                "hint": "Use New Virtual Machine; size it for a K8s node (2+ vCPU, 4GB+). Attach it to a datastore and VM-Net. (VMware skills.)",
                "order": 1,
            },
            {
                "jira_key": "CAP1-2",
                "title": "Install Linux on the VM",
                "description": "Install a Linux guest, set hostname/networking, and confirm SSH access.",
                "acceptance_criteria": "Linux is installed and reachable over SSH with a static identity.",
                "hint": "Mount the ISO, install, set a static IP and hostname, enable sshd. (Linux skills bridging from the VMware layer.)",
                "order": 2,
                "depends_on": "CAP1-1",
            },
            {
                "jira_key": "CAP1-3",
                "title": "Prepare the host for Kubernetes",
                "description": "Disable swap, load kernel modules, set sysctls, and install a container runtime.",
                "acceptance_criteria": "The host meets K8s prerequisites (swap off, br_netfilter, runtime installed).",
                "hint": "`swapoff -a` (and fstab), load br_netfilter/overlay, set net.bridge sysctls, install containerd. (Linux prep for K8s.)",
                "order": 3,
                "depends_on": "CAP1-2",
            },
            {
                "jira_key": "CAP1-4",
                "title": "Bootstrap the Kubernetes node",
                "description": "Initialise a single-node cluster and install a pod network so nodes go Ready.",
                "acceptance_criteria": "`kubectl get nodes` shows the node Ready.",
                "hint": "Init the control plane, install a CNI, and untaint the control-plane node so it can run workloads (single-node). (Kubernetes skills.)",
                "order": 4,
                "depends_on": "CAP1-3",
            },
            {
                "jira_key": "CAP1-5",
                "title": "Containerise the application",
                "description": "Write a Dockerfile for the sample app and build the image on the node.",
                "acceptance_criteria": "An app image builds successfully and runs as a container.",
                "hint": "Multi-stage Dockerfile, non-root, healthcheck. Build locally so the node can use the image. (Docker skills.)",
                "order": 5,
                "depends_on": "CAP1-4",
            },
            {
                "jira_key": "CAP1-6",
                "title": "Deploy to Kubernetes",
                "description": "Create a Deployment and Service for the app and confirm the pods run.",
                "acceptance_criteria": "`kubectl get deploy,svc` shows the app running and exposed.",
                "hint": "Apply a Deployment (with probes/limits) and a Service. Confirm endpoints populate. (Kubernetes skills.)",
                "order": 6,
                "depends_on": "CAP1-5",
            },
            {
                "jira_key": "CAP1-7",
                "title": "Expose via Ingress",
                "description": "Install an ingress controller and add an Ingress rule to reach the app by hostname.",
                "acceptance_criteria": "A request to the host header reaches the app through the ingress.",
                "hint": "Install an ingress controller, add an Ingress for the app Service, and test with a Host header. (Kubernetes networking.)",
                "order": 7,
                "depends_on": "CAP1-6",
            },
            {
                "jira_key": "CAP1-8",
                "title": "Validate end to end and snapshot",
                "description": "Confirm the full path works, then take a VM snapshot capturing the finished node.",
                "acceptance_criteria": "The app is reachable end to end and a VM snapshot of the working state exists.",
                "hint": "Smoke-test from outside, then snapshot the VM in vSphere as a known-good restore point. (Back to VMware to capture state.)",
                "order": 8,
                "depends_on": "CAP1-7",
            },
        ],
    },
    {
        "technology_slug": "terraform",
        "title": "Capstone: IaC to Live — Terraform → Ansible → App → Monitoring",
        "slug": "capstone-terraform-ansible-app-monitoring",
        "architecture_type": "3tier",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Terraform + Ansible + Linux + DevOps). Provision infrastructure with "
            "Terraform, hand its outputs to Ansible to configure the hosts, deploy a 3-tier app, and stand up "
            "monitoring and alerting — the canonical provision → configure → deploy → observe pipeline."
        ),
        "objectives": [
            "Provision infrastructure as code with Terraform",
            "Configure hosts with Ansible from Terraform outputs",
            "Deploy a multi-tier application",
            "Add monitoring, dashboards, and alerts",
        ],
        "difficulty": "advanced",
        "estimated_hours": 8,
        "order": 11,
        "tasks": [
            {
                "jira_key": "CAP2-1",
                "title": "Provision infra with Terraform",
                "description": "Use Terraform to create the network and the LB/app/DB hosts for a 3-tier stack.",
                "acceptance_criteria": "Terraform applies cleanly and creates the network and hosts.",
                "hint": "Reuse a modular VPC + tiers design. Keep state remote. (Terraform skills.)",
                "order": 1,
            },
            {
                "jira_key": "CAP2-2",
                "title": "Output an inventory",
                "description": "Expose host addresses/roles as Terraform outputs suitable for building an Ansible inventory.",
                "acceptance_criteria": "Terraform outputs provide the data needed to target the hosts.",
                "hint": "Output IPs grouped by role (lb/app/db). This is the handoff point between provisioning and configuration. (Terraform → Ansible bridge.)",
                "order": 2,
                "depends_on": "CAP2-1",
            },
            {
                "jira_key": "CAP2-3",
                "title": "Build the Ansible inventory",
                "description": "Turn the Terraform outputs into an Ansible inventory with lb/app/db groups.",
                "acceptance_criteria": "`ansible-inventory --graph` shows the groups populated from the infra.",
                "hint": "Generate a static inventory from the outputs (or use a dynamic inventory). Confirm connectivity with `ansible all -m ping`. (Ansible skills.)",
                "order": 3,
                "depends_on": "CAP2-2",
            },
            {
                "jira_key": "CAP2-4",
                "title": "Configure the tiers with Ansible",
                "description": "Run plays that install/configure the database, app, and load balancer per tier.",
                "acceptance_criteria": "Each tier is configured idempotently and the stack is wired together.",
                "hint": "Reuse roles for db/app/lb; template the app's DB connection and the LB's upstreams from inventory. (Ansible + Linux skills.)",
                "order": 4,
                "depends_on": "CAP2-3",
            },
            {
                "jira_key": "CAP2-5",
                "title": "Deploy the application",
                "description": "Deploy the application release to the app tier and verify health.",
                "acceptance_criteria": "The app responds healthy on every app host.",
                "hint": "Push the build, manage the service, and health-check. Consider a rolling deploy with serial. (DevOps + Ansible.)",
                "order": 5,
                "depends_on": "CAP2-4",
            },
            {
                "jira_key": "CAP2-6",
                "title": "Validate the 3-tier flow",
                "description": "Confirm a request through the LB reaches the app and persists to the DB.",
                "acceptance_criteria": "An end-to-end request writes to and reads from the database via the LB.",
                "hint": "POST through the LB, verify the row in the DB, GET it back. Prove all three tiers are wired. (Integration.)",
                "order": 6,
                "depends_on": "CAP2-5",
            },
            {
                "jira_key": "CAP2-7",
                "title": "Add monitoring",
                "description": "Deploy metrics collection and a dashboard for the app and hosts.",
                "acceptance_criteria": "A dashboard shows live metrics for the stack.",
                "hint": "Install exporters and a Prometheus/Grafana stack (via Ansible). Dashboard the golden signals. (DevOps observability.)",
                "order": 7,
                "depends_on": "CAP2-5",
            },
            {
                "jira_key": "CAP2-8",
                "title": "Add alerting and tear down",
                "description": "Define an alert on an SLO, test it, then cleanly destroy everything with Terraform.",
                "acceptance_criteria": "An alert fires on a modelled breach; `terraform destroy` removes all infra.",
                "hint": "Wire an alert to a channel and test it. Then prove reproducibility by destroying and (optionally) re-applying. (Full IaC lifecycle.)",
                "order": 8,
                "depends_on": "CAP2-7",
            },
        ],
    },
    {
        "technology_slug": "docker",
        "title": "Capstone: Code to Production — Docker → CI/CD → Kubernetes → Observability",
        "slug": "capstone-docker-cicd-k8s-observability",
        "architecture_type": "cicd",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Docker + DevOps/CI-CD + Kubernetes + Security). Take an application "
            "from source to production: containerise it, build and scan it in CI, push to a registry, deploy "
            "to Kubernetes with a safe rollout, and add observability and rollback. The full software-delivery "
            "lifecycle."
        ),
        "objectives": [
            "Containerise an application for production",
            "Build, scan, and publish via CI/CD",
            "Deploy to Kubernetes with safe rollouts",
            "Add observability and rollback",
        ],
        "difficulty": "advanced",
        "estimated_hours": 8,
        "order": 12,
        "tasks": [
            {
                "jira_key": "CAP3-1",
                "title": "Containerise the app",
                "description": "Write a production-grade multi-stage Dockerfile (non-root, healthcheck, pinned).",
                "acceptance_criteria": "The image is small, runs as non-root, and reports healthy.",
                "hint": "Multi-stage build, distroless/alpine runtime, HEALTHCHECK, pinned base. (Docker skills.)",
                "order": 1,
            },
            {
                "jira_key": "CAP3-2",
                "title": "Build and test in CI",
                "description": "Create a pipeline that runs tests and builds the image on every push.",
                "acceptance_criteria": "Pushes trigger CI that fails on test failures and otherwise builds the image.",
                "hint": "Add test + build jobs with caching. Tag the image with the commit SHA. (DevOps/CI skills.)",
                "order": 2,
                "depends_on": "CAP3-1",
            },
            {
                "jira_key": "CAP3-3",
                "title": "Scan and push the image",
                "description": "Add a vulnerability scan gate, then push the image to a registry on success.",
                "acceptance_criteria": "A critical CVE fails the build; clean images are pushed to the registry.",
                "hint": "Run trivy/scout as a gate; push SHA-tagged images. Shift security left. (Security + DevOps.)",
                "order": 3,
                "depends_on": "CAP3-2",
            },
            {
                "jira_key": "CAP3-4",
                "title": "Write Kubernetes manifests",
                "description": "Author Deployment, Service, and config for the app with probes and resource limits.",
                "acceptance_criteria": "Manifests deploy the app with readiness/liveness probes and limits.",
                "hint": "Reference the registry image by SHA. Add probes, requests/limits, and config via ConfigMap/Secret. (Kubernetes skills.)",
                "order": 4,
                "depends_on": "CAP3-3",
            },
            {
                "jira_key": "CAP3-5",
                "title": "Deploy with a safe rollout",
                "description": "Deploy to the cluster from CI with a rolling update strategy.",
                "acceptance_criteria": "A new image rolls out without dropping traffic.",
                "hint": "Configure RollingUpdate (maxUnavailable/maxSurge) and gate on readiness. Deploy the tested SHA from CI. (K8s + DevOps.)",
                "order": 5,
                "depends_on": "CAP3-4",
            },
            {
                "jira_key": "CAP3-6",
                "title": "Add observability",
                "description": "Expose app metrics and add a dashboard plus an SLO-based alert.",
                "acceptance_criteria": "Live metrics are visible and an alert is defined on an SLO.",
                "hint": "Instrument RED metrics, scrape with Prometheus, dashboard in Grafana, alert on burn rate. (Observability.)",
                "order": 6,
                "depends_on": "CAP3-5",
            },
            {
                "jira_key": "CAP3-7",
                "title": "Practise a rollback",
                "description": "Ship a deliberately broken version, detect it, and roll back to the previous image.",
                "acceptance_criteria": "The bad rollout is detected and reverted to the prior known-good revision.",
                "hint": "`kubectl rollout undo` or redeploy the previous SHA. Fast rollback beats forward-fixing under pressure. (K8s + DevOps.)",
                "order": 7,
                "depends_on": "CAP3-6",
            },
        ],
    },
    {
        "technology_slug": "baremetal",
        "title": "Capstone: Build a Private Cloud — Bare Metal → Hypervisor → Network → VM Fleet",
        "slug": "capstone-baremetal-hypervisor-cloud",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Bare Metal + Linux + Networking + Virtualization). Start from a raw "
            "server: provision it via PXE, install a KVM hypervisor, build the virtual networking and "
            "storage, provision a small VM fleet, and validate the foundation of a private cloud."
        ),
        "objectives": [
            "Provision bare metal via PXE",
            "Stand up a KVM hypervisor",
            "Build virtual networking and storage",
            "Provision and manage a VM fleet",
        ],
        "difficulty": "advanced",
        "estimated_hours": 8,
        "order": 13,
        "tasks": [
            {
                "jira_key": "CAP4-1",
                "title": "Provision the host via PXE",
                "description": "Network-boot the server and run an unattended Linux install.",
                "acceptance_criteria": "The bare-metal host installs unattended and boots into Linux.",
                "hint": "Use a PXE/DHCP/TFTP setup with a kickstart/preseed. Trigger PXE boot via IPMI. (Bare-metal provisioning.)",
                "order": 1,
            },
            {
                "jira_key": "CAP4-2",
                "title": "Harden and prepare the host",
                "description": "Apply baseline hardening and install virtualization prerequisites.",
                "acceptance_criteria": "The host is hardened and ready to act as a hypervisor.",
                "hint": "SSH keys, firewall, updates; confirm VT-x/VT-d. (Linux + Security skills on the new host.)",
                "order": 2,
                "depends_on": "CAP4-1",
            },
            {
                "jira_key": "CAP4-3",
                "title": "Install the KVM hypervisor",
                "description": "Install KVM/libvirt and verify the host can run virtual machines.",
                "acceptance_criteria": "`virt-host-validate` passes and libvirt is running.",
                "hint": "Install qemu-kvm/libvirt/virt-install; start libvirtd. (Virtualization on bare metal.)",
                "order": 3,
                "depends_on": "CAP4-2",
            },
            {
                "jira_key": "CAP4-4",
                "title": "Build virtual networking",
                "description": "Create a bridge (and optionally VLAN segments) for VM connectivity.",
                "acceptance_criteria": "VMs attached to the bridge can reach the network.",
                "hint": "Bridge the physical NIC; add VLAN sub-interfaces if segmenting tiers. (Networking + virtualization.)",
                "order": 4,
                "depends_on": "CAP4-3",
            },
            {
                "jira_key": "CAP4-5",
                "title": "Set up VM storage",
                "description": "Create a libvirt storage pool for VM disks.",
                "acceptance_criteria": "A storage pool is active and can allocate VM volumes.",
                "hint": "Define a directory or LVM-backed pool; use qcow2 for thin/snapshot disks. (Storage + virtualization.)",
                "order": 5,
                "depends_on": "CAP4-3",
            },
            {
                "jira_key": "CAP4-6",
                "title": "Provision a VM fleet",
                "description": "Create several VMs (e.g. lb/app/db) on the bridge and pool using cloud images/cloud-init.",
                "acceptance_criteria": "Multiple VMs boot, get addresses, and are reachable by SSH.",
                "hint": "Script `virt-install` with cloud-init for repeatable VMs. This is a mini-cloud on one host. (Virtualization + Linux.)",
                "order": 6,
                "depends_on": "CAP4-5",
            },
            {
                "jira_key": "CAP4-7",
                "title": "Validate and document the platform",
                "description": "Verify inter-VM networking and write up how this scales to a multi-host cloud.",
                "acceptance_criteria": "VMs communicate as designed and a doc explains the path to a real private cloud.",
                "hint": "Test connectivity across the tiers; note that shared storage + live migration across hosts is the next step (the VMware/OpenStack model). (Synthesis.)",
                "order": 7,
                "depends_on": "CAP4-6",
            },
        ],
    },
    {
        "technology_slug": "security",
        "title": "Capstone: Secure the Stack — Hardening → TLS/PKI → Secrets → Monitoring",
        "slug": "capstone-security-end-to-end",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Security + Linux + Networking + DevOps). Take a working multi-tier "
            "deployment and make it defensible end to end: harden the hosts, lock the network, put TLS/PKI "
            "everywhere, centralise secrets, and add intrusion detection and alerting. Security as a layer "
            "across the whole stack."
        ),
        "objectives": [
            "Harden hosts and the network perimeter",
            "Encrypt traffic with TLS/PKI and mTLS",
            "Centralise and rotate secrets",
            "Add detection, logging, and alerting",
        ],
        "difficulty": "advanced",
        "estimated_hours": 8,
        "order": 14,
        "tasks": [
            {
                "jira_key": "CAP5-1",
                "title": "Harden the hosts",
                "description": "Apply the CIS-style baseline (SSH, PAM, SELinux, auditd) across the stack's hosts.",
                "acceptance_criteria": "Each host meets the hardening baseline and passes a scan.",
                "hint": "Reuse hardening automation across lb/app/db. Verify with a compliance scan. (Security + Linux.)",
                "order": 1,
            },
            {
                "jira_key": "CAP5-2",
                "title": "Lock down the network",
                "description": "Apply default-deny firewalls and tier-to-tier rules so only required flows are allowed.",
                "acceptance_criteria": "Only the intended flows (LB↔app↔db) are permitted; everything else is blocked.",
                "hint": "Default-deny inbound; allow LB↔app↔db on specific ports only; restrict SSH to a mgmt CIDR. (Networking + Security.)",
                "order": 2,
                "depends_on": "CAP5-1",
            },
            {
                "jira_key": "CAP5-3",
                "title": "Stand up a private CA",
                "description": "Create a CA and issue certificates for the services.",
                "acceptance_criteria": "Service certs are issued by your CA and verify against it.",
                "hint": "Build a CA, issue SAN certs per service, distribute the CA to the trust stores. (Security/PKI.)",
                "order": 3,
            },
            {
                "jira_key": "CAP5-4",
                "title": "Encrypt traffic with TLS",
                "description": "Serve the app and LB over HTTPS and encrypt the DB connection.",
                "acceptance_criteria": "All tiers communicate over TLS; plaintext is rejected.",
                "hint": "Terminate TLS at the LB, use HTTPS to the app, and require TLS to the DB. (PKI + Networking.)",
                "order": 4,
                "depends_on": "CAP5-3",
            },
            {
                "jira_key": "CAP5-5",
                "title": "Enforce mTLS between tiers",
                "description": "Require client certificates for service-to-service calls.",
                "acceptance_criteria": "Calls without a valid client cert are rejected between tiers.",
                "hint": "Issue client certs from the CA; configure services to require and verify them. Zero-trust between tiers. (PKI.)",
                "order": 5,
                "depends_on": "CAP5-4",
            },
            {
                "jira_key": "CAP5-6",
                "title": "Centralise and rotate secrets",
                "description": "Move credentials into a secrets manager and have services fetch them at runtime.",
                "acceptance_criteria": "No plaintext secrets remain in configs; a rotation works without downtime.",
                "hint": "Stand up a secrets manager, scope access per service, deliver at runtime, then rotate. (Security + DevOps.)",
                "order": 6,
                "depends_on": "CAP5-1",
            },
            {
                "jira_key": "CAP5-7",
                "title": "Add detection and logging",
                "description": "Centralise logs and add file-integrity/intrusion detection across the hosts.",
                "acceptance_criteria": "Sensitive changes and intrusions generate centralised, time-synced events.",
                "hint": "Ship logs to a collector with synced time; add AIDE + auditd + fail2ban. (Security + DevOps.)",
                "order": 7,
                "depends_on": "CAP5-2",
            },
            {
                "jira_key": "CAP5-8",
                "title": "Alert and run a tabletop",
                "description": "Add security alerts and run a brief incident tabletop to validate the response.",
                "acceptance_criteria": "A modelled intrusion triggers an alert and a documented response runs.",
                "hint": "Alert on auth anomalies/integrity changes. Walk through detect→contain→recover. Security is only real if you can respond. (IR.)",
                "order": 8,
                "depends_on": "CAP5-7",
            },
        ],
    },

    # ──────────────────────────────────────────────────────────────────
    # P4: additional phased "zero-to-hero" projects, including cross-tech
    # capstones that exercise the new cross-technology handoff scenarios
    # (Terraform->Ansible, Docker->K8s, DB<->storage/network, Security<->Linux,
    # Networking<->Linux, GPU<->K8s). Each phase is a guided Jira ticket with a
    # depends_on chain so the learner walks the real pipeline order.
    # ──────────────────────────────────────────────────────────────────
    {
        "technology_slug": "terraform",
        "title": "Capstone: Provision → Configure → Deploy → Observe (Terraform + Ansible + Docker + K8s)",
        "slug": "capstone-provision-to-prod-iac-config-deploy",
        "architecture_type": "3tier",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Terraform + Ansible + Docker + Kubernetes + Linux). Walk a change "
            "all the way from infrastructure-as-code to a running, observed workload: provision hosts with "
            "Terraform, hand the outputs to Ansible to configure them, containerise the app, migrate the "
            "compose service onto Kubernetes, and wire monitoring. Every phase hands its artifact to the "
            "next technology — exactly where real pipelines break."
        ),
        "objectives": [
            "Provision infrastructure as code with Terraform and expose its outputs",
            "Reconcile a Terraform-rendered Ansible inventory and configure the hosts",
            "Containerise the app and migrate the compose service to a valid Kubernetes Deployment",
            "Expose the workload and stand up monitoring/alerting",
        ],
        "difficulty": "advanced",
        "estimated_hours": 10,
        "order": 12,
        "tasks": [
            {
                "jira_key": "CAP6-1",
                "title": "Provision the fleet with Terraform",
                "description": "Use Terraform to create the network and the app/db hosts, and publish their private IPs as an output (web_private_ips).",
                "acceptance_criteria": "terraform apply creates the hosts and `terraform output -json web_private_ips` lists the real addresses.",
                "hint": "Keep state remote, model hosts in a module, and add an `output` block for the private IPs the next stage consumes. (Terraform skills.)",
                "order": 1,
            },
            {
                "jira_key": "CAP6-2",
                "title": "Reconcile the Terraform → Ansible inventory",
                "description": "The wrapper that renders Terraform output into /home/ansible/inventory/provisioned_hosts.ini drifted. Re-render it so the [webservers] group and addresses match the real state.",
                "acceptance_criteria": "`ansible-inventory -i provisioned_hosts.ini --list` shows the real hosts and `ansible webservers -m ping` reaches them all.",
                "hint": "Diff `terraform output -json` against the rendered inventory; fix the group header and one host line per real IP. (Terraform→Ansible handoff.)",
                "order": 2,
                "depends_on": "CAP6-1",
            },
            {
                "jira_key": "CAP6-3",
                "title": "Configure the hosts with Ansible",
                "description": "Run the role that installs the runtime, opens the app port, and lays down the base config across the webservers group.",
                "acceptance_criteria": "An idempotent playbook run completes with no failed tasks and the runtime is installed on every host.",
                "hint": "Make tasks idempotent (handlers for restarts), and confirm a second run reports `changed=0`. (Ansible skills.)",
                "order": 3,
                "depends_on": "CAP6-2",
            },
            {
                "jira_key": "CAP6-4",
                "title": "Containerise the application",
                "description": "Write a multi-stage Dockerfile for the app (non-root, healthcheck) and build the image.",
                "acceptance_criteria": "The image builds and runs locally as a container exposing the app port.",
                "hint": "Multi-stage build to keep the runtime image small; add a HEALTHCHECK. (Docker skills.)",
                "order": 4,
                "depends_on": "CAP6-3",
            },
            {
                "jira_key": "CAP6-5",
                "title": "Migrate the compose service to Kubernetes",
                "description": "Convert the docker-compose `api` service into a valid Kubernetes Deployment (drop compose-only keys, replace the bind mount, add a containerPort and resource requests).",
                "acceptance_criteria": "`kubectl apply --dry-run=client -f deployment.yaml` is accepted and the Deployment schedules.",
                "hint": "container_name and host bind mounts are not valid Pod spec; use an emptyDir/configMap volume and set resources.requests. (Docker→Kubernetes migration.)",
                "order": 5,
                "depends_on": "CAP6-4",
            },
            {
                "jira_key": "CAP6-6",
                "title": "Expose the workload",
                "description": "Add a Service (and Ingress) so the app is reachable by name inside the cluster.",
                "acceptance_criteria": "`kubectl get svc,ingress` shows the app exposed and endpoints populate.",
                "hint": "Confirm the Service selector matches the Deployment's pod labels so endpoints fill. (Kubernetes networking.)",
                "order": 6,
                "depends_on": "CAP6-5",
            },
            {
                "jira_key": "CAP6-7",
                "title": "Add monitoring and alerts",
                "description": "Scrape the app/cluster metrics, build a dashboard, and set an alert on error rate or pod restarts.",
                "acceptance_criteria": "Metrics are scraped, a dashboard renders, and a test alert fires and resolves.",
                "hint": "Expose a metrics endpoint, point the scraper at it, and write one meaningful alert rule. (Observability.)",
                "order": 7,
                "depends_on": "CAP6-6",
            },
            {
                "jira_key": "CAP6-8",
                "title": "Validate the full pipeline end to end",
                "description": "Smoke-test from provision to running workload, then document the runbook for the handoffs.",
                "acceptance_criteria": "A single pass from `terraform apply` to a served, monitored app succeeds and the runbook captures each handoff.",
                "hint": "Tear down and re-run once to prove the chain is repeatable. (Cross-tech validation.)",
                "order": 8,
                "depends_on": "CAP6-7",
            },
        ],
    },
    {
        "technology_slug": "database",
        "title": "Capstone: Database Platform — Storage, Replication & HA (DB + Linux + Network)",
        "slug": "capstone-db-platform-storage-replication-ha",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Database + Linux storage + Networking). Build a resilient database "
            "platform from the ground up: lay out storage on the Linux host for the data and tablespaces, "
            "tune the engine, then stand up streaming replication to a replica across the network and prove "
            "failover. Each phase straddles the DB and the host/network beneath it — the seams where "
            "production databases actually fail."
        ),
        "objectives": [
            "Provision and mount dedicated storage for data and tablespaces on the Linux host",
            "Reconcile the database engine config with the new storage layout",
            "Configure cross-host streaming replication over the network",
            "Validate replication health and perform a controlled failover",
        ],
        "difficulty": "advanced",
        "estimated_hours": 9,
        "order": 13,
        "tasks": [
            {
                "jira_key": "CAP7-1",
                "title": "Lay out storage on the Linux host",
                "description": "Provision the spare disk(s) for the data directory and a dedicated tablespace mount, and persist them in fstab.",
                "acceptance_criteria": "The data and tablespace filesystems are mounted with room to grow and survive a remount.",
                "hint": "Partition/format the spare disk, mount it for the tablespace, and add it to /etc/fstab. (Linux storage.)",
                "order": 1,
            },
            {
                "jira_key": "CAP7-2",
                "title": "Move the tablespace onto the new disk",
                "description": "Reconcile postgresql.conf so the full tablespace lives on the new mount, then start the engine and confirm the data volume has headroom.",
                "acceptance_criteria": "The tablespace points at the new storage, the engine starts, and writes to the large tables succeed.",
                "hint": "Point the tablespace location at the new mount in /var/lib/pgsql/data/postgresql.conf and confirm `df` shows headroom. (DB↔Linux storage.)",
                "order": 2,
                "depends_on": "CAP7-1",
            },
            {
                "jira_key": "CAP7-3",
                "title": "Tune the engine for the workload",
                "description": "Set shared_buffers, work_mem, and checkpoint settings appropriate to the host and workload.",
                "acceptance_criteria": "The engine restarts cleanly with tuned settings and a baseline query benchmark improves.",
                "hint": "Size shared_buffers to a fraction of RAM; raise work_mem carefully. Validate with a before/after benchmark. (DB tuning.)",
                "order": 3,
                "depends_on": "CAP7-2",
            },
            {
                "jira_key": "CAP7-4",
                "title": "Open the replication network path",
                "description": "Ensure the replica can reach the primary's database port across the network/firewall.",
                "acceptance_criteria": "The replica host can open a TCP connection to the primary's DB port.",
                "hint": "Open the DB port to the replica's address only, and confirm reachability before configuring replication. (Networking.)",
                "order": 4,
                "depends_on": "CAP7-3",
            },
            {
                "jira_key": "CAP7-5",
                "title": "Configure streaming replication",
                "description": "Reconcile the replica's replication config (unique server-id, correct primary host/port) and start replication (the replication labs in the MySQL track practise this).",
                "acceptance_criteria": "Replication status reports the replica connected and streaming with no clashing server-id.",
                "hint": "A duplicate server-id breaks replication outright; set a unique id and the correct primary host/port. (DB↔Network.)",
                "order": 5,
                "depends_on": "CAP7-4",
            },
            {
                "jira_key": "CAP7-6",
                "title": "Verify replication health and lag",
                "description": "Confirm the replica is caught up and monitor replication lag under write load.",
                "acceptance_criteria": "Replication lag stays bounded under a write workload and the replica is consistent.",
                "hint": "Generate writes on the primary and watch lag converge on the replica. (DB operations.)",
                "order": 6,
                "depends_on": "CAP7-5",
            },
            {
                "jira_key": "CAP7-7",
                "title": "Perform a controlled failover",
                "description": "Promote the replica, repoint the application, and document the recovery procedure.",
                "acceptance_criteria": "The replica is promoted, the app reconnects, and the runbook captures the failover steps.",
                "hint": "Promote, verify writeability, then fail back. Capture every step in the runbook. (HA/DR.)",
                "order": 7,
                "depends_on": "CAP7-6",
            },
        ],
    },
    {
        "technology_slug": "security",
        "title": "Zero to Hardened: Secure a Linux Host to a CIS Baseline",
        "slug": "security-zero-to-hardened-host",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY zero-to-hero (Security + Linux). Take a default Linux host and bring it to a "
            "defensible CIS-style baseline: harden SSH, tighten the firewall to only the ports the app needs, "
            "enforce SELinux, lock down accounts and auditing, and prove the controls with a scan. Security "
            "work is Linux work — every control is applied and verified on the host itself."
        ),
        "objectives": [
            "Harden the SSH daemon to the CIS baseline without locking yourself out",
            "Reduce the firewall to least-privilege for the app",
            "Enforce SELinux and fix the resulting denials properly",
            "Lock down accounts/auditing and prove the baseline with a scan",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 6,
        "order": 7,
        "tasks": [
            {
                "jira_key": "SECZH-1",
                "title": "Baseline the host with a scan",
                "description": "Run the compliance scan to capture the starting posture and the list of failing controls.",
                "acceptance_criteria": "A baseline scan report exists listing the failing CIS controls.",
                "hint": "Run the scanner once before changing anything so you can measure improvement. (Security assessment.)",
                "order": 1,
            },
            {
                "jira_key": "SECZH-2",
                "title": "Harden SSH to the CIS baseline",
                "description": "Disable root login and password auth and pin strong Ciphers/MACs in the SSH drop-in.",
                "acceptance_criteria": "The SSH drop-in disables root login + password auth, restricts to strong crypto, and `sshd -t` validates.",
                "hint": "Edit /etc/ssh/sshd_config.d/50-cis.conf: PermitRootLogin no, PasswordAuthentication no, strong Ciphers/MACs. Keep a session open while testing. (Security↔Linux.)",
                "order": 2,
                "depends_on": "SECZH-1",
            },
            {
                "jira_key": "SECZH-3",
                "title": "Tighten the firewall to least privilege",
                "description": "Reduce the firewall so only the app's required ports are reachable; drop everything else.",
                "acceptance_criteria": "Only the required service ports are open; a port scan confirms the rest are closed.",
                "hint": "Default-deny inbound and add explicit allows only for the app + management. Verify with a scan. (Firewall.)",
                "order": 3,
                "depends_on": "SECZH-2",
            },
            {
                "jira_key": "SECZH-4",
                "title": "Enforce SELinux and fix denials properly",
                "description": "Put SELinux in Enforcing mode and resolve the resulting denials with the correct labels/booleans (never by disabling it).",
                "acceptance_criteria": "SELinux is Enforcing, the app works, and there are no unresolved denials in the audit log.",
                "hint": "Use the correct port labels/booleans for the app rather than setenforce 0. (SELinux.)",
                "order": 4,
                "depends_on": "SECZH-3",
            },
            {
                "jira_key": "SECZH-5",
                "title": "Lock down accounts and auditing",
                "description": "Enforce password/lockout policy, remove unused accounts, and enable auditd with meaningful rules.",
                "acceptance_criteria": "Account policy is enforced, stale accounts are gone, and auditd captures the key events.",
                "hint": "Set faillock + password policy, prune accounts, and add audit rules for privilege use. (Hardening.)",
                "order": 5,
                "depends_on": "SECZH-4",
            },
            {
                "jira_key": "SECZH-6",
                "title": "Re-scan and prove the baseline",
                "description": "Re-run the compliance scan and show the previously-failing controls now pass; document residual risk.",
                "acceptance_criteria": "The follow-up scan shows the targeted controls passing and a short residual-risk note exists.",
                "hint": "Diff the new scan against the baseline to prove each control moved to pass. (Verification.)",
                "order": 6,
                "depends_on": "SECZH-5",
            },
        ],
    },
    {
        "technology_slug": "networking",
        "title": "Host to Datacenter: Build Full Connectivity (Networking + Linux)",
        "slug": "networking-host-to-datacenter-connectivity",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY zero-to-hero (Networking + Linux). Connect a Linux host into a segmented "
            "datacenter network the right way: bring up a bonded uplink to an LACP trunk, tag the app VLAN, "
            "set persistent addressing/routing, open the app through the host firewall, and validate "
            "reachability end to end. Each step is configured on the Linux host to match the switch fabric."
        ),
        "objectives": [
            "Bring up an LACP bond and tagged VLAN to match the switch trunk",
            "Set persistent addressing and a default route",
            "Open the app service through the host firewall",
            "Validate end-to-end reachability across the segments",
        ],
        "difficulty": "advanced",
        "estimated_hours": 7,
        "order": 6,
        "tasks": [
            {
                "jira_key": "NETDC-1",
                "title": "Confirm the switch trunk and plan the host side",
                "description": "Read the switch-side trunk config (LACP + tagged VLAN 30) and plan the matching Linux bond/VLAN.",
                "acceptance_criteria": "A short plan documents the bond mode, VLAN tag, and addressing the host must use.",
                "hint": "Match the host bonding mode to the switch (LACP = 802.3ad) and note which VLANs are tagged. (Networking design.)",
                "order": 1,
            },
            {
                "jira_key": "NETDC-2",
                "title": "Bring up the bonded VLAN uplink",
                "description": "Configure the LACP bond and the tagged VLAN child on the Linux host so the app subnet comes up (see the net-vlan-trunk-native lab).",
                "acceptance_criteria": "ifcfg-bond0 is mode 802.3ad with a tagged bond0.30 on the app subnet, and the link has carrier.",
                "hint": "Set BONDING_OPTS=\"mode=802.3ad ...\" and add the bond0.30 VLAN interface. (Networking↔Linux.)",
                "order": 2,
                "depends_on": "NETDC-1",
            },
            {
                "jira_key": "NETDC-3",
                "title": "Set persistent addressing and default route",
                "description": "Assign the host's app-subnet address and a persistent default gateway that survives reboot.",
                "acceptance_criteria": "The address and default route persist across a network restart and the gateway is reachable.",
                "hint": "Persist GATEWAY in the network config; confirm `ip route` shows the default after a restart. (Linux networking.)",
                "order": 3,
                "depends_on": "NETDC-2",
            },
            {
                "jira_key": "NETDC-4",
                "title": "Open the app through the host firewall",
                "description": "Repair/define the firewalld service for the app's TLS port and bind it to the active zone.",
                "acceptance_criteria": "The app's port is reachable through the firewall and the custom service is enabled in the zone.",
                "hint": "Fix the custom service XML to a valid 8443/tcp definition and add it to the active zone permanently. (Firewall.)",
                "order": 4,
                "depends_on": "NETDC-3",
            },
            {
                "jira_key": "NETDC-5",
                "title": "Enable routing/forwarding if required",
                "description": "If the host bridges segments, enable IP forwarding persistently and confirm the path.",
                "acceptance_criteria": "net.ipv4.ip_forward is persistently set and inter-segment traffic flows as designed.",
                "hint": "Set ip_forward in a sysctl drop-in so it persists; only enable it if the host is meant to route. (Routing.)",
                "order": 5,
                "depends_on": "NETDC-4",
            },
            {
                "jira_key": "NETDC-6",
                "title": "Validate end-to-end reachability",
                "description": "Prove reachability from another segment to the app and capture latency/path.",
                "acceptance_criteria": "A client on another segment reaches the app, and traceroute/ping confirm the expected path.",
                "hint": "Test from off-subnet so you exercise the trunk, route, and firewall together. (Validation.)",
                "order": 6,
                "depends_on": "NETDC-5",
            },
            {
                "jira_key": "NETDC-7",
                "title": "Document the network runbook",
                "description": "Write the runbook covering the bond/VLAN, addressing, firewall, and recovery steps.",
                "acceptance_criteria": "A runbook captures the full host-to-datacenter configuration and how to recover it.",
                "hint": "Include the exact config files touched so the next engineer can rebuild it. (Operations.)",
                "order": 7,
                "depends_on": "NETDC-6",
            },
        ],
    },
    {
        "technology_slug": "gpu",
        "title": "Accelerated Kubernetes: From GPU Drivers to Scheduled GPU Pods (GPU + Kubernetes)",
        "slug": "gpu-accelerated-k8s-platform",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY zero-to-hero (GPU + Kubernetes). Turn a GPU host into a node that can schedule "
            "accelerated workloads: install/verify the driver, make the NVIDIA container runtime the default, "
            "deploy the device plugin so the node advertises nvidia.com/gpu, schedule a GPU pod, and add GPU "
            "health monitoring. Each phase connects the GPU/driver layer to the Kubernetes scheduler above it."
        ),
        "objectives": [
            "Install and verify the NVIDIA driver on the host",
            "Make the NVIDIA container runtime the default",
            "Deploy the device plugin so the node advertises nvidia.com/gpu",
            "Schedule a GPU workload and add GPU health monitoring",
        ],
        "difficulty": "advanced",
        "estimated_hours": 7,
        "order": 6,
        "tasks": [
            {
                "jira_key": "GPUK8S-1",
                "title": "Install and verify the GPU driver",
                "description": "Load the NVIDIA driver on the host and confirm the GPU is healthy.",
                "acceptance_criteria": "`nvidia-smi` reports the GPU healthy with the expected driver version.",
                "hint": "Load the kernel module and confirm with nvidia-smi before touching the container stack. (GPU host.)",
                "order": 1,
            },
            {
                "jira_key": "GPUK8S-2",
                "title": "Make the NVIDIA container runtime the default",
                "description": "Configure the container runtime so GPU containers can access the device.",
                "acceptance_criteria": "A test GPU container can run nvidia-smi through the runtime.",
                "hint": "Set the default runtime to nvidia in the runtime config and restart the runtime. (Container runtime.)",
                "order": 2,
                "depends_on": "GPUK8S-1",
            },
            {
                "jira_key": "GPUK8S-3",
                "title": "Deploy the NVIDIA device plugin",
                "description": "Correct and apply the device-plugin DaemonSet so the node advertises nvidia.com/gpu (see the gn-k8s-gpu-not-advertised lab).",
                "acceptance_criteria": "`kubectl describe node` shows nvidia.com/gpu capacity and the plugin pod is Running.",
                "hint": "Fix the image tag and the /var/lib/kubelet/device-plugins mount, and ensure the runtime selects nvidia. (GPU↔Kubernetes.)",
                "order": 3,
                "depends_on": "GPUK8S-2",
            },
            {
                "jira_key": "GPUK8S-4",
                "title": "Schedule a GPU workload",
                "description": "Deploy a pod that requests nvidia.com/gpu and confirm it lands on the GPU node.",
                "acceptance_criteria": "A pod requesting a GPU is Running on the GPU node and can see the device.",
                "hint": "Add `resources.limits: nvidia.com/gpu: 1` to the pod spec so the scheduler places it on the GPU node. (Kubernetes scheduling.)",
                "order": 4,
                "depends_on": "GPUK8S-3",
            },
            {
                "jira_key": "GPUK8S-5",
                "title": "Verify isolation and sharing",
                "description": "Confirm GPU requests are honored and a second pod queues when the GPU is fully allocated.",
                "acceptance_criteria": "GPU allocation is enforced — an over-subscribed pod stays Pending until capacity frees.",
                "hint": "Request more GPUs than the node has and confirm the extra pod stays Pending. (Resource isolation.)",
                "order": 5,
                "depends_on": "GPUK8S-4",
            },
            {
                "jira_key": "GPUK8S-6",
                "title": "Add GPU health monitoring",
                "description": "Export GPU metrics (utilisation, memory, temperature, ECC) and alert on unhealthy GPUs.",
                "acceptance_criteria": "GPU metrics are scraped and an alert fires when a GPU is marked unhealthy.",
                "hint": "Run a GPU metrics exporter and add an alert on ECC errors or a fallen-off GPU. (GPU observability.)",
                "order": 6,
                "depends_on": "GPUK8S-5",
            },
            {
                "jira_key": "GPUK8S-7",
                "title": "Document the accelerated-node runbook",
                "description": "Capture the driver→runtime→device-plugin→scheduling chain and how to recover a node.",
                "acceptance_criteria": "A runbook documents the full GPU-on-Kubernetes setup and node recovery steps.",
                "hint": "List the exact configs and manifests so a new GPU node can be brought up the same way. (Operations.)",
                "order": 7,
                "depends_on": "GPUK8S-6",
            },
        ],
    },

    # ─────────────────────────────────────────────────────────────────────────
    # Grafana Observability — zero-to-hero (5 projects)
    # Mapped to the in-app Grafana simulator: datasources, dashboards, panels,
    # template variables, alert rules, contact points and notification policies.
    # ─────────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "grafana",
        "title": "Grafana Foundations: Connect a Datasource & Build Your First Dashboard",
        "slug": "grafana-first-dashboard",
        "architecture_type": "custom",
        "description": (
            "Stand up Grafana from scratch: wire a Prometheus datasource, build a dashboard with "
            "time-series and stat panels, and save it to a folder. Follow each Jira ticket to go from an "
            "empty Grafana to a working overview dashboard."
        ),
        "objectives": [
            "Add and validate a Prometheus datasource",
            "Create a dashboard with a time-series panel driven by a PromQL query",
            "Add a stat/gauge panel with thresholds",
            "Organise dashboards into a folder and save a version",
        ],
        "difficulty": "beginner",
        "estimated_hours": 2,
        "order": 1,
        "tasks": [
            {
                "jira_key": "GRAF1-1",
                "title": "Add a Prometheus datasource",
                "description": "Configure a Prometheus datasource pointing at the cluster Prometheus and confirm the connection test succeeds.",
                "acceptance_criteria": "A Prometheus datasource exists and 'Save & test' reports the datasource is working.",
                "hint": "Configuration → Data sources → Add data source → Prometheus. Set the URL and click 'Save & test'.",
                "order": 1,
            },
            {
                "jira_key": "GRAF1-2",
                "title": "Create a dashboard with a time-series panel",
                "description": "Create a new dashboard and add a time-series panel that graphs a PromQL query (e.g. node CPU usage).",
                "acceptance_criteria": "A dashboard contains a time-series panel that renders data from the Prometheus datasource.",
                "hint": "New dashboard → Add visualization → pick the Prometheus datasource → enter a query like rate(node_cpu_seconds_total[5m]).",
                "order": 2,
                "depends_on": "GRAF1-1",
            },
            {
                "jira_key": "GRAF1-3",
                "title": "Add a stat panel with thresholds",
                "description": "Add a stat (single-value) panel showing current memory usage, with green/amber/red thresholds.",
                "acceptance_criteria": "A stat panel shows the latest value and changes colour based on configured thresholds.",
                "hint": "Add a Stat visualization, set the query, then configure Thresholds under the panel options.",
                "order": 3,
                "depends_on": "GRAF1-2",
            },
            {
                "jira_key": "GRAF1-4",
                "title": "Organise dashboards into a folder",
                "description": "Create a folder named 'Infrastructure' and move the new dashboard into it.",
                "acceptance_criteria": "The dashboard lives inside the 'Infrastructure' folder.",
                "hint": "Dashboards → New → New folder, then set the dashboard's folder in its settings.",
                "order": 4,
                "depends_on": "GRAF1-3",
            },
            {
                "jira_key": "GRAF1-5",
                "title": "Save and version the dashboard",
                "description": "Save the dashboard with a descriptive message so a version is recorded and can be restored later.",
                "acceptance_criteria": "The dashboard has at least one saved version with a commit message in its version history.",
                "hint": "Use Save dashboard and add a message; review under dashboard settings → Versions.",
                "order": 5,
                "depends_on": "GRAF1-4",
            },
        ],
    },
    {
        "technology_slug": "grafana",
        "title": "Dynamic Dashboards: Template Variables & Repeating Panels",
        "slug": "grafana-template-variables",
        "architecture_type": "custom",
        "description": (
            "Turn a static dashboard into a reusable one. Add query-based template variables for instance and job, "
            "drive panels from those variables, and use repeating rows so one dashboard serves the whole fleet."
        ),
        "objectives": [
            "Create query-based template variables (job, instance)",
            "Parameterise panel queries with the variables",
            "Use repeating panels/rows for per-instance views",
            "Set a sensible default and 'All' option",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 2,
        "order": 2,
        "tasks": [
            {
                "jira_key": "GRAFTV-1",
                "title": "Add a query-based 'job' variable",
                "description": "Create a dashboard variable named job populated from label_values(job).",
                "acceptance_criteria": "A 'job' variable shows the available jobs in its dropdown.",
                "hint": "Dashboard settings → Variables → New → Query type → label_values(job).",
                "order": 1,
            },
            {
                "jira_key": "GRAFTV-2",
                "title": "Add a dependent 'instance' variable",
                "description": "Create an instance variable scoped to the selected job via label_values(up{job=\"$job\"}, instance).",
                "acceptance_criteria": "Selecting a job filters the instance dropdown to that job's instances.",
                "hint": "Use label_values(up{job=\"$job\"}, instance) so the second variable depends on the first.",
                "order": 2,
                "depends_on": "GRAFTV-1",
            },
            {
                "jira_key": "GRAFTV-3",
                "title": "Parameterise panel queries",
                "description": "Update the panels to filter by $job and $instance so they react to the variable selections.",
                "acceptance_criteria": "Changing the variables updates every panel's data accordingly.",
                "hint": "Edit each query to include {job=\"$job\", instance=\"$instance\"}.",
                "order": 3,
                "depends_on": "GRAFTV-2",
            },
            {
                "jira_key": "GRAFTV-4",
                "title": "Enable 'All' and a default value",
                "description": "Allow the 'All' option on the instance variable and set a default selection.",
                "acceptance_criteria": "The instance variable supports 'All' and opens with a sensible default.",
                "hint": "In the variable settings, toggle 'Include All option' and set the default in selection options.",
                "order": 4,
                "depends_on": "GRAFTV-3",
            },
            {
                "jira_key": "GRAFTV-5",
                "title": "Repeat a row per instance",
                "description": "Configure a dashboard row to repeat for each selected instance so the fleet is visible at a glance.",
                "acceptance_criteria": "Selecting multiple instances renders one repeated row per instance.",
                "hint": "Add a row, open Row options, and set 'Repeat for' to the instance variable.",
                "order": 5,
                "depends_on": "GRAFTV-4",
            },
        ],
    },
    {
        "technology_slug": "grafana",
        "title": "Alerting in Grafana: Rules, Contact Points & Notification Policies",
        "slug": "grafana-alerting-pipeline",
        "architecture_type": "custom",
        "description": (
            "Build a complete Grafana-managed alerting pipeline: define an alert rule on high CPU, create a contact "
            "point, route alerts with a notification policy, and verify the alert fires and resolves."
        ),
        "objectives": [
            "Create a Grafana-managed alert rule with a threshold",
            "Add a contact point (webhook/email)",
            "Route alerts via a notification policy with labels",
            "Validate firing and resolved states",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 3,
        "tasks": [
            {
                "jira_key": "GRAFAL-1",
                "title": "Create a high-CPU alert rule",
                "description": "Define a Grafana-managed alert rule that fires when CPU usage exceeds 80% for 5 minutes.",
                "acceptance_criteria": "An alert rule exists with a threshold condition and a 5m 'for' duration.",
                "hint": "Alerting → Alert rules → New. Use a PromQL query, a threshold of 0.8, and set 'for' to 5m.",
                "order": 1,
            },
            {
                "jira_key": "GRAFAL-2",
                "title": "Add a contact point",
                "description": "Create a contact point (webhook or email) that will receive alert notifications.",
                "acceptance_criteria": "A contact point exists and its test notification succeeds.",
                "hint": "Alerting → Contact points → Add contact point. Use the Test button to confirm delivery.",
                "order": 2,
                "depends_on": "GRAFAL-1",
            },
            {
                "jira_key": "GRAFAL-3",
                "title": "Label the alert rule",
                "description": "Add a severity=critical label to the alert rule so it can be routed by policy.",
                "acceptance_criteria": "The alert rule carries a severity=critical label.",
                "hint": "Edit the rule and add labels in the 'Add labels' section.",
                "order": 3,
                "depends_on": "GRAFAL-2",
            },
            {
                "jira_key": "GRAFAL-4",
                "title": "Route alerts with a notification policy",
                "description": "Create a notification policy that matches severity=critical and sends to the new contact point.",
                "acceptance_criteria": "A notification policy matches severity=critical and targets the contact point.",
                "hint": "Alerting → Notification policies → add a nested policy with a matcher severity = critical.",
                "order": 4,
                "depends_on": "GRAFAL-3",
            },
            {
                "jira_key": "GRAFAL-5",
                "title": "Verify firing and resolved",
                "description": "Trigger the condition, confirm the alert enters Firing and a notification is sent, then confirm it Resolves.",
                "acceptance_criteria": "The alert transitions Pending → Firing → Resolved and the contact point is notified.",
                "hint": "Watch the alert state on the Alert rules page; check the contact point received the notification.",
                "order": 5,
                "depends_on": "GRAFAL-4",
            },
        ],
    },
    {
        "technology_slug": "grafana",
        "title": "Troubleshoot 'No Data' and Broken Panels",
        "slug": "grafana-troubleshoot-no-data",
        "architecture_type": "custom",
        "description": (
            "A previously-working dashboard now shows 'No data' and a panel error. Diagnose and fix the datasource "
            "outage, the malformed PromQL query, and an unresolved template variable so the dashboard renders again."
        ),
        "objectives": [
            "Diagnose a failing datasource",
            "Fix a malformed PromQL query in a panel",
            "Resolve an empty/unresolved template variable",
            "Confirm the whole dashboard renders",
        ],
        "difficulty": "advanced",
        "estimated_hours": 2,
        "order": 4,
        "tasks": [
            {
                "jira_key": "GRAFND-1",
                "title": "Confirm the datasource health",
                "description": "Identify why panels show 'No data' by testing the datasource and checking its URL/auth.",
                "acceptance_criteria": "The datasource 'Save & test' passes after the misconfiguration is corrected.",
                "hint": "Configuration → Data sources → open the failing one → Save & test; fix the URL if it errors.",
                "order": 1,
            },
            {
                "jira_key": "GRAFND-2",
                "title": "Fix the malformed panel query",
                "description": "One panel uses an invalid PromQL expression. Correct it so the query parses and returns data.",
                "acceptance_criteria": "The panel renders data and the query inspector reports no parse error.",
                "hint": "Open the panel → Edit → use the query inspector to see the error; fix the function/label syntax.",
                "order": 2,
                "depends_on": "GRAFND-1",
            },
            {
                "jira_key": "GRAFND-3",
                "title": "Resolve the empty template variable",
                "description": "A template variable returns no values, breaking dependent panels. Fix its query so it populates.",
                "acceptance_criteria": "The variable dropdown lists values and dependent panels render.",
                "hint": "Check the variable's label_values() query against the corrected datasource.",
                "order": 3,
                "depends_on": "GRAFND-2",
            },
            {
                "jira_key": "GRAFND-4",
                "title": "Verify the dashboard is healthy",
                "description": "Reload the dashboard and confirm every panel renders without errors across the default time range.",
                "acceptance_criteria": "All panels render data with no 'No data' or error states.",
                "hint": "Refresh and scan each panel; use the dashboard's panel inspector for any stragglers.",
                "order": 4,
                "depends_on": "GRAFND-3",
            },
        ],
    },
    {
        "technology_slug": "grafana",
        "title": "Dashboards as Code: Provisioning & Version Control",
        "slug": "grafana-provisioning-as-code",
        "architecture_type": "custom",
        "description": (
            "Make dashboards and datasources reproducible. Export a dashboard to JSON, define datasource and dashboard "
            "provisioning files, and confirm Grafana loads them on startup so the setup survives a rebuild."
        ),
        "objectives": [
            "Export a dashboard to JSON model",
            "Write a datasource provisioning file",
            "Write a dashboard provisioning provider",
            "Verify provisioned objects load and are read-only",
        ],
        "difficulty": "advanced",
        "estimated_hours": 3,
        "order": 5,
        "tasks": [
            {
                "jira_key": "GRAFPR-1",
                "title": "Export the dashboard JSON",
                "description": "Export the working overview dashboard to its JSON model for source control.",
                "acceptance_criteria": "A dashboard JSON file is produced and stored under a provisioning path.",
                "hint": "Dashboard settings → JSON Model, or Share → Export → Save to file.",
                "order": 1,
            },
            {
                "jira_key": "GRAFPR-2",
                "title": "Provision the datasource",
                "description": "Create a datasources.yaml provisioning file that defines the Prometheus datasource declaratively.",
                "acceptance_criteria": "A provisioning YAML defines the datasource with name, type and URL.",
                "hint": "Put a file under provisioning/datasources/ with apiVersion: 1 and a datasources list.",
                "order": 2,
                "depends_on": "GRAFPR-1",
            },
            {
                "jira_key": "GRAFPR-3",
                "title": "Provision the dashboard provider",
                "description": "Create a dashboards.yaml provider that points Grafana at the folder of dashboard JSON files.",
                "acceptance_criteria": "A provisioning YAML defines a file provider pointing at the dashboards path.",
                "hint": "Put a file under provisioning/dashboards/ with a providers list and a 'path' option.",
                "order": 3,
                "depends_on": "GRAFPR-2",
            },
            {
                "jira_key": "GRAFPR-4",
                "title": "Reload and verify provisioning",
                "description": "Restart/reload Grafana and confirm the datasource and dashboard appear from provisioning.",
                "acceptance_criteria": "The provisioned datasource and dashboard are present after reload.",
                "hint": "After reload, the objects appear automatically — provisioned dashboards cannot be deleted from the UI.",
                "order": 4,
                "depends_on": "GRAFPR-3",
            },
            {
                "jira_key": "GRAFPR-5",
                "title": "Confirm reproducibility",
                "description": "Delete the in-memory copy and reload to prove the provisioning files fully recreate the setup.",
                "acceptance_criteria": "After a clean reload the dashboard and datasource are restored solely from the files.",
                "hint": "Provisioned objects are re-created on startup; the JSON + YAML are the single source of truth.",
                "order": 5,
                "depends_on": "GRAFPR-4",
            },
        ],
    },

    # ─────────────────────────────────────────────────────────────────────────
    # Prometheus Monitoring — zero-to-hero (5 projects)
    # Mapped to the in-app Prometheus simulator: scrape configs, exporters,
    # PromQL, recording rules, alerting rules and Alertmanager routing.
    # ─────────────────────────────────────────────────────────────────────────
    {
        "technology_slug": "prometheus",
        "title": "Prometheus Foundations: Scrape Targets & Explore Metrics",
        "slug": "prometheus-first-scrape",
        "architecture_type": "custom",
        "description": (
            "Get Prometheus collecting data: write a scrape config for a job, confirm targets are UP, and explore the "
            "collected metrics. Follow each Jira ticket to go from an empty config to a healthy, queryable Prometheus."
        ),
        "objectives": [
            "Write a scrape_config for a static target job",
            "Reload Prometheus and confirm targets are UP",
            "Explore metrics with the expression browser",
            "Inspect labels and the /targets page",
        ],
        "difficulty": "beginner",
        "estimated_hours": 2,
        "order": 1,
        "tasks": [
            {
                "jira_key": "PROM1-1",
                "title": "Add a scrape job",
                "description": "Add a scrape_config named 'node' with a static_configs target for the node exporter on :9100.",
                "acceptance_criteria": "prometheus.yml contains a 'node' job with the correct static target.",
                "hint": "Under scrape_configs add - job_name: node with static_configs: [{ targets: ['localhost:9100'] }].",
                "order": 1,
            },
            {
                "jira_key": "PROM1-2",
                "title": "Reload and validate the config",
                "description": "Reload Prometheus and confirm the configuration is accepted without errors.",
                "acceptance_criteria": "Prometheus reloads cleanly and the new job appears in the runtime config.",
                "hint": "Use promtool check config prometheus.yml, then POST /-/reload or restart.",
                "order": 2,
                "depends_on": "PROM1-1",
            },
            {
                "jira_key": "PROM1-3",
                "title": "Confirm the target is UP",
                "description": "Open the /targets page and confirm the node job's endpoint shows state UP.",
                "acceptance_criteria": "The node target is listed with state UP and a recent successful scrape.",
                "hint": "Status → Targets, or query up{job=\"node\"} and expect a value of 1.",
                "order": 3,
                "depends_on": "PROM1-2",
            },
            {
                "jira_key": "PROM1-4",
                "title": "Explore metrics",
                "description": "Use the expression browser to graph a basic metric such as node CPU or memory.",
                "acceptance_criteria": "A PromQL expression returns and graphs data in the expression browser.",
                "hint": "Try node_memory_MemAvailable_bytes or rate(node_cpu_seconds_total[5m]).",
                "order": 4,
                "depends_on": "PROM1-3",
            },
            {
                "jira_key": "PROM1-5",
                "title": "Inspect labels",
                "description": "Examine the labels attached to the scraped series and explain the role of job and instance.",
                "acceptance_criteria": "You can list the labels on a series and identify the job and instance labels.",
                "hint": "Click a series in the expression browser, or query a metric and read its label set.",
                "order": 5,
                "depends_on": "PROM1-4",
            },
        ],
    },
    {
        "technology_slug": "prometheus",
        "title": "PromQL Mastery: Rates, Aggregation & Histograms",
        "slug": "prometheus-promql-mastery",
        "architecture_type": "custom",
        "description": (
            "Learn the PromQL that powers real dashboards and alerts: rate() over counters, aggregation with by/without, "
            "and histogram_quantile() for latency SLOs. Each ticket builds a query you can reuse."
        ),
        "objectives": [
            "Compute per-second rates from counters",
            "Aggregate across labels with sum by / without",
            "Derive p95 latency with histogram_quantile",
            "Write an error-ratio expression",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 2,
        "tasks": [
            {
                "jira_key": "PROMQL-1",
                "title": "Rate of a counter",
                "description": "Write a query for the per-second request rate using rate() over a 5-minute window.",
                "acceptance_criteria": "A rate() expression over a *_total counter returns per-second values.",
                "hint": "rate(http_requests_total[5m]) — always apply rate() to counters, never to gauges.",
                "order": 1,
            },
            {
                "jira_key": "PROMQL-2",
                "title": "Aggregate by label",
                "description": "Sum the request rate grouped by the 'job' label so each service has one series.",
                "acceptance_criteria": "sum by (job)(rate(...)) returns one series per job.",
                "hint": "sum by (job) (rate(http_requests_total[5m])).",
                "order": 2,
                "depends_on": "PROMQL-1",
            },
            {
                "jira_key": "PROMQL-3",
                "title": "Compute an error ratio",
                "description": "Compute the ratio of 5xx responses to total requests as a percentage.",
                "acceptance_criteria": "An expression returns the 5xx error ratio per job.",
                "hint": "sum by (job)(rate(http_requests_total{code=~\"5..\"}[5m])) / sum by (job)(rate(http_requests_total[5m])).",
                "order": 3,
                "depends_on": "PROMQL-2",
            },
            {
                "jira_key": "PROMQL-4",
                "title": "p95 latency from a histogram",
                "description": "Use histogram_quantile to derive the 95th-percentile request latency.",
                "acceptance_criteria": "histogram_quantile(0.95, ...) returns a p95 latency value.",
                "hint": "histogram_quantile(0.95, sum by (le)(rate(http_request_duration_seconds_bucket[5m]))).",
                "order": 4,
                "depends_on": "PROMQL-3",
            },
            {
                "jira_key": "PROMQL-5",
                "title": "Guard against missing data",
                "description": "Make the error-ratio expression robust when there is no traffic (avoid divide-by-zero / NaN).",
                "acceptance_criteria": "The expression returns a sane value (or no series) instead of NaN when traffic is zero.",
                "hint": "Combine with 'or vector(0)' or filter with a > 0 guard on the denominator.",
                "order": 5,
                "depends_on": "PROMQL-4",
            },
        ],
    },
    {
        "technology_slug": "prometheus",
        "title": "Recording & Alerting Rules",
        "slug": "prometheus-rules-and-alerts",
        "architecture_type": "custom",
        "description": (
            "Make queries fast and actionable: precompute expensive expressions with recording rules, then define "
            "alerting rules with for-durations, labels and annotations. Validate everything with promtool."
        ),
        "objectives": [
            "Write a recording rule for a reused expression",
            "Write an alerting rule with a for-duration",
            "Add severity labels and summary annotations",
            "Validate rules with promtool",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 3,
        "order": 3,
        "tasks": [
            {
                "jira_key": "PROMRU-1",
                "title": "Create a recording rule",
                "description": "Add a recording rule that precomputes job-level request rate as job:http_requests:rate5m.",
                "acceptance_criteria": "A recording rule produces the job:http_requests:rate5m series.",
                "hint": "In a rule group, record: job:http_requests:rate5m with the sum-by-job rate expression.",
                "order": 1,
            },
            {
                "jira_key": "PROMRU-2",
                "title": "Add an alerting rule",
                "description": "Add a HighErrorRate alert that fires when the 5xx ratio exceeds 5% for 10 minutes.",
                "acceptance_criteria": "An alert rule with expr and 'for: 10m' exists for the error ratio.",
                "hint": "alert: HighErrorRate, expr: <error-ratio> > 0.05, for: 10m.",
                "order": 2,
                "depends_on": "PROMRU-1",
            },
            {
                "jira_key": "PROMRU-3",
                "title": "Label and annotate the alert",
                "description": "Add severity=critical labels and summary/description annotations with templating.",
                "acceptance_criteria": "The alert carries a severity label and human-readable annotations.",
                "hint": "Use labels: { severity: critical } and annotations with {{ $labels.job }} / {{ $value }}.",
                "order": 3,
                "depends_on": "PROMRU-2",
            },
            {
                "jira_key": "PROMRU-4",
                "title": "Validate the rules",
                "description": "Run promtool to lint and unit-check the rule files for syntax and logic errors.",
                "acceptance_criteria": "promtool check rules reports the rule files are valid.",
                "hint": "promtool check rules rules.yml; consider promtool test rules for unit tests.",
                "order": 4,
                "depends_on": "PROMRU-3",
            },
            {
                "jira_key": "PROMRU-5",
                "title": "Load rules and confirm evaluation",
                "description": "Reference the rule files in prometheus.yml, reload, and confirm the rules evaluate.",
                "acceptance_criteria": "The /rules page lists the groups and the alert appears with a state.",
                "hint": "Add the files to rule_files in prometheus.yml, reload, then check Status → Rules.",
                "order": 5,
                "depends_on": "PROMRU-4",
            },
        ],
    },
    {
        "technology_slug": "prometheus",
        "title": "Alertmanager: Routing, Grouping & Silences",
        "slug": "prometheus-alertmanager-routing",
        "architecture_type": "custom",
        "description": (
            "Wire Prometheus to Alertmanager and shape the notification flow: define receivers, route by severity, "
            "group related alerts, add an inhibition rule, and create a silence for planned maintenance."
        ),
        "objectives": [
            "Point Prometheus at Alertmanager",
            "Define receivers and a severity-based route",
            "Group alerts and tune timing",
            "Add an inhibition rule and a silence",
        ],
        "difficulty": "advanced",
        "estimated_hours": 3,
        "order": 4,
        "tasks": [
            {
                "jira_key": "PROMAM-1",
                "title": "Connect Prometheus to Alertmanager",
                "description": "Configure the alerting.alertmanagers section so Prometheus forwards alerts to Alertmanager.",
                "acceptance_criteria": "Prometheus shows Alertmanager as a discovered, healthy endpoint.",
                "hint": "Set alerting: { alertmanagers: [{ static_configs: [{ targets: ['alertmanager:9093'] }] }] }.",
                "order": 1,
            },
            {
                "jira_key": "PROMAM-2",
                "title": "Define a receiver",
                "description": "Add a receiver (webhook/email) in alertmanager.yml to deliver notifications.",
                "acceptance_criteria": "A named receiver exists in the Alertmanager config.",
                "hint": "Under receivers, add a name and a webhook_configs or email_configs block.",
                "order": 2,
                "depends_on": "PROMAM-1",
            },
            {
                "jira_key": "PROMAM-3",
                "title": "Route by severity",
                "description": "Create a route that sends severity=critical alerts to the receiver, with a default fallback.",
                "acceptance_criteria": "The route tree matches severity=critical to the receiver and has a default.",
                "hint": "Use route.routes with match: { severity: critical } and a top-level default receiver.",
                "order": 3,
                "depends_on": "PROMAM-2",
            },
            {
                "jira_key": "PROMAM-4",
                "title": "Group and tune timing",
                "description": "Group alerts by alertname and job and set group_wait/group_interval/repeat_interval.",
                "acceptance_criteria": "Grouping and the three timing parameters are configured on the route.",
                "hint": "group_by: ['alertname','job']; set group_wait: 30s, group_interval: 5m, repeat_interval: 4h.",
                "order": 4,
                "depends_on": "PROMAM-3",
            },
            {
                "jira_key": "PROMAM-5",
                "title": "Inhibition and a maintenance silence",
                "description": "Add an inhibition rule (critical mutes warning) and create a silence for a maintenance window.",
                "acceptance_criteria": "An inhibit_rule exists and an active silence suppresses the matching alerts.",
                "hint": "Use inhibit_rules with source/target matchers; create the silence from the Alertmanager UI/API.",
                "order": 5,
                "depends_on": "PROMAM-4",
            },
        ],
    },
    {
        "technology_slug": "prometheus",
        "title": "Troubleshoot 'No Data', Down Targets & Cardinality",
        "slug": "prometheus-troubleshoot-targets",
        "architecture_type": "custom",
        "description": (
            "A Prometheus instance is misbehaving: a target is DOWN, a panel shows no data, and a label is exploding "
            "series cardinality. Diagnose each fault from /targets and the TSDB stats and bring the instance back to health."
        ),
        "objectives": [
            "Diagnose a DOWN scrape target",
            "Fix a query/metric-name mismatch causing no data",
            "Identify and reduce a high-cardinality label",
            "Confirm the instance is healthy",
        ],
        "difficulty": "advanced",
        "estimated_hours": 2,
        "order": 5,
        "tasks": [
            {
                "jira_key": "PROMTS-1",
                "title": "Diagnose the DOWN target",
                "description": "Use the /targets page to find why a target is DOWN and read the scrape error.",
                "acceptance_criteria": "You identify the root cause (wrong port, refused connection, or bad scheme) from the error.",
                "hint": "Status → Targets shows the last error per target; check the endpoint and scheme.",
                "order": 1,
            },
            {
                "jira_key": "PROMTS-2",
                "title": "Restore the target",
                "description": "Correct the scrape config (address/scheme/metrics_path) so the target returns to UP.",
                "acceptance_criteria": "After a reload, up{...} for the target is 1 and scrapes succeed.",
                "hint": "Fix the static target or metrics_path, run promtool check config, then reload.",
                "order": 2,
                "depends_on": "PROMTS-1",
            },
            {
                "jira_key": "PROMTS-3",
                "title": "Fix the no-data query",
                "description": "A query returns nothing because the metric name or label changed. Correct it to match reality.",
                "acceptance_criteria": "The corrected expression returns data for the intended metric.",
                "hint": "Use the metrics explorer / autocompletion to find the real metric name and labels.",
                "order": 3,
                "depends_on": "PROMTS-2",
            },
            {
                "jira_key": "PROMTS-4",
                "title": "Tame high cardinality",
                "description": "Identify a label causing a series explosion and drop/relabel it to reduce cardinality.",
                "acceptance_criteria": "The offending label is dropped via relabeling and series count falls.",
                "hint": "Check Status → TSDB stats for top label values; use metric_relabel_configs to drop the label.",
                "order": 4,
                "depends_on": "PROMTS-3",
            },
            {
                "jira_key": "PROMTS-5",
                "title": "Confirm a healthy instance",
                "description": "Verify all targets are UP, queries return data, and the TSDB head series count is stable.",
                "acceptance_criteria": "All targets are UP, key queries return data, and cardinality is back under control.",
                "hint": "Re-check /targets, run the fixed queries, and review TSDB stats once more.",
                "order": 5,
                "depends_on": "PROMTS-4",
            },
        ],
    },

    # ══════════════════════════════════════════════════════════════════════
    # CROSS-TECHNOLOGY CAPSTONES — WAVE 2 (CAP8–CAP19).
    # End-to-end, multi-technology "production war-story" capstones. Each is a
    # single Project bound to one primary technology + one lab_scenario (the
    # existing model), but the multi-tech story is told through a strict
    # depends_on task chain where each stage names its technology in the
    # description + acceptance_criteria — exactly like CAP1–CAP7. Every chain
    # embeds one deliberate "where real pipelines break" lesson as a hint.
    # ══════════════════════════════════════════════════════════════════════

    # ── CAP8: Black Friday Incident (SRE) ─────────────────────────────────
    {
        "technology_slug": "prometheus",
        "title": "Capstone: Black Friday Incident — Survive the Traffic Spike (SRE)",
        "slug": "capstone-black-friday-sre-incident",
        "architecture_type": "microservices",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Prometheus + Python + PostgreSQL + Kubernetes + Nginx). It is 20:00 on "
            "Black Friday and checkout latency is climbing while CPU sits idle — the classic symptom of a "
            "saturated dependency, not a saturated app. Play the on-call SRE: define SLIs/SLOs, reproduce the "
            "spike with a load test, find and fix the true constraint (database connection-pool exhaustion), "
            "scale correctly with an HPA, shed load gracefully at the edge, and write the postmortem. The "
            "lesson threaded through every stage: scale the CONSTRAINT, not the stateless replicas."
        ),
        "objectives": [
            "Define request-rate/error/latency SLIs and an SLO to measure the incident against",
            "Reproduce the failure under a realistic load test and read the signals",
            "Diagnose and fix the real constraint (DB connection-pool exhaustion), not a symptom",
            "Autoscale the right tier, shed load at the edge, and write a blameless postmortem",
        ],
        "difficulty": "advanced",
        "estimated_hours": 10,
        "order": 20,
        # ── REFERENCE STAGED WORKFLOW ─────────────────────────────────────
        # CAP8 is the reference implementation of the ProjectStage model: a real
        # staged, multi-lab, per-stage-technology workflow with artifact handoff
        # and per-stage "where pipelines break" lessons. Every OTHER capstone
        # stays flat (no stages) so this change is low-risk. Each stage names a
        # `technology_slug` and, where a real existing lab fits, a `lab_scenario`
        # slug (grep-confirmed under scenarios/); stages with no fitting lab
        # (Nginx edge shedding, postmortem) leave lab_scenario null. Tasks below
        # bind to a stage via `stage_order` and, where a lab validator can prove
        # the step, name a `validation_scenario` slug so the next ticket unlocks
        # on a PASS instead of self-attest.
        "stages": [
            {
                "order": 1,
                "title": "Define SLIs & SLO (Prometheus)",
                "technology_slug": "prometheus",
                "lab_scenario": "prom-scrape-port-down",
                "description": "Instrument checkout and record the RED signals in Prometheus, then write the SLO that judges the incident. Self-attested: no graded lab validates SLI/SLO definition, so the linked lab only practises getting an exporter target scraped.",
                "handoff_artifact": {
                    "name": "SLO definition",
                    "description": "A documented SLO (e.g. p99 < 300ms at 99.9% success) + RED queries — the yardstick every later stage is measured against.",
                },
                "breakpoint_note": "Pipelines break when teams fix by vibes: with no SLI, you can't tell a real regression from noise, and you 'fix' the wrong thing. Define the measurement before touching anything.",
            },
            {
                "order": 2,
                "title": "Reproduce the spike (Python load test)",
                "technology_slug": "python",
                "lab_scenario": "academy-python-003-operate-http-api",
                "description": "Build a Python load generator that ramps concurrency to Black-Friday levels and records latency percentiles as the system degrades.",
                "handoff_artifact": {
                    "name": "Repeatable load profile",
                    "description": "A load test that drives the service into SLO violation on demand + the baseline p50/p95/p99 histogram — reused verbatim in stage 6 to prove the fix.",
                },
                "breakpoint_note": "The classic misread: latency climbs while CPU sits idle, so someone adds app replicas. Idle CPU + rising latency = a saturated DEPENDENCY, not compute — the load test is what exposes that.",
            },
            {
                "order": 3,
                "title": "Fix the real constraint: DB connection pool (PostgreSQL)",
                "technology_slug": "postgresql",
                "lab_scenario": "pg-connection-pool",
                "description": "Correlate the spike with PostgreSQL — backends waiting, connections pinned at max_connections — and right-size/pool the connections so checkout stops starving.",
                "handoff_artifact": {
                    "name": "Bounded, pooled DB capacity",
                    "description": "A known safe max-connections figure (bounded app pool / PgBouncer) — the ceiling the HPA in stage 4 must respect.",
                },
                "breakpoint_note": "THE core lesson: adding stateless app replicas here makes it WORSE — every replica opens its own connections and the DB saturates faster. Scale the CONSTRAINT, not the stateless tier.",
            },
            {
                "order": 4,
                "title": "Autoscale the right tier (Kubernetes HPA)",
                "technology_slug": "kubernetes",
                "description": "With the DB no longer the wall, add an HPA to the stateless checkout tier that scales on the SLI within a replica ceiling the pooled DB can sustain. Self-attested: no graded HPA lab exists (the HPA labs were retired 2026-10-26 because any HorizontalPodAutoscaler manifest passed them), so neither the HPA nor the connection-pool replica ceiling is auto-graded.",
                "handoff_artifact": {
                    "name": "Capacity-safe autoscaling",
                    "description": "An HPA whose maxReplicas is capped to what the stage-3 pool can serve — safe elasticity, not a re-created outage.",
                },
                "breakpoint_note": "An unbounded HPA in front of a fixed connection pool just re-creates the outage at a higher replica count. Autoscaling is only safe AFTER the constraint is fixed and the ceiling respects it.",
            },
            {
                "order": 5,
                "title": "Shed load at the edge (Nginx)",
                "technology_slug": None,  # No nginx technology/lab exists yet — configured directly.
                "lab_scenario": None,
                "description": "Configure the Nginx edge to rate-limit, cap concurrent connections, and return fast 429/503 + Retry-After beyond safe capacity instead of letting requests pile up.",
                "handoff_artifact": {
                    "name": "Graceful overflow behavior",
                    "description": "limit_req/limit_conn zones + a friendly overflow response — a brownout envelope that keeps the served fraction inside SLO.",
                },
                "breakpoint_note": "Without a shed valve, one traffic spike past capacity turns a brownout (serve most, reject some fast) into a blackout (everyone times out). Edge load-shedding is the last line of defense.",
            },
            {
                "order": 6,
                "title": "Prove recovery under the original load (Prometheus + Python)",
                "technology_slug": "prometheus",
                "lab_scenario": None,  # No graded lab re-tests an SLO under load: self-attested.
                "description": "Re-run the exact stage-2 load profile with the pool fix, HPA, and load-shedding in place and confirm the SLO from stage 1 holds. Self-attested: no graded lab validates this stage.",
                "handoff_artifact": {
                    "name": "Green SLO under peak",
                    "description": "A before/after comparison against the stage-1 SLO proving p99 and error budget hold under the original peak — the evidence for the postmortem.",
                },
                "breakpoint_note": "Skipping the re-test under the ORIGINAL load is how 'fixes' regress silently. Green SLO under the same profile that broke it is the only proof the fix was real.",
            },
            {
                "order": 7,
                "title": "Write the blameless postmortem (SRE)",
                "technology_slug": None,  # Documentation stage — no lab.
                "lab_scenario": None,
                "description": "Document the incident: timeline, the wrong turn (adding app replicas), the true root cause (pool exhaustion), the fix, and the follow-ups that stop a repeat.",
                "handoff_artifact": {
                    "name": "Blameless postmortem",
                    "description": "Timeline + misleading symptom + true root cause + remediation + action items (pool alerts, load-test in CI) — the durable output of the whole incident.",
                },
                "breakpoint_note": "Postmortems break when they name a person instead of the trap. Name the trap so the next on-call doesn't fall in it: idle CPU + rising latency = saturated dependency, scale the constraint.",
            },
        ],
        "tasks": [
            {
                "jira_key": "CAP8-1",
                "title": "Define the SLIs and an SLO",
                "description": "Instrument the checkout service and record request-rate, error-rate, and latency (the RED signals) in Prometheus, then write one availability/latency SLO to judge the incident against (to practise getting an exporter target scraped, see the prom-scrape-port-down lab; the SLO itself is self-attested).",
                "acceptance_criteria": "Prometheus scrapes RED metrics for checkout and a documented SLO (e.g. p99 < 300ms at 99.9% success) exists as the yardstick for the incident.",
                "hint": "You cannot fix what you cannot measure. Define the SLI first — a p99-latency and success-rate query — and an error budget, before touching anything. (Prometheus SLIs.)",
                "order": 1,
                "stage_order": 1,
                # Self-attested: prom-scrape-port-down grades a repaired scrape target, not
                # RED metrics / a documented SLO, so it is not a validation hook for this ticket.
            },
            {
                "jira_key": "CAP8-2",
                "title": "Reproduce the spike with a load test",
                "description": "Write a Python load generator that ramps concurrent checkout requests to Black-Friday levels and captures latency percentiles as the system degrades.",
                "acceptance_criteria": "A Python load test drives the service into SLO violation on demand, and the latency histogram shows p99 blowing out while CPU stays low.",
                "hint": "Ramp concurrency in steps and record per-step p50/p95/p99. The tell is latency exploding while CPU is idle — the bottleneck is a dependency, not compute. (Python load testing.)",
                "order": 2,
                "depends_on": "CAP8-1",
                "stage_order": 2,
                "validation_scenario": "academy-python-003-operate-http-api",
            },
            {
                "jira_key": "CAP8-3",
                "title": "Find the real constraint: DB connection-pool exhaustion",
                "description": "Correlate the latency spike with PostgreSQL: requests are queuing on a saturated connection pool (pg_stat_activity shows waiting backends, active connections pinned at max_connections). Right-size the pool / add a pooler so checkout stops starving.",
                "acceptance_criteria": "PostgreSQL metrics prove pool exhaustion was the constraint, and after fixing the pool (bounded app pool + PgBouncer, or raised limits) p99 recovers under the same load.",
                "hint": "THE LESSON: adding stateless app replicas here makes it WORSE — every replica opens its own connections and the DB saturates faster. Scale the constraint: bound and pool the DB connections (see the database-connection-pool-budget lab). (PostgreSQL.)",
                "order": 3,
                "depends_on": "CAP8-2",
                "stage_order": 3,
                "validation_scenario": "pg-connection-pool",
            },
            {
                "jira_key": "CAP8-4",
                "title": "Autoscale the right tier with an HPA",
                "description": "Now that the DB is no longer the wall, add a Kubernetes HorizontalPodAutoscaler to the stateless checkout tier so it scales on the SLI (RPS/latency or CPU) within a replica ceiling the pooled DB can sustain.",
                "acceptance_criteria": "An HPA scales checkout up under load and back down after, and the replica ceiling is chosen so the connection pool is never re-exhausted (self-attested: no graded HPA lab exists).",
                "hint": "Cap maxReplicas to what the DB pool can serve — an unbounded HPA in front of a fixed pool just re-creates the outage at a higher replica count. Autoscaling is only safe once the constraint is fixed. (Kubernetes HPA.)",
                "order": 4,
                "depends_on": "CAP8-3",
                "stage_order": 4,
                # Self-attested: no graded HPA lab exists (the HPA labs were retired as forgeable), and
                # nothing grades the connection-pool replica ceiling the acceptance criteria require.
            },
            {
                "jira_key": "CAP8-5",
                "title": "Shed load gracefully at the edge",
                "description": "Configure the Nginx edge to protect the system beyond its safe capacity: rate-limit, cap concurrent connections, and return fast 429/503 with Retry-After instead of letting requests pile up.",
                "acceptance_criteria": "Beyond safe capacity Nginx sheds excess requests with a fast 429/503 + Retry-After, and the served fraction stays within SLO instead of the whole service collapsing.",
                "hint": "A brownout (serve most, reject some fast) beats a blackout (everyone times out). Use limit_req/limit_conn and a friendly overflow response. (Nginx — no lab slug; configure limit_req_zone and limit_conn_zone directly.)",
                "order": 5,
                "depends_on": "CAP8-4",
                "stage_order": 5,
                # No nginx lab exists — this stage self-attests (no validation_scenario).
            },
            {
                "jira_key": "CAP8-6",
                "title": "Prove recovery under the original load",
                "description": "Re-run the Black-Friday load test end to end with the pool fix, HPA, and load-shedding in place and confirm the SLO holds.",
                "acceptance_criteria": "Under the original peak load the SLO is met: p99 stays under target, error rate stays inside the budget, and no tier saturates.",
                "hint": "Re-run the exact CAP8-2 profile so the before/after is apples-to-apples. Green SLO under the same load is the proof the fix was real. (Prometheus + Python validation.)",
                "order": 6,
                "depends_on": "CAP8-5",
                "stage_order": 6,
                # Self-attested: no graded lab re-tests the SLO under the original load.
            },
            {
                "jira_key": "CAP8-7",
                "title": "Write the blameless postmortem",
                "description": "Document the incident: timeline, the wrong turn (adding app replicas), the real root cause (pool exhaustion), the fix, and the action items that stop a repeat.",
                "acceptance_criteria": "A blameless postmortem captures the timeline, the misleading symptom, the true root cause, the remediation, and concrete follow-ups (e.g. pool alerts, load-test in CI).",
                "hint": "Name the trap explicitly so the next on-call doesn't fall in it: idle CPU + rising latency = saturated dependency, scale the constraint. (SRE postmortem.)",
                "order": 7,
                "depends_on": "CAP8-6",
                "stage_order": 7,
                # Documentation stage — self-attest.
            },
        ],
    },

    # ── CAP9: Strangle the Monolith → Microservices ───────────────────────
    {
        "technology_slug": "kubernetes",
        "title": "Capstone: Strangle the Monolith — Extract a Microservice Safely",
        "slug": "capstone-strangle-monolith-microservices",
        "architecture_type": "microservices",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Nginx + Python + PostgreSQL + Kubernetes). A monolith is slowing every "
            "team down. Apply the Strangler Fig pattern: put a routing proxy in front, carve out one bounded "
            "context into its own service, split the data it owns out of the shared database, and cut traffic "
            "over on Kubernetes with zero downtime. The lesson that makes or breaks the migration: data "
            "ownership IS the service boundary — a shared table with dual writers is a corruption bug waiting "
            "to happen."
        ),
        "objectives": [
            "Insert a strangler proxy so routing can move endpoint-by-endpoint",
            "Extract one bounded context into a standalone Python service",
            "Split database ownership so exactly one service writes each table",
            "Cut over on Kubernetes with a reversible, zero-downtime switch",
        ],
        "difficulty": "advanced",
        "estimated_hours": 10,
        "order": 21,
        "tasks": [
            {
                "jira_key": "CAP9-1",
                "title": "Put a strangler proxy in front of the monolith",
                "description": "Insert an Nginx reverse proxy in front of the monolith so every request flows through a routing layer you control — the seam the migration lives in.",
                "acceptance_criteria": "All traffic reaches the monolith through Nginx, and routing rules can be added per path prefix without changing clients.",
                "hint": "The proxy is what lets you move one endpoint at a time. Route everything to the monolith first, prove no behavior changed, then start peeling. (Nginx — no lab slug; use location blocks + proxy_pass.)",
                "order": 1,
            },
            {
                "jira_key": "CAP9-2",
                "title": "Pick the bounded context and map its data",
                "description": "Choose one cohesive capability (e.g. 'shipments') and inventory every table it reads and writes and who else touches them — the true coupling.",
                "acceptance_criteria": "A documented boundary lists the endpoints and the exact tables the context owns vs. tables it only reads from other contexts.",
                "hint": "THE LESSON starts here: the boundary is defined by data ownership, not by code layout. If two contexts write the same table, that table is the boundary problem you must solve. (Domain analysis.)",
                "order": 2,
                "depends_on": "CAP9-1",
            },
            {
                "jira_key": "CAP9-3",
                "title": "Extract the service (Python)",
                "description": "Build the bounded context as a standalone Python HTTP service exposing the same contract, initially reading/writing the same database (see academy-python-003-operate-http-api).",
                "acceptance_criteria": "A standalone Python service serves the context's endpoints with parity to the monolith, verified against a shared test suite.",
                "hint": "Keep the API contract identical so the proxy can route to either implementation. Behavior parity first, data split second. (Python service extraction.)",
                "order": 3,
                "depends_on": "CAP9-2",
            },
            {
                "jira_key": "CAP9-4",
                "title": "Route the endpoints to the new service",
                "description": "Flip the strangler proxy so the extracted context's paths go to the new service while everything else still hits the monolith.",
                "acceptance_criteria": "The context's endpoints are served by the new service through the proxy; all other endpoints still hit the monolith; no client changed.",
                "hint": "Move a low-risk read endpoint first and watch metrics, then the writes. The proxy makes every cutover instantly reversible. (Nginx routing.)",
                "order": 4,
                "depends_on": "CAP9-3",
            },
            {
                "jira_key": "CAP9-5",
                "title": "Split database ownership",
                "description": "Give the new service its own PostgreSQL database/schema and migrate the tables it owns out of the shared DB so exactly one writer owns each table.",
                "acceptance_criteria": "The extracted tables live in the service's own database, the monolith no longer writes them (it calls the service's API), and a foreign-key/consistency check passes.",
                "hint": "THE TRAP: leaving both the monolith and the new service writing the same table is a dual-write — under concurrency it silently corrupts data with no error. Cut the shared write path; the monolith must go through the API. (PostgreSQL ownership split)",
                "order": 5,
                "depends_on": "CAP9-4",
            },
            {
                "jira_key": "CAP9-6",
                "title": "Deploy the service on Kubernetes",
                "description": "Package and deploy the extracted service to Kubernetes with a Deployment, Service, probes, and resource limits, and point the proxy at the cluster Service.",
                "acceptance_criteria": "The service runs on Kubernetes with readiness/liveness probes, and the proxy resolves it via its cluster Service with endpoints populated (see k8s-service-selector-typo for the Service-selector half).",
                "hint": "Match the Service selector to the pod labels or endpoints never fill and the proxy 502s. Independent deployability is the payoff of the whole exercise. (Kubernetes deploy.)",
                "order": 6,
                "depends_on": "CAP9-5",
            },
            {
                "jira_key": "CAP9-7",
                "title": "Verify no dual-write corruption and document the seam",
                "description": "Run concurrent writes across the boundary and confirm there is exactly one writer per table, then document the pattern so the next extraction is faster.",
                "acceptance_criteria": "A concurrency test shows no lost updates or divergent rows across the boundary, and a runbook records the ownership map and cutover steps.",
                "hint": "Prove the corruption class is gone, not just absent today: single-writer per table plus API-only cross-context writes. That invariant is the whole point. (Validation + docs.)",
                "order": 7,
                "depends_on": "CAP9-6",
            },
        ],
    },

    # ── CAP10: Internal Developer Platform / golden path ──────────────────
    {
        "technology_slug": "devops",
        "title": "Capstone: Internal Developer Platform — A Secure Golden Path",
        "slug": "capstone-idp-golden-path",
        "architecture_type": "cicd",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Shell + Kubernetes + Security + Prometheus). Build the paved road a "
            "product team walks to ship a service: a scaffolder that generates the repo, a CI/CD path into a "
            "per-team namespace, multi-tenant isolation with NetworkPolicy, secrets that never touch git, and "
            "observability wired in from day one. The lesson: a golden path is only golden if it is "
            "secure-by-default — if teams have to bolt on isolation and secrets themselves, they won't, and "
            "the platform becomes the vulnerability."
        ),
        "objectives": [
            "Scaffold a new service repo with a single command",
            "Give it a CI/CD path that deploys into an isolated per-team namespace",
            "Enforce tenant isolation with default-deny NetworkPolicy",
            "Deliver secrets safely and wire observability in by default",
        ],
        "difficulty": "advanced",
        "estimated_hours": 10,
        "order": 22,
        "tasks": [
            {
                "jira_key": "CAP10-1",
                "title": "Build the scaffolder",
                "description": "Write a shell scaffolder that generates a new service repo from a template: app skeleton, Dockerfile, CI config, and k8s manifests, all pre-filled from a service name (see sh-exit-status-usage).",
                "acceptance_criteria": "Running the scaffolder with a service name produces a working repo that builds and has manifests, with no manual edits required to get to CI.",
                "hint": "The template encodes every good default so teams inherit them for free. Whatever you don't put in the template, teams will skip. (Shell scaffolding.)",
                "order": 1,
            },
            {
                "jira_key": "CAP10-2",
                "title": "Wire the CI/CD path into a per-team namespace",
                "description": "Give the scaffolded service a pipeline that builds, tests, and deploys into a dedicated Kubernetes namespace for that team.",
                "acceptance_criteria": "A push runs CI and deploys the service into its own namespace; two teams' services never share a namespace (see devops-ci-pipeline-bad-image-tag for a graded CI/CD lab).",
                "hint": "One namespace per team is the unit of isolation and quota. Bake the namespace into the pipeline so it's never a manual, forgettable step. (DevOps + Kubernetes.)",
                "order": 2,
                "depends_on": "CAP10-1",
            },
            {
                "jira_key": "CAP10-3",
                "title": "Enforce tenant isolation with NetworkPolicy",
                "description": "Apply a default-deny NetworkPolicy per namespace so a team's pods can only talk to what they're explicitly allowed to — cross-tenant traffic is blocked by default.",
                "acceptance_criteria": "With default-deny in place, a pod in team A's namespace cannot reach team B's pods, and allowed intra-namespace/egress flows still work (see k8s-netpol-block-egress).",
                "hint": "THE LESSON: without a default-deny policy, every namespace is flat-network reachable from every other — 'isolation' that isn't. Make deny the default and open only what's needed. (Kubernetes multi-tenancy.)",
                "order": 3,
                "depends_on": "CAP10-2",
            },
            {
                "jira_key": "CAP10-4",
                "title": "Deliver secrets without touching git",
                "description": "Wire secret delivery into the golden path (sealed secrets / external secrets / mounted Secret from a manager) so the scaffolded service gets credentials at runtime and nothing sensitive is ever committed.",
                "acceptance_criteria": "The service receives its secrets at runtime, a repo scan finds zero plaintext secrets, and rotating a secret does not require a code change.",
                "hint": "If the paved road doesn't include secret handling, teams will paste secrets into env files and git. Secure-by-default means the platform hands them the safe way before they invent an unsafe one. (Security.)",
                "order": 4,
                "depends_on": "CAP10-3",
            },
            {
                "jira_key": "CAP10-5",
                "title": "Wire observability in by default",
                "description": "Ensure every scaffolded service ships a metrics endpoint that Prometheus auto-discovers and a starter dashboard/alert — observability the team gets for free.",
                "acceptance_criteria": "A newly scaffolded service appears in Prometheus targets automatically and exposes RED metrics with a default alert, with no per-service monitoring setup by the team.",
                "hint": "Auto-discovery via labels means teams never file a ticket to be monitored. Observability opted-out-of, not opted-in-to, is the golden-path way. (Prometheus service discovery.)",
                "order": 5,
                "depends_on": "CAP10-4",
            },
            {
                "jira_key": "CAP10-6",
                "title": "Prove the paved road end to end",
                "description": "Scaffold a brand-new service and take it from `create` to deployed, isolated, secret-fed, and monitored without hand-editing security or observability.",
                "acceptance_criteria": "A fresh service reaches production through the golden path with default-deny isolation, runtime secrets, and auto-monitoring — none added manually.",
                "hint": "The acceptance bar for a golden path is: the easy way IS the secure way. If a shortcut skips isolation or secrets, the path failed. (End-to-end validation.)",
                "order": 6,
                "depends_on": "CAP10-5",
            },
        ],
    },

    # ── CAP11: Data Pipeline with SLAs ────────────────────────────────────
    {
        "technology_slug": "data-science",
        "title": "Capstone: Data Pipeline with SLAs — Fresh AND Correct",
        "slug": "capstone-data-pipeline-slas",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Python + DevOps + PostgreSQL + Prometheus). Downstream teams depend on "
            "a daily dataset. Build the pipeline as a product with an SLA: ingest raw data, promise a "
            "freshness SLO, transform it in the warehouse, gate it on data-quality checks, and monitor "
            "freshness as an SLI you alert on. The lesson: freshness AND correctness are BOTH SLIs — a "
            "pipeline that is on time but wrong, or correct but stale, has still broken its contract."
        ),
        "objectives": [
            "Ingest raw data reliably and idempotently",
            "Define and publish a freshness SLO for the dataset",
            "Transform the data in the warehouse",
            "Gate on quality and monitor freshness as an alertable SLI",
        ],
        "difficulty": "advanced",
        "estimated_hours": 9,
        "order": 23,
        "tasks": [
            {
                "jira_key": "CAP11-1",
                "title": "Ingest the raw data (Python)",
                "description": "Write an idempotent Python ingestion job that pulls the source data and lands it in a raw table, safe to re-run without duplicating rows (see academy-python-010-integration-data-processing).",
                "acceptance_criteria": "The ingestion job lands raw data and re-running it produces no duplicates and no gaps (idempotent by natural key or load window).",
                "hint": "Idempotency is the foundation of an SLA — retries and backfills must be safe. Upsert on a key or dedupe on a load window. (Python ingestion.)",
                "order": 1,
            },
            {
                "jira_key": "CAP11-2",
                "title": "Define the freshness SLO",
                "description": "Write the dataset's contract: 'data is no more than N hours old, available by HH:MM' and record it as a measurable target the pipeline is judged against.",
                "acceptance_criteria": "A documented freshness SLO exists (max staleness + availability deadline) that downstream consumers can rely on and you can measure against.",
                "hint": "An SLA you can't measure is a promise you can't keep. Express freshness as 'now() - max(loaded_at) < N hours' so it's a query, not a vibe. (DevOps/SLO definition.)",
                "order": 2,
                "depends_on": "CAP11-1",
            },
            {
                "jira_key": "CAP11-3",
                "title": "Transform in the warehouse (PostgreSQL)",
                "description": "Build the modeled tables from raw with SQL transforms, keeping the transform re-runnable and the lineage clear.",
                "acceptance_criteria": "The transform produces the modeled tables deterministically from raw and can be re-run to reproduce the exact output.",
                "hint": "Keep transforms deterministic and idempotent so a reprocess yields identical results — that's what makes correctness testable. (PostgreSQL transforms.)",
                "order": 3,
                "depends_on": "CAP11-2",
            },
            {
                "jira_key": "CAP11-4",
                "title": "Add quality gates (Python)",
                "description": "Add data-quality checks (row counts, null/uniqueness/range assertions, referential checks) that BLOCK publication when they fail, so bad data never reaches consumers.",
                "acceptance_criteria": "Injecting a bad batch causes the quality gate to fail and the dataset is NOT published; a clean batch passes and publishes.",
                "hint": "THE LESSON, half one: on-time-but-wrong is still an outage. A quality gate must fail the run, not just log a warning — correctness is an SLI, so enforce it. (Python quality gates; academy-python-004-troubleshoot-testing patterns.)",
                "order": 4,
                "depends_on": "CAP11-3",
            },
            {
                "jira_key": "CAP11-5",
                "title": "Monitor freshness as an SLI (Prometheus)",
                "description": "Export a freshness metric (dataset age / last-successful-load timestamp) to Prometheus and alert when it breaches the SLO from CAP11-2 (see prom-alert-never-fires).",
                "acceptance_criteria": "Prometheus tracks dataset freshness and fires an alert when staleness exceeds the SLO or a load is missed, before consumers notice.",
                "hint": "THE LESSON, half two: correct-but-stale is also an outage. Alert on freshness, not just job success — a job that 'succeeds' late still broke the SLA. Monitor BOTH freshness and quality. (Prometheus SLI.)",
                "order": 5,
                "depends_on": "CAP11-4",
            },
            {
                "jira_key": "CAP11-6",
                "title": "Simulate a breach and prove the guarantees",
                "description": "Run two drills — a late/missing load and a corrupt batch — and confirm each is caught by the right guarantee (freshness alert vs. quality gate).",
                "acceptance_criteria": "A delayed load trips the freshness alert and a corrupt batch is blocked by the quality gate; a healthy run passes both and publishes on time.",
                "hint": "Two independent failure modes need two independent guarantees. If a corrupt batch trips only the freshness alert (or vice-versa), you've only covered half the contract. (Reliability drill.)",
                "order": 6,
                "depends_on": "CAP11-5",
            },
        ],
    },

    # ── CAP12: Progressive Delivery / canary + rollback ───────────────────
    {
        "technology_slug": "kubernetes",
        "title": "Capstone: Progressive Delivery — Canary with Automated Rollback",
        "slug": "capstone-progressive-delivery-canary",
        "architecture_type": "cicd",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Kubernetes + Prometheus + Nginx + DevOps). Ship risky changes safely: "
            "run two versions side by side (blue-green), emit per-version metrics so you can compare them, "
            "shift a small slice of live traffic to the new version (canary), and wire an automated rollback "
            "that triggers on an SLO breach. The lesson: a rollback is not a human paging another human at "
            "02:00 — it is an automated SLO check that yanks the canary before customers feel it."
        ),
        "objectives": [
            "Run two versions concurrently with blue-green Deployments",
            "Emit per-version metrics to compare candidate vs. stable",
            "Shift a controlled traffic slice to the canary at the edge",
            "Automate rollback as an SLO check, not a manual decision",
        ],
        "difficulty": "advanced",
        "estimated_hours": 9,
        "order": 24,
        "tasks": [
            {
                "jira_key": "CAP12-1",
                "title": "Stand up blue-green Deployments",
                "description": "Run the stable (blue) and candidate (green) versions as two Kubernetes Deployments behind version-labelled Services so both are live simultaneously (see k8s-rollout-stuck-maxunavailable for diagnosing a stuck rollout).",
                "acceptance_criteria": "Both versions run concurrently, each addressable by a version-scoped Service, with the stable version still taking all production traffic.",
                "hint": "Blue-green gives you an instant, already-warm target to shift to and back from. Label pods by version so metrics and traffic can be sliced. (Kubernetes.)",
                "order": 1,
            },
            {
                "jira_key": "CAP12-2",
                "title": "Emit per-version metrics",
                "description": "Instrument the app so Prometheus records RED metrics broken out by a version label, letting you compare candidate against stable directly.",
                "acceptance_criteria": "Prometheus shows error rate and latency split by version, so candidate-vs-stable can be compared on the same dashboard (see prom-alert-missing-by).",
                "hint": "You can only judge a canary if you can see it separately. A `version` label on the metrics is what turns 'deploy and pray' into 'deploy and measure'. (Prometheus.)",
                "order": 2,
                "depends_on": "CAP12-1",
            },
            {
                "jira_key": "CAP12-3",
                "title": "Shift a canary slice of traffic",
                "description": "Configure the Nginx edge to send a small weighted slice (e.g. 5%) of live traffic to the green version while the rest stays on blue.",
                "acceptance_criteria": "Roughly the configured percentage of live requests hit the candidate, confirmed by the per-version metrics, and the split is adjustable.",
                "hint": "Start small (1–5%). A canary limits blast radius so a bad version harms a sliver of users, not all of them. Use weighted upstreams / split_clients. (Nginx — no lab slug; use upstream weights or split_clients.)",
                "order": 3,
                "depends_on": "CAP12-2",
            },
            {
                "jira_key": "CAP12-4",
                "title": "Define the promotion/rollback SLO check",
                "description": "Write the automated decision rule: compare the canary's error/latency SLIs against stable over a window and decide promote vs. rollback.",
                "acceptance_criteria": "A codified SLO check evaluates the canary's metrics against thresholds and outputs a clear promote-or-rollback verdict.",
                "hint": "THE LESSON: rollback is an automated SLO check, not a Slack message. Encode 'if canary error rate > stable + X for N minutes → rollback' as code that runs on its own. (DevOps decision automation.)",
                "order": 4,
                "depends_on": "CAP12-3",
            },
            {
                "jira_key": "CAP12-5",
                "title": "Wire the automated rollback",
                "description": "Connect the SLO check to an automated action that shifts traffic back to blue (and halts the rollout) the moment the canary breaches — no human in the loop (see ci-deploy-health-gate-rollback).",
                "acceptance_criteria": "When the SLO check fails, traffic returns to the stable version automatically within the decision window and the rollout is marked failed.",
                "hint": "The value is in the seconds you save at 02:00. Wire the check's 'rollback' verdict directly to the Nginx weight flip / rollout abort. (DevOps automation.)",
                "order": 5,
                "depends_on": "CAP12-4",
            },
            {
                "jira_key": "CAP12-6",
                "title": "Fire-drill: canary a bad build",
                "description": "Deploy a deliberately broken green version and confirm the automated rollback pulls it before the SLO is breached for the whole fleet.",
                "acceptance_criteria": "The bad canary is detected and rolled back automatically, only the canary slice saw errors, and the stable version's SLO was never breached.",
                "hint": "Then canary a healthy build and confirm it auto-promotes. A rollback system you haven't triggered on purpose is a rollback system you don't have. (Fire drill.)",
                "order": 6,
                "depends_on": "CAP12-5",
            },
        ],
    },

    # ── CAP13: On-Call & DR Game-Day ──────────────────────────────────────
    {
        "technology_slug": "database",
        "title": "Capstone: DR Game-Day — Prove Your Backups Under Fire",
        "slug": "capstone-dr-gameday-backups",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (PostgreSQL + Linux + Networking + Nginx + DevOps). Disaster recovery is "
            "only real if you've rehearsed it. Take a verified backup, prove your RTO/RPO by actually "
            "restoring it, stand up a warm standby across the network, script the failover, then run a "
            "game-day where you kill the primary and recover on the clock. The lesson: an untested backup is "
            "not a backup — it's a hope, and hope has a nasty habit of failing exactly when you need it."
        ),
        "objectives": [
            "Take a backup and verify it can actually be restored",
            "Measure real RTO/RPO by restoring, not by assuming",
            "Bring up a warm standby reachable across the network",
            "Script the failover and rehearse it in a live game-day",
        ],
        "difficulty": "advanced",
        "estimated_hours": 9,
        "order": 25,
        "tasks": [
            {
                "jira_key": "CAP13-1",
                "title": "Take a verified backup",
                "description": "Take a PostgreSQL backup (base backup + WAL / logical dump) and immediately verify it by checksum and by test-restoring it into a scratch instance.",
                "acceptance_criteria": "A backup exists AND a test restore of it into a scratch instance comes up clean and consistent — the backup is proven, not just present.",
                "hint": "THE LESSON in one line: an unverified backup is a hope. Restore it now, in calm conditions, so you're not discovering it's corrupt during the outage. (PostgreSQL backup.)",
                "order": 1,
            },
            {
                "jira_key": "CAP13-2",
                "title": "Prove RTO and RPO by restoring on the clock",
                "description": "On a Linux host, time a full restore end to end and measure how much data you'd lose — turning RTO/RPO from aspirations into measured numbers.",
                "acceptance_criteria": "A timed restore yields a real RTO (time-to-recover) and RPO (data-loss window) that are recorded and compared against the target objectives (see lx-lvm-extend-data for the storage side).",
                "hint": "RTO/RPO on a slide are fiction until you restore and read a stopwatch. Measure them; if they miss target, that's a finding, not a failure. (Linux + DR measurement.)",
                "order": 2,
                "depends_on": "CAP13-1",
            },
            {
                "jira_key": "CAP13-3",
                "title": "Open the standby network path",
                "description": "Ensure the standby host can reach the primary's replication port across the network/firewall, and only from the standby.",
                "acceptance_criteria": "The standby opens a TCP connection to the primary's replication port, and that port is closed to everything except the standby (see net-acl-order-guest-portal).",
                "hint": "Replication that can't cross the network is a standby that will never catch up. Verify reachability before configuring replication, and scope the firewall tightly. (Networking.)",
                "order": 3,
                "depends_on": "CAP13-2",
            },
            {
                "jira_key": "CAP13-4",
                "title": "Bring up a warm standby",
                "description": "Configure streaming replication so the standby continuously tracks the primary and stays within the RPO window (see pg-replication-slot).",
                "acceptance_criteria": "The standby is streaming, replication lag stays inside the RPO target under write load, and the standby is queryable read-only.",
                "hint": "A warm standby shrinks RTO from 'restore from backup' to 'promote in seconds'. Watch lag under load — a standby that can't keep up won't meet RPO. (PostgreSQL replication.)",
                "order": 4,
                "depends_on": "CAP13-3",
            },
            {
                "jira_key": "CAP13-5",
                "title": "Script the failover behind the app endpoint",
                "description": "Promote the standby and repoint the application via the Nginx/proxy endpoint so clients follow the new primary without code changes.",
                "acceptance_criteria": "Promoting the standby and flipping the Nginx upstream reconnects the app to the new primary with a bounded, measured cutover time.",
                "hint": "Put the DB address behind a stable endpoint (proxy/DNS) so failover is one flip, not a client-by-client reconfig. Script it — don't improvise it during an incident. (Nginx endpoint + DevOps.)",
                "order": 5,
                "depends_on": "CAP13-4",
            },
            {
                "jira_key": "CAP13-6",
                "title": "Game-day: kill the primary and recover",
                "description": "Run a live game-day — deliberately kill the primary under modelled load, execute the failover, and record actual RTO/RPO against target.",
                "acceptance_criteria": "With the primary killed under load, the failover recovers service within the RTO/RPO targets and the timeline is captured against the objectives.",
                "hint": "Do it on purpose, on a calm afternoon, with the whole team watching — that's the only way to trust it on a bad night. Compare measured vs. target and file the gaps. (DevOps game-day.)",
                "order": 6,
                "depends_on": "CAP13-5",
            },
            {
                "jira_key": "CAP13-7",
                "title": "Write the DR runbook and findings",
                "description": "Document the tested procedure, the measured RTO/RPO, and every gap the game-day exposed, so the next failover is faster and calmer.",
                "acceptance_criteria": "A DR runbook records the exact failover steps, the measured objectives, and dated action items for any target that was missed.",
                "hint": "The deliverable of a game-day is a better runbook and a shorter RTO next time. Untested steps in a runbook are the same hope you started with. (DR documentation.)",
                "order": 7,
                "depends_on": "CAP13-6",
            },
        ],
    },

    # ── CAP14: Secure SDLC & Supply Chain ─────────────────────────────────
    {
        "technology_slug": "security",
        "title": "Capstone: Secure Supply Chain — Scan, Sign, and Enforce",
        "slug": "capstone-secure-sdlc-supply-chain",
        "architecture_type": "cicd",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (DevOps + Docker + Security + Kubernetes + Linux). Close the software "
            "supply chain end to end: scan dependencies and images in CI, ship a non-root minimal image, "
            "generate an SBOM and cryptographically sign the artifact, then ENFORCE at deploy time with an "
            "admission policy and lock the running workload down with a NetworkPolicy. The lesson: scanning "
            "without enforcement is security theater — a red scan that still deploys protected nobody."
        ),
        "objectives": [
            "Scan dependencies and images as a CI gate",
            "Build a non-root, minimal container image",
            "Produce an SBOM and sign the artifact",
            "Enforce provenance at admission and constrain the workload at runtime",
        ],
        "difficulty": "advanced",
        "estimated_hours": 10,
        "order": 26,
        "tasks": [
            {
                "jira_key": "CAP14-1",
                "title": "Scan as a CI gate",
                "description": "Add dependency and image vulnerability scanning to CI that FAILS the build on a critical/high finding.",
                "acceptance_criteria": "A seeded critical CVE fails the pipeline and blocks the merge/publish; a clean build passes. The gate blocks, it doesn't just warn.",
                "hint": "A scan whose findings are advisory is decoration. Make critical/high a hard fail so a vulnerable artifact cannot proceed. (DevOps + Security scanning.)",
                "order": 1,
            },
            {
                "jira_key": "CAP14-2",
                "title": "Build a non-root, minimal image",
                "description": "Author a multi-stage Dockerfile that runs as a non-root user on a minimal/distroless base with a healthcheck and pinned deps (see dock-healthcheck-unhealthy).",
                "acceptance_criteria": "The image runs as non-root (USER is not 0), is minimal (no shell/build tools in the runtime layer), and reports healthy.",
                "hint": "Every extra binary in the image is attack surface and a future CVE. Drop to distroless + non-root so the runtime has almost nothing to exploit. (Docker hardening.)",
                "order": 2,
                "depends_on": "CAP14-1",
            },
            {
                "jira_key": "CAP14-3",
                "title": "Generate an SBOM and sign the artifact",
                "description": "Produce a Software Bill of Materials for the image and cryptographically sign the image so its provenance is verifiable downstream.",
                "acceptance_criteria": "A machine-readable SBOM is attached to the image and a valid signature verifies against the signing key; tampering breaks verification.",
                "hint": "An SBOM answers 'what's inside?' and the signature answers 'did we build this and has it changed?'. You can't enforce provenance you never recorded. (Security supply chain.)",
                "order": 3,
                "depends_on": "CAP14-2",
            },
            {
                "jira_key": "CAP14-4",
                "title": "Enforce signed provenance at admission",
                "description": "Add a Kubernetes admission policy that only admits images that are signed by your key (and pass policy), rejecting unsigned or unscanned images at deploy time.",
                "acceptance_criteria": "An unsigned or policy-violating image is REJECTED by the cluster at admission; a signed, compliant image is admitted.",
                "hint": "THE LESSON: this is the step that turns scanning-theater into real security. If the cluster will run whatever you push regardless of the scan, the scan protected no one. Gate admission on the signature. (Kubernetes admission control.)",
                "order": 4,
                "depends_on": "CAP14-3",
            },
            {
                "jira_key": "CAP14-5",
                "title": "Constrain the running workload with NetworkPolicy",
                "description": "Apply a default-deny NetworkPolicy so the admitted workload can only make the connections it actually needs (see k8s-netpol-block-egress).",
                "acceptance_criteria": "The running pod's egress/ingress is default-deny with only required flows allowed; an unexpected outbound connection is blocked.",
                "hint": "Provenance stops a bad image getting in; runtime policy limits the blast radius if a good image is later compromised. Defense in depth on the Linux/network layer. (Kubernetes + Linux runtime.)",
                "order": 5,
                "depends_on": "CAP14-4",
            },
            {
                "jira_key": "CAP14-6",
                "title": "Prove the chain rejects a tampered artifact",
                "description": "Attempt to deploy an unsigned/tampered image with a known CVE and confirm the pipeline and cluster block it at every gate; then deploy the clean signed image successfully.",
                "acceptance_criteria": "The tampered artifact is stopped (CI gate and/or admission), the clean signed artifact deploys and runs constrained, and the audit trail shows why the bad one was rejected.",
                "hint": "Test the whole chain adversarially — scan → sign → admit → constrain. A gate you never tried to bypass is a gate you don't know works. (End-to-end verification.)",
                "order": 6,
                "depends_on": "CAP14-5",
            },
        ],
    },

    # ── CAP15: FinOps — Right-Size & Autoscale ────────────────────────────
    {
        "technology_slug": "kubernetes",
        "title": "Capstone: FinOps — Right-Size, Autoscale, and Attribute Cost",
        "slug": "capstone-finops-rightsize-autoscale",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Prometheus + Kubernetes + Shell + Grafana). The cluster bill is "
            "growing faster than traffic. Measure actual usage against requested resources, right-size the "
            "requests, add autoscaling so capacity follows demand, scale non-prod to zero off-hours, and "
            "attribute spend back to teams. The lesson: cost is a reliability dial, not just a finance number "
            "— over-provisioning wastes money while under-provisioning causes outages, and both are "
            "engineering decisions you make with data."
        ),
        "objectives": [
            "Measure real usage vs. requested resources",
            "Right-size requests/limits from the data",
            "Autoscale so capacity tracks demand",
            "Scale non-prod to zero and attribute cost by team",
        ],
        "difficulty": "advanced",
        "estimated_hours": 9,
        "order": 27,
        "tasks": [
            {
                "jira_key": "CAP15-1",
                "title": "Measure usage vs. requests",
                "description": "Use Prometheus to compare each workload's actual CPU/memory usage against its Kubernetes resource requests over a representative window (see prom-scrape-port-down).",
                "acceptance_criteria": "A query/report shows per-workload utilization vs. requests, surfacing the workloads requesting far more than they use.",
                "hint": "You right-size from data, never from a guess. The gap between p95 usage and requested resources is money on the floor (or a latent outage if it's negative). (Prometheus.)",
                "order": 1,
            },
            {
                "jira_key": "CAP15-2",
                "title": "Right-size requests and limits",
                "description": "Adjust requests/limits to match measured usage plus headroom, reclaiming idle capacity without starving the workload.",
                "acceptance_criteria": "Requests/limits are tuned to measured usage + headroom, schedulable density improves, and no workload is CPU-throttled or OOM-killed after the change.",
                "hint": "THE LESSON, half one: over-provisioning burns money; under-provisioning burns your SLO via throttling/OOM. Right-sizing is where cost and reliability are the same dial. (Kubernetes requests/limits.)",
                "order": 2,
                "depends_on": "CAP15-1",
            },
            {
                "jira_key": "CAP15-3",
                "title": "Autoscale so capacity tracks demand",
                "description": "Add an HPA (and/or cluster autoscaler behavior) so replicas and nodes scale with real demand instead of being statically over-provisioned for peak.",
                "acceptance_criteria": "Under variable load the workload scales up and back down, and idle capacity is released rather than paid for around the clock.",
                "hint": "Static capacity for peak means paying for peak 24/7. Autoscaling turns 'always pay for the worst case' into 'pay for what you use'. (Kubernetes autoscaling.)",
                "order": 3,
                "depends_on": "CAP15-2",
            },
            {
                "jira_key": "CAP15-4",
                "title": "Scale non-prod to zero off-hours",
                "description": "Write a scheduled shell job that scales dev/staging workloads to zero outside business hours and back up before the workday.",
                "acceptance_criteria": "Non-prod workloads are scaled to zero on a schedule overnight/weekends and restored automatically before work hours, with the saved hours quantified.",
                "hint": "Nobody uses staging at 03:00 on Sunday, yet most teams pay for it. A cron that parks non-prod is often the single biggest, safest cost win. (Shell automation + cron.)",
                "order": 4,
                "depends_on": "CAP15-3",
            },
            {
                "jira_key": "CAP15-5",
                "title": "Attribute cost by team in Grafana",
                "description": "Build a Grafana dashboard that breaks cost/usage down by team or namespace label so spend is visible to the people who create it (see graf-chained-variables).",
                "acceptance_criteria": "A Grafana dashboard shows cost/usage attributed by team/namespace, and each team can see its own spend trend.",
                "hint": "THE LESSON, half two: unattributed cost is nobody's problem and everybody's bill. Showback/chargeback by team turns cost into a signal engineers actually act on. (Grafana.)",
                "order": 5,
                "depends_on": "CAP15-4",
            },
            {
                "jira_key": "CAP15-6",
                "title": "Quantify the savings and set guardrails",
                "description": "Compare before/after cost and set guardrails (request/limit ranges, autoscaling bounds, off-hours schedule) so the savings don't erode and reliability stays intact.",
                "acceptance_criteria": "A before/after comparison shows the cost reduction, SLOs still hold, and guardrails are in place to keep requests right-sized going forward.",
                "hint": "Prove the dial moved the right way: lower cost AND intact SLO. Then codify the guardrails so the next deploy can't silently re-inflate the bill. (FinOps close-out.)",
                "order": 6,
                "depends_on": "CAP15-5",
            },
        ],
    },

    # ── CAP16: Zero-Downtime Schema Migration ─────────────────────────────
    {
        "technology_slug": "postgresql",
        "title": "Capstone: Zero-Downtime Schema Migration — Expand, Migrate, Contract",
        "slug": "capstone-zero-downtime-schema-migration",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Python + PostgreSQL + Shell). You must change a hot table's schema with "
            "the app fully live. Walk the expand-migrate-contract pattern: baseline the current behavior, add "
            "the new column additively, dual-write to old and new, backfill history, cut reads over behind a "
            "flag, then contract by dropping the old column. The lesson: never rename/drop in one shot — "
            "expand-migrate-contract keeps old and new code working simultaneously so no deploy ordering can "
            "take you down."
        ),
        "objectives": [
            "Baseline the current schema and behavior",
            "Add the new shape additively (expand) without breaking old code",
            "Dual-write and backfill so old and new agree",
            "Cut reads over behind a flag, then contract safely",
        ],
        "difficulty": "advanced",
        "estimated_hours": 9,
        "order": 28,
        "tasks": [
            {
                "jira_key": "CAP16-1",
                "title": "Baseline the current behavior (Python)",
                "description": "Capture the current schema and write tests/fixtures that pin the app's existing read/write behavior against the table (see academy-python-004-troubleshoot-testing).",
                "acceptance_criteria": "A baseline test suite passes against the current schema and will catch any behavior regression during the migration.",
                "hint": "You need a green baseline to know each migration step changed nothing observable. Pin behavior first; migrate second. (Python baseline.)",
                "order": 1,
            },
            {
                "jira_key": "CAP16-2",
                "title": "Expand: add the new shape additively",
                "description": "Apply an ADDITIVE DDL change — add the new column (nullable / with default) alongside the old one, without renaming or dropping anything (see pg-lock-wait for online/index concerns).",
                "acceptance_criteria": "The new column exists, the old column is untouched, and the currently-deployed app keeps working unchanged against the expanded schema.",
                "hint": "THE LESSON: additive-only DDL means old code and new code both run against the same schema — so no deploy order can break. A rename in one shot has no such safe window. Avoid table-rewriting/locking DDL on the hot table. (PostgreSQL expand.)",
                "order": 2,
                "depends_on": "CAP16-1",
            },
            {
                "jira_key": "CAP16-3",
                "title": "Dual-write to old and new (Python)",
                "description": "Update the app to write BOTH the old and new columns on every write, keeping them consistent for all new rows.",
                "acceptance_criteria": "Every new write populates both old and new columns consistently, verified by a check that old and new agree for rows written after the change.",
                "hint": "Dual-write keeps the two representations in sync going forward while you backfill the past. Old readers still see the old column; new readers can start trusting the new one. (Python dual-write.)",
                "order": 3,
                "depends_on": "CAP16-2",
            },
            {
                "jira_key": "CAP16-4",
                "title": "Backfill history (Shell)",
                "description": "Run a batched, resumable shell/SQL backfill that fills the new column for pre-existing rows without long locks or replication lag spikes (see sh-pipefail-strict).",
                "acceptance_criteria": "All historical rows have the new column populated, the backfill ran in bounded batches without blocking writers, and old==new for every row.",
                "hint": "Backfill in small committed batches with a sleep — a single UPDATE over a hot table locks it and spikes replication lag. Make it resumable so a restart doesn't redo work. (Shell/SQL backfill.)",
                "order": 4,
                "depends_on": "CAP16-3",
            },
            {
                "jira_key": "CAP16-5",
                "title": "Cut reads over behind a flag (Python)",
                "description": "Flip reads to the new column behind a feature flag, so you can switch back instantly if anything looks wrong.",
                "acceptance_criteria": "With the flag on, reads use the new column and the baseline tests still pass; flipping the flag off instantly restores reads from the old column.",
                "hint": "The flag makes the riskiest step reversible in one toggle. Watch metrics after the flip; only proceed to contract once new-reads are proven in production. (Python flag-gated read cutover.)",
                "order": 5,
                "depends_on": "CAP16-4",
            },
            {
                "jira_key": "CAP16-6",
                "title": "Contract: drop the old column",
                "description": "After all code reads the new column and the flag is fully rolled out, stop dual-writing and drop the old column in a final contract migration.",
                "acceptance_criteria": "No code references the old column, dual-write is removed, the old column is dropped, and the baseline suite passes against the final schema.",
                "hint": "Contract only after the old column is provably unused — check code and query stats. Expand-migrate-contract done: the schema changed under a fully-live app with zero downtime. (PostgreSQL contract.)",
                "order": 6,
                "depends_on": "CAP16-5",
            },
        ],
    },

    # ── CAP17: Multi-Region Active/Passive ────────────────────────────────
    {
        "technology_slug": "networking",
        "title": "Capstone: Multi-Region Active/Passive — Fail Over Without Split-Brain",
        "slug": "capstone-multi-region-active-passive",
        "architecture_type": "custom",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Linux + PostgreSQL + Wireshark + Nginx + Database). Survive a whole "
            "region going dark. Stand up two regions, replicate the database across the WAN, understand the "
            "latency you're fighting, add DNS-based failover to the passive region, and — the part everyone "
            "gets wrong — fence the writer so only ONE region can accept writes at a time. The lesson: enforce "
            "single-writer fencing, because a naive active/passive failover that lets both regions write "
            "during a partition gives you split-brain and irreconcilable data."
        ),
        "objectives": [
            "Stand up two regions and connect them",
            "Replicate the database across the WAN and measure latency",
            "Add DNS failover to the passive region",
            "Fence the writer so split-brain is impossible",
        ],
        "difficulty": "advanced",
        "estimated_hours": 10,
        "order": 29,
        "tasks": [
            {
                "jira_key": "CAP17-1",
                "title": "Stand up two regions",
                "description": "Provision an active and a passive region on Linux hosts with routing between them, so you have two independent failure domains (see lx-unit-bad-execstart for the service layer, net-subnet-mask-gateway for connectivity).",
                "acceptance_criteria": "Two regions exist with the app service running in each and routing established between them.",
                "hint": "Two regions must be genuinely independent failure domains, then explicitly connected — that separation is the whole point of multi-region. (Linux + Networking.)",
                "order": 1,
            },
            {
                "jira_key": "CAP17-2",
                "title": "Replicate the database across the WAN",
                "description": "Configure asynchronous PostgreSQL replication from the active region's primary to the passive region's standby (see pg-replication-slot).",
                "acceptance_criteria": "The passive region's standby streams from the active primary and stays within an acceptable lag window across the WAN link.",
                "hint": "Cross-region replication is usually async — the speed of light guarantees lag. That lag is exactly the data you may lose on failover, so measure it. (PostgreSQL WAN replication.)",
                "order": 2,
                "depends_on": "CAP17-1",
            },
            {
                "jira_key": "CAP17-3",
                "title": "Understand the WAN latency (Wireshark)",
                "description": "Capture and analyze the cross-region replication traffic to quantify round-trip latency and how it bounds replication lag and failover RPO (see academy-wireshark-based scenarios).",
                "acceptance_criteria": "A packet capture quantifies the WAN round-trip time and shows how it drives replication lag, giving a data-backed RPO estimate.",
                "hint": "WAN latency is a hard floor on how fresh the passive copy can be — you can't out-engineer physics, only design around it. Read it off the wire, don't assume it. (Wireshark WAN analysis.)",
                "order": 3,
                "depends_on": "CAP17-2",
            },
            {
                "jira_key": "CAP17-4",
                "title": "Add DNS failover to the passive region",
                "description": "Put the app behind a DNS/endpoint layer (fronted by Nginx) with health checks so client traffic redirects to the passive region when the active one is unreachable.",
                "acceptance_criteria": "Killing the active region causes DNS/health-checked routing to send client traffic to the passive region within the TTL/failover window.",
                "hint": "DNS failover moves the traffic; it does NOT decide who owns writes. Mind the TTL — a long TTL means clients keep hitting the dead region. (Nginx + DNS failover.)",
                "order": 4,
                "depends_on": "CAP17-3",
            },
            {
                "jira_key": "CAP17-5",
                "title": "Fence the single writer",
                "description": "Add a fencing mechanism (leader lease / quorum / STONITH-style guard) so that at most ONE region can be promoted to writer — the passive region refuses writes until it provably owns the lease.",
                "acceptance_criteria": "Under a modelled partition, only one region ever accepts writes; the other refuses promotion, and there is no window where both are writable.",
                "hint": "THE LESSON: DNS failover + async replication with no fencing = split-brain. During a partition both sides think they're primary, both accept writes, and the data can never be reconciled. Fence writes to a single owner. (Database fencing / single-writer.)",
                "order": 5,
                "depends_on": "CAP17-4",
            },
            {
                "jira_key": "CAP17-6",
                "title": "Game-day: partition and fail over cleanly",
                "description": "Simulate a region outage and a network partition, execute the failover, and confirm no split-brain occurred and RPO matched the WAN-latency estimate.",
                "acceptance_criteria": "The failover promotes exactly one writer, traffic follows via DNS, no split-brain writes occurred, and the observed data-loss window matches the measured RPO.",
                "hint": "Test the partition explicitly, not just a clean shutdown — clean failover is easy; the partition is where split-brain hides. One writer, always. (Multi-region game-day.)",
                "order": 6,
                "depends_on": "CAP17-5",
            },
        ],
    },

    # ── CAP18: Junior's First PR to Prod / feature flag (BEGINNER) ────────
    {
        "technology_slug": "nodejs",
        "title": "Capstone: Your First PR to Prod — Ship a Feature Behind a Flag",
        "slug": "capstone-first-pr-to-prod-feature-flag",
        "architecture_type": "cicd",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE — BEGINNER ON-RAMP (Node.js + JavaScript + DevOps + Docker). Your first "
            "change all the way to production, the safe way the pros do it. Run the app locally, add a small "
            "feature behind an off-by-default flag, test it, open a PR that passes CI, deploy to staging, roll "
            "it out gradually in prod, and finally remove the flag. The lesson every senior engineer learns "
            "the hard way: a feature flag has a lifecycle — a flag you never remove becomes flag debt that "
            "rots the codebase."
        ),
        "objectives": [
            "Run the app locally and make a change",
            "Add a feature behind an off-by-default flag and test it",
            "Open a PR that passes CI and deploy to staging",
            "Roll out gradually in prod, then retire the flag",
        ],
        "difficulty": "beginner",
        "estimated_hours": 7,
        "order": 30,
        "tasks": [
            {
                "jira_key": "CAP18-1",
                "title": "Run the app locally (Node.js)",
                "description": "Clone, install dependencies, and run the Node.js app locally so you can see it working before you change anything (see academy-nodejs-001-learn-express).",
                "acceptance_criteria": "The app starts locally and its endpoints respond, giving you a known-good baseline to build on.",
                "hint": "Always get the app running unchanged first — then any breakage you see later is clearly from your change, not the setup. (Node.js local dev.)",
                "order": 1,
            },
            {
                "jira_key": "CAP18-2",
                "title": "Add the feature behind an off-by-default flag (Node.js)",
                "description": "Implement the new feature gated by a feature flag that defaults to OFF, so merging the code changes nothing in production until you decide.",
                "acceptance_criteria": "With the flag OFF the app behaves exactly as before; with the flag ON the new feature appears. Default is OFF.",
                "hint": "Off-by-default decouples 'merge the code' from 'turn on the feature'. That's what lets you ship incomplete/risky work safely to main. (Node.js feature flag.)",
                "order": 2,
                "depends_on": "CAP18-1",
            },
            {
                "jira_key": "CAP18-3",
                "title": "Test both flag states (JavaScript)",
                "description": "Write automated tests covering the feature both OFF (unchanged behavior) and ON (new behavior) (see academy-javascript-007-automation-testing).",
                "acceptance_criteria": "Tests pass for both flag states, proving the OFF path is a true no-op and the ON path works.",
                "hint": "Test BOTH states or you don't actually know the flag is safe. The OFF path is the one that ships to everyone first, so prove it changed nothing. (JavaScript testing.)",
                "order": 3,
                "depends_on": "CAP18-2",
            },
            {
                "jira_key": "CAP18-4",
                "title": "Open a PR that passes CI (DevOps)",
                "description": "Push a branch, open a pull request, and get CI green (lint + tests + build) before requesting review (see ci-required-check-blocks-merge for a graded CI lab).",
                "acceptance_criteria": "A PR exists with CI passing (lint, tests, build all green) and a clear description of the change and the flag.",
                "hint": "Green CI is the ticket to review — reviewers judge intent, machines judge correctness. Describe the flag and its default in the PR so reviewers know it's safe to merge. (DevOps/CI.)",
                "order": 4,
                "depends_on": "CAP18-3",
            },
            {
                "jira_key": "CAP18-5",
                "title": "Deploy to staging (Docker)",
                "description": "Build the app image and deploy it to staging, then flip the flag ON in staging to validate the feature in a prod-like environment (see dock-build-fails-dockerignore).",
                "acceptance_criteria": "The image deploys to staging and, with the flag ON there, the feature works end to end in a prod-like environment.",
                "hint": "Staging is where you turn the flag on FIRST — same artifact as prod, real integrations, no customers. Validate here before touching production. (Docker + staging.)",
                "order": 5,
                "depends_on": "CAP18-4",
            },
            {
                "jira_key": "CAP18-6",
                "title": "Roll out gradually in production (DevOps)",
                "description": "In prod, enable the flag for a small percentage of users first, watch for errors, then ramp to 100%.",
                "acceptance_criteria": "The flag is enabled for a small cohort, metrics/errors are checked, and it's ramped to 100% only after the small cohort looks healthy.",
                "hint": "Gradual rollout limits blast radius: if it's broken, a few users hit it, not everyone. Watch error rates at each step before ramping. (DevOps progressive rollout.)",
                "order": 6,
                "depends_on": "CAP18-5",
            },
            {
                "jira_key": "CAP18-7",
                "title": "Retire the flag (Node.js)",
                "description": "Once the feature is at 100% and stable, remove the flag and its dead OFF-path code, and close the loop.",
                "acceptance_criteria": "The flag and its now-dead conditional branches are deleted, the feature is unconditional, and tests still pass.",
                "hint": "THE LESSON: a flag has a lifecycle that ENDS. Leaving stale flags around is flag debt — every unremoved flag doubles a code path forever and eventually causes a 'we forgot which state prod is in' incident. Remove it. (Node.js flag cleanup.)",
                "order": 7,
                "depends_on": "CAP18-6",
            },
        ],
    },

    # ── CAP19: ML Platform — Train / Serve / Monitor Drift ────────────────
    {
        "technology_slug": "ai-ml",
        "title": "Capstone: ML Platform — Train, Serve, and Catch Drift",
        "slug": "capstone-ml-platform-train-serve-drift",
        "architecture_type": "microservices",
        "description": (
            "CROSS-TECHNOLOGY CAPSTONE (Python/scikit-learn + Shell + Docker + Kubernetes + Prometheus + "
            "DevOps). Take a model from a notebook to a monitored production service — fully offline with "
            "scikit-learn/spaCy, no external API. Train a model, version the model AND its training data, "
            "package it, deploy it, detect input/prediction DRIFT, and retrain behind a canary. The lesson "
            "that separates ML ops from web ops: monitor the DATA, not just uptime — a model can be 100% "
            "'up' and returning fast responses while quietly becoming wrong as the world shifts under it."
        ),
        "objectives": [
            "Train a model reproducibly offline",
            "Version both the model and its training data",
            "Package and deploy the model as a service",
            "Detect data/prediction drift and retrain safely behind a canary",
        ],
        "difficulty": "advanced",
        "estimated_hours": 10,
        "order": 31,
        "tasks": [
            {
                "jira_key": "CAP19-1",
                "title": "Train the model (Python/scikit-learn)",
                "description": "Train a model offline with scikit-learn/spaCy on a fixed dataset, recording the metrics and the exact code/params used (see ml-nan-loss).",
                "acceptance_criteria": "A trained model artifact exists with recorded evaluation metrics, produced reproducibly from a pinned dataset and seed — no external API calls.",
                "hint": "Reproducibility starts at training: pin the seed, the data, and the params so the same inputs always yield the same model. Everything offline. (scikit-learn/spaCy training.)",
                "order": 1,
            },
            {
                "jira_key": "CAP19-2",
                "title": "Version the model AND the data (Shell)",
                "description": "Write a shell workflow that versions the model artifact together with a hash/snapshot of the training data and the metrics, so any prediction is traceable to a (data, model) pair.",
                "acceptance_criteria": "Each model version is stored with the hash of its training data and its metrics, and you can recover exactly which data produced any given model.",
                "hint": "In ML, the DATA is half the artifact. Versioning the model without the data means you can never explain or reproduce a prediction later. Hash and store both. (Shell versioning.)",
                "order": 2,
                "depends_on": "CAP19-1",
            },
            {
                "jira_key": "CAP19-3",
                "title": "Package the model (Docker)",
                "description": "Wrap the model in a Python inference service and build a Docker image that loads a specific model version and serves predictions (see dock-build-fails-dockerignore).",
                "acceptance_criteria": "A Docker image serves predictions from a pinned model version via an HTTP endpoint and reports healthy, fully offline.",
                "hint": "The image should reference an explicit model version, never 'latest' — you must know which model is answering. Multi-stage, non-root, healthcheck. (Docker packaging.)",
                "order": 3,
                "depends_on": "CAP19-2",
            },
            {
                "jira_key": "CAP19-4",
                "title": "Deploy the model service (Kubernetes)",
                "description": "Deploy the inference service to Kubernetes with a Deployment, Service, probes, and resource limits (see k8s-rollout-stuck-maxunavailable for diagnosing a stuck rollout).",
                "acceptance_criteria": "The model service runs on Kubernetes with readiness/liveness probes and limits, and serves predictions through its Service.",
                "hint": "Model services are just services — but the readiness probe should confirm the MODEL loaded, not just that the process started. (Kubernetes deploy.)",
                "order": 4,
                "depends_on": "CAP19-3",
            },
            {
                "jira_key": "CAP19-5",
                "title": "Detect data and prediction drift (Prometheus)",
                "description": "Instrument the service to emit feature-distribution and prediction-distribution statistics, and alert in Prometheus when they drift from the training baseline (see prom-alert-never-fires and ml-drift-psi).",
                "acceptance_criteria": "Prometheus tracks input/prediction distributions vs. the training baseline and fires a drift alert when they diverge — even while latency and uptime stay green.",
                "hint": "THE LESSON: monitor the DATA, not just uptime. A model with perfect latency and 100% uptime can be silently wrong because the incoming data no longer looks like the training data. Uptime dashboards will never catch that; distribution monitoring will. (Prometheus drift monitoring.)",
                "order": 5,
                "depends_on": "CAP19-4",
            },
            {
                "jira_key": "CAP19-6",
                "title": "Retrain and roll out behind a canary (DevOps)",
                "description": "When drift fires, retrain on fresh data (producing a new versioned (data, model) pair) and roll the new model out behind a canary, comparing it against the incumbent before full promotion (see ci-deploy-health-gate-rollback).",
                "acceptance_criteria": "A drift alert triggers retraining to a new versioned model, which is canaried against the current model and only promoted if it wins on the eval metrics; otherwise it's rolled back.",
                "hint": "Never blind-promote a retrained model — a fresh model can be worse. Canary it against the incumbent on real traffic and let the metrics decide, exactly like a code rollout. (DevOps + ML canary.)",
                "order": 6,
                "depends_on": "CAP19-5",
            },
        ],
    },

    # ══════════════════════════════════════════════════════════════════════
    # ZERO-TO-HERO TRACKS for the four in-demand technologies that shipped
    # scenario tracks but no guided projects yet: DevSecOps Supply Chain,
    # GitOps, OpenTelemetry, and Service Mesh. Five guided projects each so
    # every active, learner-facing technology honours the ">=5 projects"
    # guarantee. Each references the technology's real hands-on scenario slugs.
    # ══════════════════════════════════════════════════════════════════════

    # ── DevSecOps Supply Chain (devsecops-supplychain) ────────────────────
    {
        "technology_slug": "devsecops-supplychain",
        "title": "Fix a Critical CVE Before It Ships",
        "slug": "devsecops-fix-critical-cve",
        "architecture_type": "cicd",
        "description": (
            "A Trivy scan just failed the pipeline on a critical CVE in a base image. Triage it, remediate at "
            "the right layer, and make the scan a real gate — so vulnerable images never reach the registry."
        ),
        "objectives": [
            "Read a scanner report and locate the vulnerable component",
            "Remediate at the correct layer (base image / dependency)",
            "Turn the scan into a build-blocking gate",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 40,
        "tasks": [
            {
                "jira_key": "DSEC1-1",
                "title": "Reproduce the failing scan",
                "description": "Run the image vulnerability scan and read the report to find the critical CVE and the exact component/version that introduced it (see the dso-base-image-cve-triage-upgrade lab).",
                "acceptance_criteria": "The scan reproduces the critical finding and you can name the vulnerable package and the layer it came from.",
                "hint": "Scanners point at a package AND a fixed-in version. Note both — that's your remediation target. (DevSecOps scanning.)",
                "order": 1,
            },
            {
                "jira_key": "DSEC1-2",
                "title": "Trace it to the right layer",
                "description": "Determine whether the CVE comes from the base image or an app dependency, since that decides how you fix it.",
                "acceptance_criteria": "The vulnerable component is attributed to either the base image or an application dependency with evidence.",
                "hint": "A CVE in the base image is fixed by bumping/rebasing the image; one in app deps is fixed in your manifest/lockfile. Fix at the wrong layer and it comes back. (Layer analysis.)",
                "order": 2,
                "depends_on": "DSEC1-1",
            },
            {
                "jira_key": "DSEC1-3",
                "title": "Remediate the vulnerability",
                "description": "Bump the base image or dependency to a fixed version and rebuild.",
                "acceptance_criteria": "A rebuilt image no longer reports the critical CVE on re-scan.",
                "hint": "Prefer the minimal bump that clears the CVE; re-scan to confirm you didn't just move the problem. (Remediation.)",
                "order": 3,
                "depends_on": "DSEC1-2",
            },
            {
                "jira_key": "DSEC1-4",
                "title": "Make the scan a blocking gate",
                "description": "Configure CI so a critical/high finding FAILS the build rather than warning.",
                "acceptance_criteria": "Re-introducing a critical CVE fails the pipeline; the clean image passes and is allowed to publish.",
                "hint": "Advisory scans get ignored. Set the severity threshold to fail the job so the gate has teeth. (CI gate.)",
                "order": 4,
                "depends_on": "DSEC1-3",
            },
            {
                "jira_key": "DSEC1-5",
                "title": "Document the remediation policy",
                "description": "Write the team's policy: severity thresholds, allowed exceptions, and re-scan cadence.",
                "acceptance_criteria": "A short policy records the fail thresholds, the exception process, and how often images are re-scanned.",
                "hint": "A policy turns one fix into a repeatable standard the whole team follows. (Policy.)",
                "order": 5,
                "depends_on": "DSEC1-4",
            },
        ],
    },
    {
        "technology_slug": "devsecops-supplychain",
        "title": "Sign and Verify Images with Cosign",
        "slug": "devsecops-cosign-sign-verify",
        "architecture_type": "cicd",
        "description": (
            "Unsigned images can be swapped or tampered between build and deploy. Establish signing with Cosign "
            "and verification at admission so only images you built and signed can run."
        ),
        "objectives": [
            "Generate signing keys and sign an image",
            "Verify signatures and reject unsigned images",
            "Enforce signature verification at deploy time",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 41,
        "tasks": [
            {
                "jira_key": "DSEC2-1",
                "title": "Reproduce the unsigned-image gap",
                "description": "Show that an unsigned image is currently accepted, establishing the risk (see the dso-signed-image-admission-policy lab).",
                "acceptance_criteria": "An unsigned image is demonstrably accepted today, documenting the tampering window.",
                "hint": "Without verification, nothing proves the running image is the one you built. Show the gap first. (Threat framing.)",
                "order": 1,
            },
            {
                "jira_key": "DSEC2-2",
                "title": "Generate keys and sign the image",
                "description": "Create a signing key pair and sign the built image with Cosign.",
                "acceptance_criteria": "The image has a valid Cosign signature attached in the registry.",
                "hint": "Keep the private key in a secret store, never in the repo. The signature is your provenance proof. (Cosign signing.)",
                "order": 2,
                "depends_on": "DSEC2-1",
            },
            {
                "jira_key": "DSEC2-3",
                "title": "Verify signatures",
                "description": "Verify the signature with the public key and confirm a tampered/unsigned image fails verification.",
                "acceptance_criteria": "The signed image verifies; an unsigned or altered image fails verification.",
                "hint": "Tampering must break verification — that's the whole guarantee. Test both the pass and fail paths. (Verification.)",
                "order": 3,
                "depends_on": "DSEC2-2",
            },
            {
                "jira_key": "DSEC2-4",
                "title": "Enforce verification at deploy",
                "description": "Gate deployment on signature verification so unsigned images cannot be admitted.",
                "acceptance_criteria": "An unsigned image is rejected at deploy time; a signed one is admitted.",
                "hint": "Signing without enforcement protects no one. Wire verification into admission/deploy. (Enforcement.)",
                "order": 4,
                "depends_on": "DSEC2-3",
            },
            {
                "jira_key": "DSEC2-5",
                "title": "Rotate the signing key safely",
                "description": "Practise rotating the signing key without breaking verification of already-deployed images.",
                "acceptance_criteria": "A key rotation completes and both old- and new-signed images verify during the transition.",
                "hint": "Trust the new key before retiring the old one, or you'll block your own fleet. (Key rotation.)",
                "order": 5,
                "depends_on": "DSEC2-4",
            },
        ],
    },
    {
        "technology_slug": "devsecops-supplychain",
        "title": "Generate and Enforce an SBOM",
        "slug": "devsecops-sbom-generate-enforce",
        "architecture_type": "cicd",
        "description": (
            "You can't secure what you can't inventory. Generate a Software Bill of Materials for every build "
            "and make it a required, queryable artifact so a new CVE can be answered with 'are we affected?' "
            "in minutes."
        ),
        "objectives": [
            "Generate an SBOM for the image",
            "Attach it to the artifact and require it in CI",
            "Query the SBOM to answer an exposure question",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 42,
        "tasks": [
            {
                "jira_key": "DSEC3-1",
                "title": "Reproduce the missing-SBOM gap",
                "description": "Show that the current build ships no SBOM, so exposure questions can't be answered (see the dso-sbom-generate-attach-gate lab).",
                "acceptance_criteria": "It's demonstrated that no SBOM exists for the current artifact.",
                "hint": "Without an SBOM, 'are we affected by CVE-X?' takes days. Establish the gap. (Framing.)",
                "order": 1,
            },
            {
                "jira_key": "DSEC3-2",
                "title": "Generate the SBOM",
                "description": "Produce a machine-readable SBOM (SPDX/CycloneDX) listing every component and version in the image.",
                "acceptance_criteria": "A valid SBOM is generated enumerating the image's components and versions.",
                "hint": "SPDX/CycloneDX are the standard formats — pick one your tooling reads. (SBOM generation.)",
                "order": 2,
                "depends_on": "DSEC3-1",
            },
            {
                "jira_key": "DSEC3-3",
                "title": "Attach and require the SBOM in CI",
                "description": "Attach the SBOM to the artifact and fail the build if it is missing.",
                "acceptance_criteria": "The SBOM travels with the artifact and a build lacking one fails.",
                "hint": "An SBOM that isn't required is an SBOM that silently stops being produced. Gate on it. (CI requirement.)",
                "order": 3,
                "depends_on": "DSEC3-2",
            },
            {
                "jira_key": "DSEC3-4",
                "title": "Answer an exposure question from the SBOM",
                "description": "Given a newly-disclosed CVE in some package, query the SBOMs to determine which artifacts are affected.",
                "acceptance_criteria": "A query against the SBOM correctly identifies whether/which artifacts contain the vulnerable component.",
                "hint": "This is the payoff: minutes, not days, to scope a new CVE. (SBOM query.)",
                "order": 4,
                "depends_on": "DSEC3-3",
            },
            {
                "jira_key": "DSEC3-5",
                "title": "Store SBOMs for historical lookup",
                "description": "Persist SBOMs so you can answer exposure questions for images built weeks ago.",
                "acceptance_criteria": "SBOMs for past builds are retrievable and queryable, not just the latest one.",
                "hint": "The CVE you care about tomorrow affects images you built yesterday. Keep the history. (Retention.)",
                "order": 5,
                "depends_on": "DSEC3-4",
            },
        ],
    },
    {
        "technology_slug": "devsecops-supplychain",
        "title": "Close the Provenance Gap with SLSA",
        "slug": "devsecops-slsa-provenance",
        "architecture_type": "cicd",
        "description": (
            "Prove where your artifacts came from. Establish SLSA-style build provenance so every artifact "
            "carries verifiable, tamper-evident evidence of how it was built — and enforce it on the way in."
        ),
        "objectives": [
            "Identify the provenance gap in the build",
            "Emit signed build provenance",
            "Verify and enforce provenance before deploy",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 43,
        "tasks": [
            {
                "jira_key": "DSEC4-1",
                "title": "Find the provenance gap",
                "description": "Show that artifacts currently carry no verifiable record of how/where they were built (see the dso-provenance-slsa-build-verify lab).",
                "acceptance_criteria": "It's demonstrated that no build provenance accompanies the artifact.",
                "hint": "Provenance answers 'was this built by our pipeline, unmodified?'. Establish that today you can't answer it. (Framing.)",
                "order": 1,
            },
            {
                "jira_key": "DSEC4-2",
                "title": "Emit build provenance",
                "description": "Have the pipeline emit provenance attestation (builder identity, source, materials) for each artifact.",
                "acceptance_criteria": "Each build produces a provenance attestation recording the builder, source commit, and inputs.",
                "hint": "The provenance must be generated by the build system, not hand-written, or it proves nothing. (Provenance emission.)",
                "order": 2,
                "depends_on": "DSEC4-1",
            },
            {
                "jira_key": "DSEC4-3",
                "title": "Sign the provenance",
                "description": "Sign the attestation so it is tamper-evident and bound to the artifact.",
                "acceptance_criteria": "The provenance is signed and altering it or the artifact breaks verification.",
                "hint": "Unsigned provenance is just a claim. Signing makes it evidence. (Signing.)",
                "order": 3,
                "depends_on": "DSEC4-2",
            },
            {
                "jira_key": "DSEC4-4",
                "title": "Verify and enforce provenance at admission",
                "description": "Reject artifacts at deploy time unless they carry valid provenance from the trusted builder.",
                "acceptance_criteria": "An artifact without valid provenance is rejected; a compliant one is admitted.",
                "hint": "Enforcement is where SLSA stops being paperwork. Gate admission on it. (Enforcement.)",
                "order": 4,
                "depends_on": "DSEC4-3",
            },
            {
                "jira_key": "DSEC4-5",
                "title": "Attempt a tampered-artifact deploy",
                "description": "Try to deploy an artifact whose provenance doesn't match and confirm it's blocked.",
                "acceptance_criteria": "The mismatched/tampered artifact is blocked and the reason is auditable.",
                "hint": "Test adversarially — a gate you never tried to bypass is a gate you can't trust. (Adversarial test.)",
                "order": 5,
                "depends_on": "DSEC4-4",
            },
        ],
    },
    {
        "technology_slug": "devsecops-supplychain",
        "title": "Runtime Detection: Catch an Unexpected Shell with Falco",
        "slug": "devsecops-falco-runtime-detection",
        "architecture_type": "custom",
        "description": (
            "Supply-chain defense doesn't stop at deploy. Use Falco runtime detection to catch anomalous "
            "behavior — like a shell spawning inside a container that should never have one — and turn the "
            "signal into an actionable alert."
        ),
        "objectives": [
            "Deploy runtime detection",
            "Trigger and observe an anomalous-behavior detection",
            "Tune rules and route the alert",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 44,
        "tasks": [
            {
                "jira_key": "DSEC5-1",
                "title": "Deploy runtime detection",
                "description": "Stand up Falco so it observes syscalls/behavior across the workloads.",
                "acceptance_criteria": "Falco is running and receiving events from the workloads.",
                "hint": "Runtime detection catches what static scanning can't — behavior after deploy. (Runtime setup.)",
                "order": 1,
            },
            {
                "jira_key": "DSEC5-2",
                "title": "Trigger an unexpected shell",
                "description": "Exec a shell inside a container that shouldn't have one and observe the detection fire.",
                "acceptance_criteria": "The unexpected-shell activity produces a Falco detection event.",
                "hint": "A shell in a prod container is a classic post-exploitation signal. Prove the rule catches it. (Detection.)",
                "order": 2,
                "depends_on": "DSEC5-1",
            },
            {
                "jira_key": "DSEC5-3",
                "title": "Tune out the false positives",
                "description": "Adjust rules so legitimate behavior (e.g. an allowed debug sidecar) doesn't drown the signal.",
                "acceptance_criteria": "Known-good behavior no longer alerts while the real anomaly still does.",
                "hint": "An alert that cries wolf gets muted. Tune for signal, not noise. (Tuning.)",
                "order": 3,
                "depends_on": "DSEC5-2",
            },
            {
                "jira_key": "DSEC5-4",
                "title": "Route the alert to responders",
                "description": "Forward the detection to a channel/on-call so a human can act on it.",
                "acceptance_criteria": "A triggered detection reaches the alerting channel with enough context to respond.",
                "hint": "A detection nobody sees is not a detection. Route it and include the container/pod context. (Alert routing.)",
                "order": 4,
                "depends_on": "DSEC5-3",
            },
            {
                "jira_key": "DSEC5-5",
                "title": "Write the response runbook",
                "description": "Document how to triage and contain an unexpected-shell alert.",
                "acceptance_criteria": "A runbook lists the triage steps, containment actions, and evidence to capture.",
                "hint": "The alert is only useful if the responder knows what to do next. (Runbook.)",
                "order": 5,
                "depends_on": "DSEC5-4",
            },
        ],
    },

    # ── GitOps (gitops) ───────────────────────────────────────────────────
    {
        "technology_slug": "gitops",
        "title": "Resolve an ArgoCD OutOfSync Application",
        "slug": "gitops-argocd-fix-outofsync",
        "architecture_type": "cicd",
        "description": (
            "An ArgoCD Application is stuck OutOfSync. Learn the GitOps reconciliation loop by diagnosing why "
            "live state diverged from the Git-declared desired state and bringing them back into agreement — "
            "the right way, through Git."
        ),
        "objectives": [
            "Read the desired-vs-live diff",
            "Find the true cause of the divergence",
            "Reconcile through Git, not by hand",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 45,
        "tasks": [
            {
                "jira_key": "GTOP1-1",
                "title": "Read the OutOfSync diff",
                "description": "Inspect the Application to see exactly which resources differ between Git and the cluster (see the gitops-argocd-outofsync lab).",
                "acceptance_criteria": "The specific resources and fields that diverge are identified from the sync diff.",
                "hint": "GitOps = Git is the source of truth. The diff tells you what drifted; start there. (Diff reading.)",
                "order": 1,
            },
            {
                "jira_key": "GTOP1-2",
                "title": "Find the cause of the drift",
                "description": "Determine whether a manual kubectl change, a failed sync, or a bad manifest caused the divergence.",
                "acceptance_criteria": "The root cause of the OutOfSync state is identified with evidence.",
                "hint": "A manual `kubectl edit` is the classic culprit — GitOps treats that as drift to be reverted. (Root cause.)",
                "order": 2,
                "depends_on": "GTOP1-1",
            },
            {
                "jira_key": "GTOP1-3",
                "title": "Reconcile through Git",
                "description": "If Git is correct, sync to revert the drift; if the live change was needed, encode it in Git and sync.",
                "acceptance_criteria": "The Application returns to Synced with live state matching Git.",
                "hint": "Never fix drift by hand in the cluster — that just creates more drift. Change Git, let the controller reconcile. (Reconcile.)",
                "order": 3,
                "depends_on": "GTOP1-2",
            },
            {
                "jira_key": "GTOP1-4",
                "title": "Prevent recurrence with self-heal",
                "description": "Enable auto-sync/self-heal so unauthorized live changes are automatically reverted.",
                "acceptance_criteria": "A manual live change is automatically reverted back to the Git-declared state.",
                "hint": "Self-heal makes the cluster continuously converge to Git — drift becomes self-correcting. (Self-heal.)",
                "order": 4,
                "depends_on": "GTOP1-3",
            },
        ],
    },
    {
        "technology_slug": "gitops",
        "title": "Fix a Failing ArgoCD Sync Hook",
        "slug": "gitops-argocd-fix-sync-hook",
        "architecture_type": "cicd",
        "description": (
            "A sync is failing at a hook — a pre/post-sync Job that must succeed for the rollout to proceed. "
            "Diagnose the failing hook, fix it, and make the sync reliable so deployments don't hang."
        ),
        "objectives": [
            "Locate the failing sync hook",
            "Diagnose why the hook Job fails",
            "Fix it and make the hook idempotent",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 46,
        "tasks": [
            {
                "jira_key": "GTOP2-1",
                "title": "Identify the failing hook",
                "description": "Find which pre/post-sync hook is failing and blocking the sync (see the gitops-argocd-sync-hook-failed lab).",
                "acceptance_criteria": "The specific failing hook and its phase (pre/post-sync) are identified.",
                "hint": "Hooks run at defined sync phases; a failed hook stalls the whole rollout. (Hook location.)",
                "order": 1,
            },
            {
                "jira_key": "GTOP2-2",
                "title": "Read the hook logs",
                "description": "Inspect the hook Job's logs/exit code to find the concrete failure.",
                "acceptance_criteria": "The hook Job's failure cause is identified from its logs and exit status.",
                "hint": "The Job logs have the truth — a missing secret, a bad migration, an RBAC denial. (Diagnosis.)",
                "order": 2,
                "depends_on": "GTOP2-1",
            },
            {
                "jira_key": "GTOP2-3",
                "title": "Fix the hook and re-sync",
                "description": "Correct the hook (config, permissions, or command) in Git and re-run the sync.",
                "acceptance_criteria": "The hook Job succeeds and the sync completes to Synced/Healthy.",
                "hint": "Fix it in Git so the fix is permanent, then sync. (Fix.)",
                "order": 3,
                "depends_on": "GTOP2-2",
            },
            {
                "jira_key": "GTOP2-4",
                "title": "Make the hook idempotent",
                "description": "Ensure the hook can run repeatedly (retries, re-syncs) without side effects.",
                "acceptance_criteria": "Running the hook twice produces the same result with no duplicate side effects.",
                "hint": "Hooks re-run on every sync — a non-idempotent migration hook will bite you. (Idempotency.)",
                "order": 4,
                "depends_on": "GTOP2-3",
            },
        ],
    },
    {
        "technology_slug": "gitops",
        "title": "Recover a Flux Reconciliation Failure",
        "slug": "gitops-flux-source-timeout",
        "architecture_type": "cicd",
        "description": (
            "Flux has stopped reconciling — the cluster is drifting from Git silently. Diagnose the stuck "
            "reconciliation (source, kustomization, or health check) and restore the continuous-delivery loop."
        ),
        "objectives": [
            "Find where reconciliation is stuck",
            "Fix the failing source/kustomization",
            "Confirm continuous reconciliation resumes",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 47,
        "tasks": [
            {
                "jira_key": "GTOP3-1",
                "title": "Find the stuck reconciliation",
                "description": "Inspect Flux resources to see which source or kustomization has stopped reconciling (see the gitops-flux-source-timeout lab).",
                "acceptance_criteria": "The specific Flux resource that is failing to reconcile is identified.",
                "hint": "Flux surfaces status/conditions on each resource — the failing one is where reconciliation halted. (Locate.)",
                "order": 1,
            },
            {
                "jira_key": "GTOP3-2",
                "title": "Diagnose the failure",
                "description": "Read the error (auth to the source, bad manifest, failed health check) causing the stall.",
                "acceptance_criteria": "The concrete reconciliation error is identified with evidence.",
                "hint": "Common causes: source auth failure, invalid YAML, or a health check that never goes ready. (Diagnose.)",
                "order": 2,
                "depends_on": "GTOP3-1",
            },
            {
                "jira_key": "GTOP3-3",
                "title": "Fix and re-reconcile",
                "description": "Correct the underlying issue in Git/config and trigger reconciliation.",
                "acceptance_criteria": "The resource reconciles successfully and reports Ready.",
                "hint": "Fix the source of truth, then reconcile — don't patch the cluster directly. (Fix.)",
                "order": 3,
                "depends_on": "GTOP3-2",
            },
            {
                "jira_key": "GTOP3-4",
                "title": "Confirm continuous delivery resumes",
                "description": "Push a small change to Git and confirm Flux picks it up automatically.",
                "acceptance_criteria": "A new Git commit is automatically reconciled to the cluster without manual steps.",
                "hint": "The proof is a hands-off commit-to-cluster round trip. (Verify.)",
                "order": 4,
                "depends_on": "GTOP3-3",
            },
        ],
    },
    {
        "technology_slug": "gitops",
        "title": "Eliminate Config Drift for Good",
        "slug": "gitops-eliminate-config-drift",
        "architecture_type": "cicd",
        "description": (
            "Someone changed a live resource by hand and now the cluster no longer matches Git. Detect the "
            "drift, revert it through the GitOps loop, and put guardrails in place so manual changes can't "
            "quietly persist."
        ),
        "objectives": [
            "Detect config drift",
            "Revert it via Git reconciliation",
            "Add guardrails against manual changes",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 48,
        "tasks": [
            {
                "jira_key": "GTOP4-1",
                "title": "Detect the drift",
                "description": "Compare live cluster state to Git and identify the manually-changed resource (see the gitops-config-drift lab).",
                "acceptance_criteria": "The drifted resource and the exact changed fields are identified.",
                "hint": "GitOps controllers continuously diff live vs desired — that diff IS your drift detector. (Detect.)",
                "order": 1,
            },
            {
                "jira_key": "GTOP4-2",
                "title": "Decide the source of truth",
                "description": "Determine whether Git or the live change is correct, and update Git if the change was legitimate.",
                "acceptance_criteria": "A clear decision is made and, if the change was needed, it's committed to Git.",
                "hint": "Legitimate changes belong in Git; unauthorized ones get reverted. Either way, Git wins. (Decision.)",
                "order": 2,
                "depends_on": "GTOP4-1",
            },
            {
                "jira_key": "GTOP4-3",
                "title": "Reconcile to remove the drift",
                "description": "Sync so the cluster matches Git and the drift is gone.",
                "acceptance_criteria": "Live state matches Git and no drift remains.",
                "hint": "Let the controller converge — don't hand-edit the cluster to 'fix' it. (Reconcile.)",
                "order": 3,
                "depends_on": "GTOP4-2",
            },
            {
                "jira_key": "GTOP4-4",
                "title": "Add drift guardrails",
                "description": "Enable auto-heal and/or restrict direct cluster write access so manual drift can't persist.",
                "acceptance_criteria": "A manual change is either auto-reverted or blocked by access controls.",
                "hint": "The durable fix is making drift structurally impossible, not just correcting today's instance. (Guardrail.)",
                "order": 4,
                "depends_on": "GTOP4-3",
            },
        ],
    },
    {
        "technology_slug": "gitops",
        "title": "Fix an App-of-Apps Misconfiguration",
        "slug": "gitops-fix-app-of-apps",
        "architecture_type": "cicd",
        "description": (
            "The App-of-Apps pattern manages many child Applications from one parent — until a misconfiguration "
            "breaks a whole fleet at once. Diagnose the parent, fix the propagation, and understand the "
            "blast-radius trade-off of this powerful pattern."
        ),
        "objectives": [
            "Understand the App-of-Apps hierarchy",
            "Diagnose the parent misconfiguration",
            "Fix propagation and reason about blast radius",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 49,
        "tasks": [
            {
                "jira_key": "GTOP5-1",
                "title": "Map the App-of-Apps hierarchy",
                "description": "Identify the parent Application and the child Applications it manages (see the gitops-argocd-manifest-invalid lab).",
                "acceptance_criteria": "The parent and its child Applications are enumerated and the relationship is clear.",
                "hint": "One parent generates many children — understand the tree before touching it. (Map.)",
                "order": 1,
            },
            {
                "jira_key": "GTOP5-2",
                "title": "Diagnose the parent misconfig",
                "description": "Find the parent-level error (wrong path, repo, or generator) that is breaking the children.",
                "acceptance_criteria": "The parent-level misconfiguration is identified with evidence.",
                "hint": "A single wrong path in the parent can orphan or misdeploy the whole fleet. (Diagnose.)",
                "order": 2,
                "depends_on": "GTOP5-1",
            },
            {
                "jira_key": "GTOP5-3",
                "title": "Fix and re-propagate",
                "description": "Correct the parent in Git and confirm the children reconcile correctly.",
                "acceptance_criteria": "The parent and all children return to Synced/Healthy.",
                "hint": "Fix once at the parent, and the fix fans out to every child. (Fix.)",
                "order": 3,
                "depends_on": "GTOP5-2",
            },
            {
                "jira_key": "GTOP5-4",
                "title": "Reason about blast radius",
                "description": "Document the trade-off: one parent change touches many apps, so add review/staging for parent changes.",
                "acceptance_criteria": "A note captures the blast-radius risk and a safeguard (e.g. review gate or staged rollout) for parent changes.",
                "hint": "The same leverage that makes App-of-Apps powerful makes its mistakes fleet-wide. Guard the parent accordingly. (Blast radius.)",
                "order": 4,
                "depends_on": "GTOP5-3",
            },
        ],
    },

    # ── OpenTelemetry (opentelemetry) ─────────────────────────────────────
    {
        "technology_slug": "opentelemetry",
        "title": "Fix Broken Trace Context Propagation",
        "slug": "otel-fix-trace-propagation",
        "architecture_type": "microservices",
        "description": (
            "Traces are breaking into disconnected fragments at a service boundary — the classic 'my trace "
            "stops here' problem. Diagnose why context isn't propagating and restore end-to-end distributed "
            "traces across services."
        ),
        "objectives": [
            "Spot where the trace breaks",
            "Fix context propagation across the boundary",
            "Verify a complete end-to-end trace",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 50,
        "tasks": [
            {
                "jira_key": "OTEL1-1",
                "title": "Find where the trace breaks",
                "description": "Identify the service boundary where the trace splits into disconnected spans (see the otel-broken-trace-propagation lab).",
                "acceptance_criteria": "The exact hop where context is lost is identified.",
                "hint": "A trace that 'ends' mid-request usually means context didn't cross a boundary. (Locate.)",
                "order": 1,
            },
            {
                "jira_key": "OTEL1-2",
                "title": "Diagnose the propagation gap",
                "description": "Determine why context isn't carried — missing propagator, dropped headers, or an uninstrumented client.",
                "acceptance_criteria": "The cause of the broken propagation is identified with evidence.",
                "hint": "W3C traceparent must survive the hop. A proxy stripping headers or a missing propagator is typical. (Diagnose.)",
                "order": 2,
                "depends_on": "OTEL1-1",
            },
            {
                "jira_key": "OTEL1-3",
                "title": "Fix context propagation",
                "description": "Configure the propagator / preserve the trace headers so context crosses the boundary.",
                "acceptance_criteria": "Context is carried across the previously-broken hop.",
                "hint": "Ensure the same propagator on both sides and that intermediaries pass traceparent through. (Fix.)",
                "order": 3,
                "depends_on": "OTEL1-2",
            },
            {
                "jira_key": "OTEL1-4",
                "title": "Verify an end-to-end trace",
                "description": "Send a request and confirm a single connected trace spans all services.",
                "acceptance_criteria": "One request produces one continuous trace across every service it touches.",
                "hint": "The proof is a single trace ID linking all spans front to back. (Verify.)",
                "order": 4,
                "depends_on": "OTEL1-3",
            },
        ],
    },
    {
        "technology_slug": "opentelemetry",
        "title": "Stop the Collector from Dropping Spans",
        "slug": "otel-fix-dropped-spans",
        "architecture_type": "custom",
        "description": (
            "The OpenTelemetry Collector is silently dropping spans — telemetry you think you have but don't. "
            "Diagnose the queue/backpressure/export failure and make the pipeline reliable so your traces are "
            "complete."
        ),
        "objectives": [
            "Detect that spans are being dropped",
            "Find the pipeline stage causing the loss",
            "Fix backpressure/export and verify no loss",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 51,
        "tasks": [
            {
                "jira_key": "OTEL2-1",
                "title": "Confirm spans are being dropped",
                "description": "Use the Collector's own metrics to prove spans are being received but not exported (see the otel-filter-processor-drops-everything lab).",
                "acceptance_criteria": "Collector metrics show a gap between accepted and exported spans.",
                "hint": "The Collector exposes internal metrics — refused/dropped counters are your smoking gun. (Detect.)",
                "order": 1,
            },
            {
                "jira_key": "OTEL2-2",
                "title": "Find the dropping stage",
                "description": "Identify whether the loss is at the queue (full), the processor, or the exporter (failing/slow backend).",
                "acceptance_criteria": "The pipeline stage responsible for the drops is identified.",
                "hint": "A full sending queue or a slow/failing exporter backend is the usual cause. (Locate.)",
                "order": 2,
                "depends_on": "OTEL2-1",
            },
            {
                "jira_key": "OTEL2-3",
                "title": "Fix backpressure and export",
                "description": "Tune queue size/batching, fix the exporter target, or add retry so spans stop being dropped.",
                "acceptance_criteria": "Under the same load the accepted/exported gap closes.",
                "hint": "Right-size the queue and batch, and make sure the backend actually accepts the data. (Fix.)",
                "order": 3,
                "depends_on": "OTEL2-2",
            },
            {
                "jira_key": "OTEL2-4",
                "title": "Verify no loss under load",
                "description": "Drive representative load and confirm accepted spans equal exported spans.",
                "acceptance_criteria": "Accepted and exported span counts match under sustained load.",
                "hint": "Silent data loss is worse than no data — verify the numbers reconcile. (Verify.)",
                "order": 4,
                "depends_on": "OTEL2-3",
            },
        ],
    },
    {
        "technology_slug": "opentelemetry",
        "title": "Fix Collector Exporter Authentication",
        "slug": "otel-fix-exporter-auth",
        "architecture_type": "custom",
        "description": (
            "The Collector can't authenticate to the telemetry backend, so nothing lands. Diagnose the auth "
            "failure, deliver credentials securely, and get data flowing to the backend."
        ),
        "objectives": [
            "Diagnose the exporter auth failure",
            "Deliver credentials securely",
            "Confirm telemetry reaches the backend",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 52,
        "tasks": [
            {
                "jira_key": "OTEL3-1",
                "title": "Diagnose the auth failure",
                "description": "Read the exporter errors to confirm the backend is rejecting the Collector's credentials (see the otel-exporter-auth-failure lab).",
                "acceptance_criteria": "The exporter's authentication error against the backend is identified.",
                "hint": "401/403 from the exporter means bad or missing credentials, not a network problem. (Diagnose.)",
                "order": 1,
            },
            {
                "jira_key": "OTEL3-2",
                "title": "Obtain the correct credentials",
                "description": "Get the right API key/token/headers the backend expects.",
                "acceptance_criteria": "The correct credential and its expected header/format are identified.",
                "hint": "Check the backend's exact auth scheme — header name and token format both matter. (Credentials.)",
                "order": 2,
                "depends_on": "OTEL3-1",
            },
            {
                "jira_key": "OTEL3-3",
                "title": "Deliver credentials securely",
                "description": "Provide the credential via env/secret rather than hardcoding it in the config.",
                "acceptance_criteria": "The exporter authenticates using a credential sourced from a secret/env, not plaintext in the committed config.",
                "hint": "Never commit a telemetry API key to the config repo — inject it. (Secure delivery.)",
                "order": 3,
                "depends_on": "OTEL3-2",
            },
            {
                "jira_key": "OTEL3-4",
                "title": "Confirm data reaches the backend",
                "description": "Send telemetry and confirm it appears in the backend.",
                "acceptance_criteria": "Traces/metrics from the Collector are visible in the backend.",
                "hint": "The end proof is data in the backend UI/query, not just a happy log line. (Verify.)",
                "order": 4,
                "depends_on": "OTEL3-3",
            },
        ],
    },
    {
        "technology_slug": "opentelemetry",
        "title": "Tame a Metric Cardinality Explosion",
        "slug": "otel-fix-cardinality-explosion",
        "architecture_type": "custom",
        "description": (
            "An unbounded label (like user ID or full URL) has blown up metric cardinality, hammering the "
            "backend and the bill. Find the offending attribute and bound it without losing the signal you "
            "actually need."
        ),
        "objectives": [
            "Detect the cardinality explosion",
            "Find the unbounded attribute",
            "Bound cardinality while keeping the signal",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 53,
        "tasks": [
            {
                "jira_key": "OTEL4-1",
                "title": "Detect the explosion",
                "description": "Confirm metric series count has exploded and is stressing the pipeline/backend.",
                "acceptance_criteria": "The abnormal growth in metric series is confirmed with evidence.",
                "hint": "Cardinality is series = product of label value counts — one unbounded label dominates. (Detect.)",
                "order": 1,
            },
            {
                "jira_key": "OTEL4-2",
                "title": "Find the offending attribute",
                "description": "Identify the high-cardinality label (user id, request id, raw path) driving the series count.",
                "acceptance_criteria": "The specific unbounded attribute is identified.",
                "hint": "Look for labels whose value is effectively unique per request — those never belong on a metric. (Locate.)",
                "order": 2,
                "depends_on": "OTEL4-1",
            },
            {
                "jira_key": "OTEL4-3",
                "title": "Bound the cardinality",
                "description": "Drop or bucket the attribute (e.g. templated route instead of raw path) via processor/attribute config.",
                "acceptance_criteria": "Series count drops sharply while the metric still answers its intended question.",
                "hint": "Templatize paths, drop request-unique IDs — keep the dimension you query on, lose the one that explodes. (Bound.)",
                "order": 3,
                "depends_on": "OTEL4-2",
            },
            {
                "jira_key": "OTEL4-4",
                "title": "Verify signal preserved",
                "description": "Confirm the dashboards/alerts that used the metric still work after bounding cardinality.",
                "acceptance_criteria": "Series count is controlled and the metric's dashboards/alerts remain meaningful.",
                "hint": "Reducing cardinality is only a win if you didn't blind yourself. Check the consumers. (Verify.)",
                "order": 4,
                "depends_on": "OTEL4-3",
            },
        ],
    },
    {
        "technology_slug": "opentelemetry",
        "title": "Correlate Traces and Logs",
        "slug": "otel-trace-log-correlation",
        "architecture_type": "microservices",
        "description": (
            "Debugging is slow because logs and traces live in separate worlds. Wire trace IDs into logs so you "
            "can jump from a slow span straight to the exact log lines — the single biggest debugging "
            "accelerator in distributed systems."
        ),
        "objectives": [
            "Establish the missing correlation",
            "Inject trace context into logs",
            "Pivot from a trace to its logs",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 54,
        "tasks": [
            {
                "jira_key": "OTEL5-1",
                "title": "Show logs and traces are disconnected",
                "description": "Demonstrate that today you can't get from a trace to its logs (or vice versa).",
                "acceptance_criteria": "It's shown that logs carry no trace identifier, so the two can't be joined.",
                "hint": "Without a shared key, a slow trace and its logs are two separate searches. Establish the gap. (Framing.)",
                "order": 1,
            },
            {
                "jira_key": "OTEL5-2",
                "title": "Inject trace/span IDs into logs",
                "description": "Configure logging so each log line emitted during a request carries its trace and span ID.",
                "acceptance_criteria": "Log lines produced within a traced request include the trace_id (and span_id).",
                "hint": "Pull the active span's context into the log fields — that shared trace_id is the join key. (Inject.)",
                "order": 2,
                "depends_on": "OTEL5-1",
            },
            {
                "jira_key": "OTEL5-3",
                "title": "Pivot from trace to logs",
                "description": "From a slow span, use its trace ID to retrieve exactly the logs for that request.",
                "acceptance_criteria": "A trace ID reliably retrieves the corresponding log lines for that request.",
                "hint": "This pivot turns 'which of a million logs?' into a single filtered query. (Pivot.)",
                "order": 3,
                "depends_on": "OTEL5-2",
            },
            {
                "jira_key": "OTEL5-4",
                "title": "Debug a real slow request end to end",
                "description": "Use trace+log correlation to root-cause a deliberately slow/erroring request.",
                "acceptance_criteria": "The slow/failing request is root-caused using the trace and its correlated logs together.",
                "hint": "The payoff is a diagnosis in minutes: span shows where, logs show why. (Payoff.)",
                "order": 4,
                "depends_on": "OTEL5-3",
            },
        ],
    },

    # ── Service Mesh (service-mesh) ───────────────────────────────────────
    {
        "technology_slug": "service-mesh",
        "title": "Fix a Sidecar That Isn't Injected",
        "slug": "mesh-fix-sidecar-injection",
        "architecture_type": "microservices",
        "description": (
            "A workload joined the cluster but isn't in the mesh — no sidecar, so no mTLS, no telemetry, no "
            "policy. Diagnose why injection didn't happen and bring the workload under the mesh correctly."
        ),
        "objectives": [
            "Detect the missing sidecar",
            "Diagnose why injection was skipped",
            "Get the workload meshed",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 55,
        "tasks": [
            {
                "jira_key": "MESH1-1",
                "title": "Detect the missing sidecar",
                "description": "Confirm the pod is running without the mesh sidecar container (see the mesh-sidecar-not-injected lab).",
                "acceptance_criteria": "It's confirmed the pod lacks the injected sidecar (container count / proxy absent).",
                "hint": "No sidecar means the workload is outside the mesh entirely — none of the mesh's guarantees apply. (Detect.)",
                "order": 1,
            },
            {
                "jira_key": "MESH1-2",
                "title": "Diagnose why injection skipped",
                "description": "Check namespace/pod injection labels and the webhook to find why the sidecar wasn't injected.",
                "acceptance_criteria": "The reason injection was skipped (missing label, disabled webhook, opt-out annotation) is identified.",
                "hint": "Injection is usually label-gated per namespace/pod — a missing label silently opts you out. (Diagnose.)",
                "order": 2,
                "depends_on": "MESH1-1",
            },
            {
                "jira_key": "MESH1-3",
                "title": "Enable injection and redeploy",
                "description": "Apply the correct injection label/config and roll the workload so the sidecar is injected.",
                "acceptance_criteria": "After redeploy the pod runs with the sidecar and joins the mesh.",
                "hint": "Injection happens at pod creation — you must restart the workload after labeling. (Fix.)",
                "order": 3,
                "depends_on": "MESH1-2",
            },
            {
                "jira_key": "MESH1-4",
                "title": "Confirm the workload is fully meshed",
                "description": "Verify the workload now has mTLS, telemetry, and is subject to mesh policy.",
                "acceptance_criteria": "The workload shows sidecar traffic, mTLS, and mesh telemetry.",
                "hint": "Being in the mesh means the sidecar is actually carrying the traffic — verify, don't assume. (Verify.)",
                "order": 4,
                "depends_on": "MESH1-3",
            },
        ],
    },
    {
        "technology_slug": "service-mesh",
        "title": "Roll Out Strict mTLS Without Breaking Plaintext Clients",
        "slug": "mesh-strict-mtls-rollout",
        "architecture_type": "microservices",
        "description": (
            "Flipping the mesh to STRICT mTLS locked out a legitimate plaintext client and caused an outage. "
            "Learn the permissive→strict migration path so you can encrypt everything without breaking the "
            "clients that aren't ready yet."
        ),
        "objectives": [
            "Reproduce the strict-mTLS breakage",
            "Use PERMISSIVE mode as a migration bridge",
            "Cut over to STRICT safely",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 56,
        "tasks": [
            {
                "jira_key": "MESH2-1",
                "title": "Reproduce the breakage",
                "description": "Show that enabling STRICT mTLS breaks a legitimate plaintext (non-mesh) client (see the mesh-mtls-strict-breaks-plaintext lab).",
                "acceptance_criteria": "STRICT mode is shown to reject the plaintext client, causing the failure.",
                "hint": "STRICT means 'mTLS or nothing' — anything not speaking mTLS is refused. Establish the break. (Reproduce.)",
                "order": 1,
            },
            {
                "jira_key": "MESH2-2",
                "title": "Fall back to PERMISSIVE",
                "description": "Set the mesh to PERMISSIVE so it accepts both mTLS and plaintext during migration.",
                "acceptance_criteria": "In PERMISSIVE mode both the meshed and plaintext clients work.",
                "hint": "PERMISSIVE is the bridge: encrypt mesh-to-mesh while still accepting legacy plaintext. (Bridge.)",
                "order": 2,
                "depends_on": "MESH2-1",
            },
            {
                "jira_key": "MESH2-3",
                "title": "Migrate the plaintext client into the mesh",
                "description": "Bring the lagging client into the mesh (or onto mTLS) so it no longer needs plaintext.",
                "acceptance_criteria": "The formerly-plaintext client now communicates over mTLS.",
                "hint": "You can only go STRICT once every client speaks mTLS — migrate the stragglers first. (Migrate.)",
                "order": 3,
                "depends_on": "MESH2-2",
            },
            {
                "jira_key": "MESH2-4",
                "title": "Cut over to STRICT",
                "description": "Enable STRICT mTLS now that all clients are on mTLS, and confirm nothing breaks.",
                "acceptance_criteria": "STRICT mode is enabled and all clients continue to work over mTLS.",
                "hint": "The safe order is permissive → migrate all → strict. Flipping strict first is the outage you just reproduced. (Cut over.)",
                "order": 4,
                "depends_on": "MESH2-3",
            },
        ],
    },
    {
        "technology_slug": "service-mesh",
        "title": "Debug an Authorization Policy That Denies Traffic",
        "slug": "mesh-fix-authz-policy",
        "architecture_type": "microservices",
        "description": (
            "A mesh AuthorizationPolicy is denying calls that should be allowed. Learn how mesh authz "
            "evaluation works, find the over-broad or misordered rule, and fix it to least-privilege without "
            "opening the door too wide."
        ),
        "objectives": [
            "Reproduce the wrongful denial",
            "Understand authz evaluation order",
            "Fix the policy to least-privilege",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 57,
        "tasks": [
            {
                "jira_key": "MESH3-1",
                "title": "Reproduce the denial",
                "description": "Confirm a legitimate call is being denied by an AuthorizationPolicy (see the mesh-authz-deny-shadow-allow lab).",
                "acceptance_criteria": "The denied call and the policy responsible are identified.",
                "hint": "Mesh authz is default-deny once a policy applies — a too-narrow allow blocks legit traffic. (Reproduce.)",
                "order": 1,
            },
            {
                "jira_key": "MESH3-2",
                "title": "Understand the evaluation",
                "description": "Determine how the mesh evaluates the policy (principals, namespaces, DENY-before-ALLOW) for this request.",
                "acceptance_criteria": "The evaluation path that leads to the denial is explained with the specific rule.",
                "hint": "DENY policies win over ALLOW, and once any ALLOW exists for a workload, unlisted callers are denied. (Evaluation.)",
                "order": 2,
                "depends_on": "MESH3-1",
            },
            {
                "jira_key": "MESH3-3",
                "title": "Fix to least-privilege",
                "description": "Adjust the policy to allow exactly the legitimate caller — no more, no less.",
                "acceptance_criteria": "The legitimate call is allowed and unauthorized callers are still denied.",
                "hint": "Resist the urge to allow-all to make it work — add the one principal that's missing. (Least privilege.)",
                "order": 3,
                "depends_on": "MESH3-2",
            },
            {
                "jira_key": "MESH3-4",
                "title": "Verify the policy boundary",
                "description": "Test both an allowed and a disallowed caller to confirm the boundary is correct.",
                "acceptance_criteria": "Allowed callers succeed and unauthorized callers are denied.",
                "hint": "A correct authz fix passes both tests: the right calls in, the wrong calls out. (Verify.)",
                "order": 4,
                "depends_on": "MESH3-3",
            },
        ],
    },
    {
        "technology_slug": "service-mesh",
        "title": "Stop a Retry/Timeout Storm",
        "slug": "mesh-fix-retry-timeout-storm",
        "architecture_type": "microservices",
        "description": (
            "Aggressive retries and mismatched timeouts have turned a small blip into a self-inflicted retry "
            "storm that amplifies load and takes the service down. Learn how mesh retries and timeouts "
            "interact and configure them to dampen failure instead of amplifying it."
        ),
        "objectives": [
            "Reproduce the retry-storm amplification",
            "Fix timeout/retry budget interaction",
            "Verify the storm is dampened",
        ],
        "difficulty": "advanced",
        "estimated_hours": 5,
        "order": 58,
        "tasks": [
            {
                "jira_key": "MESH4-1",
                "title": "Reproduce the storm",
                "description": "Show how a downstream blip triggers cascading retries that amplify load (see the mesh-retry-timeout-storm lab).",
                "acceptance_criteria": "A small downstream failure is shown to multiply into a large retry-driven load spike.",
                "hint": "Each layer retrying N times multiplies load N-deep — a blip becomes a flood. (Reproduce.)",
                "order": 1,
            },
            {
                "jira_key": "MESH4-2",
                "title": "Diagnose the timeout/retry mismatch",
                "description": "Find the misconfigured retries (too many, no budget) and timeouts (outer < inner) driving the amplification.",
                "acceptance_criteria": "The specific retry count/budget and timeout misconfiguration is identified.",
                "hint": "If the caller's timeout is shorter than the callee's, retries pile up on work that's still in flight. (Diagnose.)",
                "order": 2,
                "depends_on": "MESH4-1",
            },
            {
                "jira_key": "MESH4-3",
                "title": "Configure sane retries and timeouts",
                "description": "Set a bounded retry budget, jittered backoff, and coherent per-hop timeouts.",
                "acceptance_criteria": "Retries are budget-capped and timeouts are consistent across hops.",
                "hint": "A retry budget caps total retries as a fraction of traffic — the single best anti-storm control. (Fix.)",
                "order": 3,
                "depends_on": "MESH4-2",
            },
            {
                "jira_key": "MESH4-4",
                "title": "Verify graceful degradation",
                "description": "Re-run the blip and confirm the service degrades gracefully instead of collapsing.",
                "acceptance_criteria": "Under the same downstream blip, load stays bounded and the service stays up.",
                "hint": "Good retry config makes a blip a blip, not an outage. Prove it with the same fault. (Verify.)",
                "order": 4,
                "depends_on": "MESH4-3",
            },
        ],
    },
    {
        "technology_slug": "service-mesh",
        "title": "Fix a VirtualService Misroute",
        "slug": "mesh-fix-virtualservice-misroute",
        "architecture_type": "microservices",
        "description": (
            "A VirtualService is sending traffic to the wrong version or subset — canary traffic leaking to "
            "prod, or a rule shadowing another. Learn mesh routing precedence and fix the route so traffic "
            "goes exactly where intended."
        ),
        "objectives": [
            "Observe the misrouted traffic",
            "Understand route/subset matching precedence",
            "Fix the route and verify the split",
        ],
        "difficulty": "intermediate",
        "estimated_hours": 4,
        "order": 59,
        "tasks": [
            {
                "jira_key": "MESH5-1",
                "title": "Observe the misroute",
                "description": "Confirm traffic is landing on the wrong destination/subset versus intent (see the mesh-virtualservice-misroute lab).",
                "acceptance_criteria": "The misrouted traffic and the intended-vs-actual destination are identified.",
                "hint": "Check where requests actually land by version/subset, not where you assume. (Observe.)",
                "order": 1,
            },
            {
                "jira_key": "MESH5-2",
                "title": "Understand match precedence",
                "description": "Determine how the VirtualService rules and DestinationRule subsets are being evaluated (order, match, weights).",
                "acceptance_criteria": "The rule/subset that is (mis)matching the traffic is identified with the precedence reasoning.",
                "hint": "Routes are evaluated top-down; the first match wins, so a broad rule can shadow a specific one. (Precedence.)",
                "order": 2,
                "depends_on": "MESH5-1",
            },
            {
                "jira_key": "MESH5-3",
                "title": "Fix the route",
                "description": "Correct the match/order/weights (and subset labels) so traffic routes as intended.",
                "acceptance_criteria": "Traffic now reaches the intended destination/subset.",
                "hint": "Order the specific rule before the broad one, and confirm the subset labels actually select the right pods. (Fix.)",
                "order": 3,
                "depends_on": "MESH5-2",
            },
            {
                "jira_key": "MESH5-4",
                "title": "Verify the traffic split",
                "description": "Send traffic and confirm the observed split matches the intended routing (e.g. canary weight).",
                "acceptance_criteria": "The observed traffic distribution matches the intended routing rule.",
                "hint": "Measure the actual split — routing bugs love to hide in 'looks right'. (Verify.)",
                "order": 4,
                "depends_on": "MESH5-3",
            },
        ],
    },
]

# Guided projects for technologies that previously had none (aws, postgresql,
# mysql, react, nodejs, ai-ml, data-science, nmap, sqlite, peoplesoft, wireshark).
# Kept in a separate module to keep this file reviewable; appended here so the
# seeder and its integrity tests treat them identically to the originals.
from apps.question_bank.management.commands.project_data_extra import EXTRA_PROJECTS  # noqa: E402

from apps.question_bank.management.commands.project_data_fde import FDE_PROJECTS  # noqa: E402

from apps.question_bank.management.commands.project_data_tracks import TRACK_PROJECTS  # noqa: E402
from apps.question_bank.management.commands.project_data_vcs_kv import VCS_KV_PROJECTS  # noqa: E402

PROJECTS = PROJECTS + EXTRA_PROJECTS + FDE_PROJECTS + VCS_KV_PROJECTS + TRACK_PROJECTS


class Command(BaseCommand):
    help = "Seed end-to-end guided projects (5+ per technology, zero-to-hero, plus cross-tech capstones)"

    def handle(self, *args, **options):
        created_count = 0
        updated_count = 0
        skipped_count = 0
        task_count = 0
        for proj_src in PROJECTS:
            # Copy so the module-level PROJECTS list is never mutated (keeps the
            # command idempotent and safe to run multiple times in one process).
            proj_data = dict(proj_src)
            tech_slug = proj_data.pop("technology_slug")
            tasks_data = proj_data.pop("tasks")
            # Optional staged workflow (ProjectStage rows). Flat projects omit this.
            stages_data = proj_data.pop("stages", None) or []
            try:
                tech = Technology.objects.get(slug=tech_slug)
            except Technology.DoesNotExist:
                self.stderr.write(self.style.WARNING(
                    f"Technology '{tech_slug}' not found — skipping project '{proj_data['title']}'"
                ))
                skipped_count += 1
                continue

            project, created = Project.objects.update_or_create(
                slug=proj_data["slug"],
                defaults={**proj_data, "technology": tech},
            )

            # Pass 0: create/update the project's stages (idempotent on
            # (project, order)) so tasks can bind to them by stage_order below.
            # Only staged projects (a non-empty "stages" list) get any rows; flat
            # projects are untouched. Unresolvable tech/lab slugs degrade to null
            # rather than failing the whole seed.
            stage_by_order = {}
            for stage_src in stages_data:
                s_tech = None
                s_tech_slug = stage_src.get("technology_slug")
                if s_tech_slug:
                    s_tech = Technology.objects.filter(slug=s_tech_slug).first()
                    if s_tech is None:
                        self.stderr.write(self.style.WARNING(
                            f"  stage {stage_src['order']} tech '{s_tech_slug}' not found "
                            f"in '{project.title}' — leaving stage_technology null"
                        ))
                s_lab = None
                # A retired slug is repointed (or dropped) via the retired map, and a
                # stage never links an inactive scenario: it would be unstartable.
                s_lab_slug = replacement_for(stage_src.get("lab_scenario") or "") or None
                if s_lab_slug:
                    s_lab = Scenario.objects.filter(slug=s_lab_slug, is_active=True).first()
                    if s_lab is None:
                        self.stderr.write(self.style.WARNING(
                            f"  stage {stage_src['order']} lab '{s_lab_slug}' not found or inactive "
                            f"in '{project.title}' — leaving lab_scenario null"
                        ))
                stage, _ = ProjectStage.objects.update_or_create(
                    project=project,
                    order=stage_src["order"],
                    defaults={
                        "title": stage_src["title"],
                        "description": stage_src.get("description", ""),
                        "stage_technology": s_tech,
                        "lab_scenario": s_lab,
                        "handoff_artifact": stage_src.get("handoff_artifact", {}) or {},
                        "breakpoint_note": stage_src.get("breakpoint_note", ""),
                    },
                )
                stage_by_order[stage_src["order"]] = stage

            # Pass 1: create/update every task without its depends_on link, so all
            # referenced tasks exist before we wire up dependencies. Task-only meta
            # keys (depends_on, stage_order, validation_scenario) are resolved to
            # real relations in Pass 2 — strip them from the model defaults here.
            _task_meta_keys = {"depends_on", "stage_order", "validation_scenario"}
            for task_src in tasks_data:
                task_data = {k: v for k, v in task_src.items() if k not in _task_meta_keys}
                ProjectTask.objects.update_or_create(
                    project=project,
                    jira_key=task_data["jira_key"],
                    defaults=task_data,
                )
                task_count += 1

            # Pass 2: resolve the string/ordinal references into real relations —
            # depends_on (jira_key), stage (stage_order), and validation_scenario
            # (scenario slug). All are optional; a missing/unresolvable reference
            # is left null with a warning rather than failing the seed.
            for task_src in tasks_data:
                try:
                    task = ProjectTask.objects.get(project=project, jira_key=task_src["jira_key"])
                except ProjectTask.DoesNotExist:
                    continue
                update_fields = []

                dep_key = task_src.get("depends_on")
                if dep_key:
                    dep = ProjectTask.objects.filter(project=project, jira_key=dep_key).first()
                    if dep is None:
                        self.stderr.write(self.style.WARNING(
                            f"  depends_on '{dep_key}' not found for {task_src['jira_key']} "
                            f"in '{project.title}' — leaving unset"
                        ))
                    elif task.depends_on_id != dep.id:
                        task.depends_on = dep
                        update_fields.append("depends_on")

                stage_order = task_src.get("stage_order")
                if stage_order is not None:
                    stage = stage_by_order.get(stage_order)
                    if stage is None:
                        self.stderr.write(self.style.WARNING(
                            f"  stage_order {stage_order} not found for {task_src['jira_key']} "
                            f"in '{project.title}' — leaving stage null"
                        ))
                    elif task.stage_id != stage.id:
                        task.stage = stage
                        update_fields.append("stage")

                vsc_slug = replacement_for(task_src.get("validation_scenario") or "") or None
                if vsc_slug:
                    vsc = Scenario.objects.filter(slug=vsc_slug, is_active=True).first()
                    if vsc is None:
                        self.stderr.write(self.style.WARNING(
                            f"  validation_scenario '{vsc_slug}' not found or inactive for "
                            f"{task_src['jira_key']} in '{project.title}' — leaving unset"
                        ))
                    elif task.validation_scenario_id != vsc.id:
                        task.validation_scenario = vsc
                        update_fields.append("validation_scenario")
                if (
                    "validation_scenario" not in update_fields
                    and task.validation_scenario_id
                    and not task.validation_scenario.is_active
                ):
                    # The stored validation hook was retired and the seed names no
                    # active replacement: clear it so the ticket becomes a
                    # self-attested step instead of validating against a dead lab.
                    task.validation_scenario = None
                    update_fields.append("validation_scenario")

                if update_fields:
                    task.save(update_fields=update_fields)

            # Give the project a launchable environment: an active scenario of its
            # technology, so "Start project" opens that tech's lab (terminal /
            # simulation / coding IDE / VMware / Grafana). Prefer a FREE scenario so
            # Start works for any signed-in user without a subscription; only fall
            # back to a paid one if the technology has no free scenario.
            base = Scenario.objects.filter(technology=tech, is_active=True)
            free_scn = base.filter(is_free=True).order_by("difficulty", "id").first()
            current = project.lab_scenario
            # Set when unset; also self-heal earlier auto-links that landed on a
            # paid scenario (the lab_scenario feature is new — those were never an
            # explicit choice) by re-pointing them to a free one when available.
            needs_link = current is None or (
                free_scn is not None and current is not None and not current.is_free
            ) or (current is not None and not current.is_active)
            if needs_link:
                env_scn = free_scn or base.order_by("difficulty", "id").first()
                if env_scn is not None and env_scn.id != project.lab_scenario_id:
                    project.lab_scenario = env_scn
                    project.save(update_fields=["lab_scenario"])
                elif env_scn is None and current is not None and not current.is_active:
                    # Never leave "Start project" pointing at a retired scenario.
                    project.lab_scenario = None
                    project.save(update_fields=["lab_scenario"])

            if created:
                created_count += 1
                self.stdout.write(self.style.SUCCESS(
                    f"  Created: {project.title} [{tech.name}] ({len(tasks_data)} tasks)"
                ))
            else:
                updated_count += 1
                self.stdout.write(f"  Updated: {project.title} [{tech.name}] ({len(tasks_data)} tasks)")

        self.stdout.write(self.style.SUCCESS(
            f"\nProjects seeded: {created_count} created, {updated_count} updated, "
            f"{skipped_count} skipped, {task_count} tasks total."
        ))
