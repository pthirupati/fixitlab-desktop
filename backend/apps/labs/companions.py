"""Which companion consoles a running lab should offer (the LabRunner reads these flags from the session payload)."""
from __future__ import annotations


def has_vcenter(scenario) -> bool:
    """True when this lab's vCenter holds something of the lab: the ticket links VMware, its datastores are backed
    by the lab's storage array or protected by its CommCell, or its Lab Server is a virtual machine there."""
    if scenario is None:
        return False
    if bool(getattr(scenario, "vmware_link", False)):
        return True
    slug = getattr(scenario, "slug", "") or ""
    try:
        from apps.vmware_sim import fabric, fabric_cv, fabric_dell
        if fabric.linked(slug) or fabric_dell.linked(slug) or fabric_cv.linked(slug):
            return True
        from apps.labs import crosstech
        if crosstech.has_lab(slug):  # its consoles hold the ticket's own objects, not a mirrored Lab Server
            return False
        from apps.labs.provisioner.simulation.hosting_persona import resolve_host_platform
        tech = getattr(getattr(scenario, "technology", None), "slug", "") or ""
        sim_type = getattr(scenario, "simulation_type", "") or ""
        return tech != "vmware" and resolve_host_platform(sim_type, slug, tech_slug=tech) == "vmware"
    except Exception:
        return False
