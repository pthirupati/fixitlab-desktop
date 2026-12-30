"""Difficulty of a composed cloud lab, taken from the faults it plants and not from its number in the series.

Weight of one fault:
  1  one change on a resource the ticket names, with one obvious control (the default, not listed below);
  2  the learner has to work out what is wrong, or make a security or safety judgement (narrow access without breaking
     it, keep something that looks removable), or change two dependent things;
  3  several steps that only work in one order, across more than one tool or service, or with state to preserve.

A lab's level is the mean weight of its faults: exactly 1 is easy, 2 or more is hard, anything between is medium.
These weights are an editorial judgement; they were not calibrated against learner results.
"""

from __future__ import annotations

WEIGHTS: dict[str, dict[str, int]] = {
    "aws": {
        **dict.fromkeys("ssh_open nacl_deny nat_route ebs_orphan s3_pab s3_policy tg_path alarm_create alarm_tune "
                        "iam_trust iam_missing poison_queue".split(), 2),
        **dict.fromkeys("db_open ebs_grow iam_wildcard".split(), 3),
        **dict.fromkeys("r53_dangling asg_create asg_stale".split(), 2),
        **dict.fromkeys("efs_mount efs_open nlb_health gd_c2 gd_mining peer_route tgw_route ssm_ssh".split(), 2),
    },
    "azure": {
        **dict.fromkeys("vm_billing disk_orphan disk_restore nsg_ssh nsg_priority nsg_assoc peering route_blackhole "
                        "route_nva service_endpoint role_blob sa_sharedkey lb_rule alert_action".split(), 2),
        **dict.fromkeys("role_excess sa_firewall".split(), 3),
    },
    "gcp": {
        **dict.fromkeys("vm_size vm_spot vm_sa disk_restore fw_ssh fw_priority fw_tag google_access bad_route "
                        "iam_grant bucket_acl bucket_grant forwarding alert_channel".split(), 2),
        **dict.fromkeys("cloud_nat iam_excess bucket_public".split(), 3),
        **dict.fromkeys("gke_machine gke_authorized".split(), 2),
    },
    "openstack": {
        **dict.fromkeys("host_enable server_stray vol_orphan sg_open sg_attach sg_detach fip_move router_iface "
                        "subnet_dhcp net_new role_revoke quota_raise stack_fix".split(), 2),
        **dict.fromkeys("host_drain vol_grow_used sg_ssh project_new image_share".split(), 3),
        **dict.fromkeys("flavor_wrong_size fip_allocate".split(), 2),
    },
    "terraform": {
        **dict.fromkeys("sg_https s3_versioning s3_public db_protect db_public log_retention route_default "
                        "output_secret kms_alias".split(), 2),
        **dict.fromkeys("s3_import sqs_import sqs_rename sqs_handover log_foreach".split(), 3),
        **dict.fromkeys("var_extract mod_reuse mod_variable ds_vpc ds_queue be_remote_state ws_new ws_cleanup ws_size drift_size pol_precondition".split(), 2),
        **dict.fromkeys("be_migrate log_import".split(), 3),
    },
}


def level(tech: str, keys: list[str]) -> str:
    mean = sum(WEIGHTS[tech].get(k, 1) for k in keys) / len(keys)
    return "easy" if mean <= 1 else "hard" if mean >= 2 else "medium"
