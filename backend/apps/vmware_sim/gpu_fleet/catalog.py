"""GPU facts per part, with where each was checked (2026-12-28). None means not confirmed, shown as "not modelled".

Sources:
  MIG    https://docs.nvidia.com/datacenter/tesla/mig-user-guide/latest/supported-mig-profiles.html (names, slices, counts)
         https://docs.nvidia.com/datacenter/tesla/mig-user-guide/latest/supported-gpus.html (no MIG on V100 or L40S)
         Profile IDs are those of the A100 sample output in the MIG guide's getting-started page; not separately confirmed
         for H100 or H200.
  NVLink https://developer.nvidia.com/blog/nvidia-hopper-architecture-in-depth/ (A100 12 x 25 GB/s, H100 18 links),
         https://docs.nvidia.com/health-validation/reference/checks/nvlink (H100 26.562 GB/s), L40S: nvidia.com/en-us/data-center/l40s
  H200   https://www.nvidia.com/en-us/data-center/h200/ (141 GB, 700 W SXM, 900 GB/s NVLink)
  MEM CLK V100 PCIe brief PB-08744-001 (877), A100 80GB PCIe brief (1512), L40S brief (9001); A100 SXM (1593) and H100 SXM
         (2619) from nvidia-smi output posted on NVIDIA's forums and GitHub, not from a datasheet
  Row remapping  https://docs.nvidia.com/deploy/a100-gpu-mem-error-mgmt/row-remapping.html (Ampere and later)
  NVSwitch       HGX A100: 6, HGX H100: 4 (NVIDIA developer blog); PCI names from pci-ids.ucw.cz (10de:1af1, 10de:22a3)
  MI300X https://www.amd.com/content/dam/amd/en/documents/instinct-tech-docs/data-sheets/amd-instinct-mi300x-data-sheet.pdf
         https://rocm.docs.amd.com/projects/amdsmi/en/latest/conceptual/partition.html

Temperature thresholds, idle power, power-limit minimums and the H200 boost clock are modelled, not datasheet values.
"""
from __future__ import annotations

# id -> (name, compute slices, memory slices, max instances)
def _mig(g1: str, g1x: str, g2: str, g3: str, g4: str, g7: str) -> dict:
    return {19: (g1, 1, 1, 7), 20: (g1 + "+me", 1, 1, 1), 15: (g1x, 1, 2, 4), 14: (g2, 2, 2, 3), 9: (g3, 3, 4, 2),
            5: (g4, 4, 4, 1), 0: (g7, 7, 8, 1)}


MIG_80GB = _mig("1g.10gb", "1g.20gb", "2g.20gb", "3g.40gb", "4g.40gb", "7g.80gb")
MIG_141GB = _mig("1g.18gb", "1g.35gb", "2g.35gb", "3g.71gb", "4g.71gb", "7g.141gb")

_A100_SWITCH = ("Bridge: NVIDIA Corporation GA100 [A100 NVSwitch] (rev a1)", 6)
_H100_SWITCH = ("Bridge: NVIDIA Corporation GH100 [H100 NVSwitch] (rev a1)", 4)

NVIDIA = {
    "a100-80": dict(name="NVIDIA A100-SXM4-80GB", mem=81920, pl_def=400, pl_min=100, pl_max=400, boost=1410, idle_w=62,
                    arch="Ampere", cc="8.0", slow_temp=85, shut_temp=92, hbm="HBM2e", pci_name="GA100 [A100 SXM4 80GB]",
                    nvlinks=12, nvlink_gbs="25", mem_clock=1593, mig=MIG_80GB, nvswitch=_A100_SWITCH),
    "h100-80": dict(name="NVIDIA H100 80GB HBM3", mem=81559, pl_def=700, pl_min=200, pl_max=700, boost=1980, idle_w=72,
                    arch="Hopper", cc="9.0", slow_temp=87, shut_temp=92, hbm="HBM3", pci_name="GH100 [H100 SXM5 80GB]",
                    nvlinks=18, nvlink_gbs="26.562", mem_clock=2619, mig=MIG_80GB, nvswitch=_H100_SWITCH),
    # mem is the nominal 141 GB in MiB: the exact figure the driver reports is not confirmed.
    "h200-141": dict(name="NVIDIA H200", mem=141 * 1024, pl_def=700, pl_min=200, pl_max=700, boost=1980, idle_w=75,
                     arch="Hopper", cc="9.0", slow_temp=87, shut_temp=92, hbm="HBM3e", pci_name="GH100 [H200 SXM 141GB]",
                     nvlinks=18, nvlink_gbs="26.562", mem_clock=None, mig=MIG_141GB, nvswitch=_H100_SWITCH),
    # No NVLink bridge is modelled on the PCIe cards, so they show no links.
    "a100-pcie-80": dict(name="NVIDIA A100 80GB PCIe", mem=81920, pl_def=300, pl_min=150, pl_max=300, boost=1410, idle_w=48,
                         arch="Ampere", cc="8.0", slow_temp=85, shut_temp=92, hbm="HBM2e", pci_name="GA100 [A100 PCIe 80GB]",
                         nvlinks=0, nvlink_gbs=None, mem_clock=1512, mig=MIG_80GB, nvswitch=None),
    "v100-pcie-32": dict(name="Tesla V100-PCIE-32GB", mem=32510, pl_def=250, pl_min=100, pl_max=250, boost=1380, idle_w=40,
                         arch="Volta", cc="7.0", slow_temp=87, shut_temp=92, hbm="HBM2",
                         pci_name="GV100GL [Tesla V100 PCIe 32GB]", nvlinks=0, nvlink_gbs=None, mem_clock=877, mig=None, nvswitch=None),
    "l40s": dict(name="NVIDIA L40S", mem=46068, pl_def=350, pl_min=200, pl_max=350, boost=2520, idle_w=36,
                 arch="Ada Lovelace", cc="8.9", slow_temp=88, shut_temp=95, hbm="GDDR6", pci_name="AD102GL [L40S]",
                 nvlinks=0, nvlink_gbs=None, mem_clock=9001, mig=None, nvswitch=None),
}

AMD = {
    "mi300x": dict(name="AMD Instinct MI300X", mem_gb=192, hbm="HBM3", tbp_w=750, isa="gfx942", form="OAM",
                   compute_partitions={"SPX": 1, "DPX": 2, "QPX": 4, "CPX": 8}, memory_partitions=("NPS1", "NPS2", "NPS4")),
}
