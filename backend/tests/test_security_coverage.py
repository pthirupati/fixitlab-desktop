"""Which hands-on labs cover each cybersecurity topic.

The map is data a test keeps true: every slug names a lab that ships, or a practical assessment in the tutorials, and a
topic cannot silently lose its practice when labs are retired.  Grading of each lab is proved by that lab's own tests.
"""
from pathlib import Path

from django.test import SimpleTestCase

from apps.tutorials.lessons import get_lesson

SCENARIOS = Path(__file__).resolve().parents[2] / "scenarios"

COVERAGE = {
    "Linux security": ("linux/lx-sshd-hardening-dropin", "linux/lx-sudoers-oncall-least-priv", "linux/lx-ir-trojaned-curl-suid",
                       "lesson:security-practical-privilege-review", "lesson:project-security-incident"),
    "Windows security": ("cybersecurity/cyr-windows-hardening", "windows/win-iis-tls12-disabled"),
    "Identity and access management": ("cybersecurity/cyr-iam-access-review", "aws/aws-iam-privilege-escalation",
                                       "azure/az-rbac-least-privilege"),
    "Authentication": ("cybersecurity/cyr-sso-token-abuse", "security/sec-jwt-verify-hardening",
                       "security/sec-login-throttle-lockout"),
    "Vulnerability management": ("cybersecurity/cyr-vuln-triage", "devsecops-supplychain/dso-base-image-cve-triage-upgrade"),
    "Security assessments": ("cybersecurity/cyr-exposure-map", "nmap/nmap-script-vuln", "nmap/nmap-ssl-cert-audit",
                             "lesson:security-practical-attack-surface"),
    "Web security": ("security/sec-xss-output-encoding", "security/sec-csrf-token-protect", "security/sec-sqli-parameterise"),
    "API security": ("cybersecurity/cyr-api-pentest", "security/sec-idor-authorisation-checks"),
    "Network security": ("cybersecurity/cyr-exposure-map", "cybersecurity/cyr-dns-tunnel", "wireshark/ws-tls-handshake"),
    "Cloud security": ("cybersecurity/cyr-cloud-exposed-storage", "gcp/gcp-iam-overbroad-service-account"),
    "Container security": ("cybersecurity/cyr-container-compromise", "docker/dock-capabilities-privileged"),
    "Kubernetes security": ("kubernetes/k8s-admission-policy", "kubernetes/k8s-network-policy-block",
                            "devsecops-supplychain/dso-k8s-pod-security-restricted"),
    "Endpoint security": ("cybersecurity/cyr-edr-persistence",),
    "Malware analysis in isolation": ("cybersecurity/cyr-malware-triage",),
    "Detection engineering": ("cybersecurity/cyr-detection-rule", "soc/soc-detection-tuning-noisy-rule"),
    "SIEM": ("cybersecurity/cyr-alert-triage", "soc/soc-log-source-silent"),
    "Incident response": ("cybersecurity/cyr-ransomware-response", "soc/soc-ransomware-quarantine",
                          "lesson:project-security-incident"),
    "Digital forensics": ("cybersecurity/cyr-forensics-timeline", "cybersecurity/cyr-webshell-forensics"),
    "Threat intelligence and hunting": ("cybersecurity/cyr-intel-ioc-hunt", "soc/soc-threat-hunt-attacker-ip"),
    "Security automation": ("cybersecurity/cyr-soar-playbook",),
    "Penetration testing": ("cybersecurity/cyr-pentest-engagement", "cybersecurity/cyr-api-pentest"),
    "Secure development": ("security/sec-path-traversal-contain", "security/sec-password-hashing-migrate"),
    "DevSecOps": ("devsecops-supplychain/dso-sast-gate-seeded-finding", "devsecops-supplychain/dso-signed-image-admission-policy"),
    "Compliance": ("cybersecurity/cyr-compliance-audit",),
    "Security architecture": ("cybersecurity/cyr-threat-model",),
    "SOC operations": ("soc/soc-phishing-credential-harvest", "soc/soc-impossible-travel-mfa-fatigue",
                       "cybersecurity/cyr-alert-triage"),
    "Practical interview assessments": ("lesson:security-practical-attack-surface", "lesson:security-practical-privilege-review",
                                        "lesson:security-practical-log-triage"),
}


class SecurityCoverageTests(SimpleTestCase):
    def test_every_topic_has_practice_that_ships(self):
        for topic, labs in COVERAGE.items():
            for lab in labs:
                with self.subTest(topic=topic, lab=lab):
                    if lab.startswith("lesson:"):
                        self.assertIsNotNone(get_lesson(lab.split(":", 1)[1]))
                    else:
                        self.assertTrue((SCENARIOS / lab / "scenario.yaml").is_file())
