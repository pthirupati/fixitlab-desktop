"""Power-control labs: MAAS cannot power a machine on, so commissioning fails before it ever reaches PXE."""

from __future__ import annotations

from . import baremetal_physical as P
from .baremetal_labs import (LABS, VAULT_ADMIN, VAULT_MAAS, all_commissioned, bystander, failed_commission, node,
                             power_ok, ready, untouched)

_LIMITS = [
    "A model of MAAS 3.x power control and IPMI 2.0, not a real BMC: the ipmitool in this console implements chassis power, "
    "bootdev, lan print, user, channel getaccess/setaccess, sel, sdr and mc info only.",
    "Commissioning takes seconds and its scripts are simulated; the outcome is decided by the power and PXE path.",
]


# ── bm-commission-bmc-credentials ────────────────────────────────────────────

def _creds_setup(state: dict) -> None:
    P.init_world(state)
    n1 = P.make_machine(state, 1, "gpu-node-01", power_pass=VAULT_MAAS, pool="gpu", gpu=True)
    ready(state, n1, pool="gpu")
    bystander(n1)
    n2 = P.make_machine(state, 2, "gpu-node-02", power_pass=VAULT_MAAS, pool="default", gpu=True)
    n2["power_params"]["power_pass"] = "Maas-Old-0126"  # the password before the 2026-10-24 rotation
    failed_commission(n2, "Failed to power on node: RMCP+ status: unauthorized password")


def _creds_power(state: dict):
    m = node(state, "gpu-node-02")
    ok, why = P.power_check(state, m)
    if not ok:
        return False, f"MAAS still cannot control power on gpu-node-02: {why}"
    return True, ""


def _creds_commissioned(state: dict):
    if not _creds_power(state)[0]:
        return False, "fix the power parameters first: MAAS must be able to power the node before it can commission"
    return all_commissioned("gpu-node-02")(state)


def _creds_pool(state: dict):
    ok, why = _creds_commissioned(state)
    if not ok:
        return False, why
    m = node(state, "gpu-node-02")
    if m["pool"] != "gpu" or m["power"] != "off":
        return False, "move the commissioned node into the gpu resource pool (it should be powered off and Ready)"
    return True, ""


def _creds_own_account(state: dict):
    pp = node(state, "gpu-node-02")["power_params"]
    if pp["power_user"] != "maas" or pp["power_type"] != "ipmi":
        return False, "MAAS must keep using its own `maas` BMC account over IPMI, not the shared administrator account"
    return True, ""


LABS.register(
    "bm-commission-bmc-credentials",
    title="gpu-node-02 Fails Commissioning After a BMC Password Rotation",
    ticket=("gpu-node-02 sits in Failed commissioning with `Failed to power on node`. Security rotated the `maas` BMC account on "
            f"2026-10-24 (new password `{VAULT_MAAS}`, vault entry dc1/rack-a/bmc-maas). Restore MAAS power control with MAAS's own "
            "account, commission the node and put it in the gpu pool."),
    setup=_creds_setup,
    tasks=[
        ("power", "MAAS can authenticate to gpu-node-02's BMC and query power",
         "Machine > Configuration > Power configuration: enter the rotated password for the maas account, save, then press Check power "
         "until it reports OK. The failure text names the cause.", _creds_power),
        ("commission", "gpu-node-02 finishes commissioning and is Ready",
         "Commission the node again from its page once Check power is green; wait for the progress bar to finish.", _creds_commissioned),
        ("pool", "gpu-node-02 is in the gpu resource pool, Ready and powered off",
         "Set the pool to gpu from the machine list or its Configuration tab.", _creds_pool),
    ],
    constraints=[_creds_own_account, untouched("gpu-node-01")],
    limitations=_LIMITS + ["The password lives in the ticket text because there is no vault in the simulator."],
)


# ── bm-ipmi-user-privilege ───────────────────────────────────────────────────

def _priv_setup(state: dict) -> None:
    P.init_world(state)
    n1 = P.make_machine(state, 1, "gpu-node-01", power_pass=VAULT_MAAS, pool="gpu", gpu=True)
    ready(state, n1, pool="gpu")
    bystander(n1)
    n3 = P.make_machine(state, 3, "gpu-node-03", power_pass=VAULT_MAAS, gpu=True, privilege_level="ADMIN")
    maas = P.bmc_user(n3["bmc"], "maas")
    maas.update(priv=2, ipmi=False)  # a hardening sweep demoted the account and closed IPMI messaging
    n3["power_params"]["power_pass"] = VAULT_MAAS
    failed_commission(n3, "Failed to power on node: Insufficient privilege level")


def _acct(state: dict):
    u = P.bmc_user(node(state, "gpu-node-03")["bmc"], "maas")
    if not u or not u["enabled"]:
        return False, "the maas BMC account is missing or disabled"
    if not u["ipmi"]:
        return False, "IPMI messaging is still disabled for the maas account (channel access)"
    if u["priv"] != 3:
        return False, f"the maas account is {P.PRIV_NAME.get(u['priv'])}: MAAS needs OPERATOR, no more and no less"
    return True, ""


def _priv_params(state: dict):
    ok, why = _acct(state)
    if not ok:
        return False, "fix the BMC account first: " + why
    m = node(state, "gpu-node-03")
    if m["power_params"]["privilege_level"].upper() != "OPERATOR":
        return False, ("MAAS requests the ADMIN privilege level but the account is OPERATOR: set the power parameter "
                       "Privilege level to Operator")
    ok, why = P.power_check(state, m)
    return (True, "") if ok else (False, f"Check power still fails: {why}")


def _priv_commissioned(state: dict):
    if not _priv_params(state)[0]:
        return False, "MAAS cannot power the node yet: fix the BMC account and MAAS power parameters first"
    return all_commissioned("gpu-node-03")(state)


def _least_privilege(state: dict):
    bmc = node(state, "gpu-node-03")["bmc"]
    maas, adm, anon = P.bmc_user(bmc, "maas"), P.bmc_user(bmc, "admin"), bmc["users"][0]
    if maas and maas["priv"] > 3:
        return False, "the maas account was given ADMINISTRATOR: least privilege says OPERATOR is enough for power control"
    if not adm or adm["priv"] != 4 or adm["pw"] != VAULT_ADMIN or not adm["enabled"]:
        return False, "the BMC administrator account was changed"
    if anon["enabled"]:
        return False, "the anonymous BMC user (id 1) was enabled"
    return True, ""


LABS.register(
    "bm-ipmi-user-privilege",
    title="MAAS Cannot Power gpu-node-03: Insufficient IPMI Privilege",
    ticket=("Commissioning gpu-node-03 fails with `Insufficient privilege level`. A BMC hardening sweep demoted the `maas` account (id 3) "
            "and turned off IPMI messaging for it. MAAS must power the node with that account at OPERATOR privilege: least "
            f"privilege, so do not make it an administrator. Admin access: user `admin`, password `{VAULT_ADMIN}`, BMC 10.20.0.103. "
            "Then commission the node."),
    setup=_priv_setup,
    tasks=[
        ("account", "The maas BMC account is enabled, can use IPMI messaging and has OPERATOR privilege",
         "In the IPMI console run: ipmitool -I lanplus -H 10.20.0.103 -U admin -P <admin password> user list , then "
         "channel setaccess 1 3 callin=on ipmi=on link=on privilege=3 (user 3 is maas; privilege 3 is OPERATOR).", _acct),
        ("params", "MAAS requests the OPERATOR level and Check power succeeds",
         "Machine > Configuration > Power configuration: privilege level Operator, save, Check power.", _priv_params),
        ("commission", "gpu-node-03 finishes commissioning and is Ready",
         "Commission the node and wait for it to finish.", _priv_commissioned),
    ],
    constraints=[_least_privilege, untouched("gpu-node-01")],
    limitations=_LIMITS + ["Real BMC vendors differ in how user privilege and channel access interact; here the account needs "
                           "`ipmi=on`, `callin=on` and privilege at or above the level MAAS requests."],
)


# ── bm-power-type-mismatch ───────────────────────────────────────────────────

def _type_setup(state: dict) -> None:
    P.init_world(state)
    n0 = P.make_machine(state, 9, "rack-c-00", power_pass=VAULT_MAAS)
    ready(state, n0)
    bystander(n0)
    a = P.make_machine(state, 1, "rack-c-01", power_type="manual", power_address="", power_pass=VAULT_MAAS,
                       bmc_overrides={"vendor": "Supermicro"})
    a["power_params"].update(power_user="", power_pass="")
    b = P.make_machine(state, 2, "rack-c-02", power_pass=VAULT_MAAS,
                       bmc_overrides={"protocols": ["redfish"], "lan_enabled": False, "vendor": "Dell iDRAC9"})
    b["power_params"]["power_pass"] = VAULT_MAAS  # configured as ipmi: this BMC only answers Redfish


def _type_a(state: dict):
    return power_ok("rack-c-01", "ipmi")(state)


def _type_b(state: dict):
    return power_ok("rack-c-02", "redfish")(state)


def _type_done(state: dict):
    if not (_type_a(state)[0] and _type_b(state)[0]):
        return False, "both machines must be under MAAS power control before they can commission"
    return all_commissioned("rack-c-01", "rack-c-02")(state)


def _ipmi_stays_off(state: dict):
    b = node(state, "rack-c-02")["bmc"]
    if b["lan_enabled"] or b["protocols"] != ["redfish"]:
        return False, "IPMI over LAN was enabled on the iDRAC: policy keeps it off, use Redfish"
    return True, ""


LABS.register(
    "bm-power-type-mismatch",
    title="Two New Machines Cannot Be Powered: Wrong MAAS Power Type",
    ticket=("rack-c-01 (BMC 10.20.0.101, Supermicro, IPMI 2.0) and rack-c-02 (BMC 10.20.0.102, Dell iDRAC9, Redfish only: IPMI over "
            f"LAN is disabled by policy and must stay off) enlisted by PXE. Both use the `maas` BMC account, password `{VAULT_MAAS}`. "
            "rack-c-01 was left on the `manual` power type, rack-c-02 was set to `ipmi`. Fix each machine's power type and commission both."),
    setup=_type_setup,
    tasks=[
        ("ipmi", "rack-c-01 is configured with the ipmi power type and Check power succeeds",
         "Configuration > Power configuration: type ipmi, address 10.20.0.101, user maas, the password, driver LAN_2_0, "
         "privilege Operator. Check power.", _type_a),
        ("redfish", "rack-c-02 is configured with the redfish power type and Check power succeeds",
         "The iDRAC refuses IPMI over LAN: choose the redfish power type with the BMC address 10.20.0.102 and the same account.", _type_b),
        ("commission", "Both machines finish commissioning and are Ready",
         "Commission rack-c-01 and rack-c-02 once Check power passes for both.", _type_done),
    ],
    constraints=[_ipmi_stays_off, untouched("rack-c-00")],
    limitations=_LIMITS + ["Only the ipmi, redfish and manual power types have behaviour here; amt, virsh and webhook always fail the power check."],
)
