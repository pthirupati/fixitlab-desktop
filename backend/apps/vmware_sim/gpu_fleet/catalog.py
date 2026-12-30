"""GPU facts per part, with where each was checked (2026-12-28). None means not confirmed, shown as "not modelled".

Sources:
  MIG    https://docs.nvidia.com/datacenter/tesla/mig-user-guide/latest/supported-mig-profiles.html (names, slices, counts
         for A100, H100, H200 and B300) and .../supported-gpus.html (no MIG on V100 or L40S).
         Numeric profile IDs (19, 20, 15, 14, 9, 5, 0) are the same on all of them, checked 2026-12-29 against
         `nvidia-smi mig -lgip` listings: H100 80GB and B300 in Scaleway's GPU docs source (github.com/scaleway/docs-content,
         pages/gpu/how-to/use-nvidia-mig-technology.mdx) and H200 in github.com/NVIDIA/mig-parted issue 120.
  NVLink https://developer.nvidia.com/blog/nvidia-hopper-architecture-in-depth/ (A100 12 x 25 GB/s, H100 18 links),
         https://docs.nvidia.com/health-validation/reference/checks/nvlink (H100 26.562 GB/s), L40S: nvidia.com/en-us/data-center/l40s
         https://docs.nvidia.com/reference-architectures/nvl72-ai-factory/components (18 links per GPU in a GB300 NVL72)
  H200   https://www.nvidia.com/en-us/data-center/h200/ and the HGX reference architecture (141 GB, 700 W SXM). The
         143771 MiB total and 3201 MHz memory clock are what `nvidia-smi` prints in outputs users have posted publicly
         (GitHub NVIDIA/cuda-samples issue 311, NVIDIA developer forums); no SXM datasheet states them.
  B300   https://docs.nvidia.com/reference-architectures/hgx-ai-factory/components (288 GB HBM3e). The GB300 MiB total
         is not confirmed (the nominal 288 x 1024 is used). The MIG guide's GB300 table (checked
         2026-12-29) is for the 252 GB GB300 of DGX Station (1g.31gb ... 7g.251gb); no table was found for the GB300 of an
         NVL72 tray, so the 288 GB profile names used for it here are unconfirmed.
  PCI    https://github.com/pciutils/pciids pci.ids: 10de:2330 H100 SXM5, 2335 H200 SXM, 3182 "GB110 [B300 SXM6 AC]",
         31c2 "GB110 [GB300]", 1af1 "GA100 [A100 NVSwitch]", 22a3 "GH100 [H100 NVSwitch]"
  MEM CLK V100 PCIe brief PB-08744-001 (877), A100 80GB PCIe brief (1512), L40S brief (9001); A100 SXM (1593) and H100 SXM
         (2619) from nvidia-smi output posted on NVIDIA's forums and GitHub, not from a datasheet
  Row remapping  https://docs.nvidia.com/deploy/a100-gpu-mem-error-mgmt/row-remapping.html (Ampere and later)
  NVSwitch       HGX A100: 6, HGX H100/H200: 4 (NVIDIA developer blog). PCI names of the A100 and H100 switches are in
                 pci.ids (rechecked 2026-12-29). pci.ids has no B300 NVSwitch entry: its name and count stay unconfirmed.
  Reset (AMD)    https://rocm.docs.amd.com/projects/amdsmi/en/latest/conceptual/gpu-reset-behavior.html: `amd-smi reset
                 --gpureset` gives no per-GPU containment guarantee inside an XGMI hive. This model resets one card and says so.
  MI300X https://www.amd.com/content/dam/amd/en/documents/instinct-tech-docs/data-sheets/amd-instinct-mi300x-data-sheet.pdf
         https://rocm.docs.amd.com/projects/amdsmi/en/latest/conceptual/partition.html
  MI325X https://www.amd.com/en/products/accelerators/instinct/mi300/mi325x.html (256 GB HBM3E, 1000 W)
  MI350X / MI355X  https://www.amd.com/en/products/accelerators/instinct/mi350.html (288 GB HBM3E; 1000 W air, 1400 W
         direct liquid). The gfx950 target name is from memory.

Temperature thresholds, idle power, power-limit minimums and maximums of B300/GB300, boost clocks of H200, B300 and GB300,
the B300 NVLink per-link rate and its CUDA compute capability are modelled or from memory, not datasheet values.
"""
from __future__ import annotations

# id -> (name, compute slices, memory slices, max instances)
def _mig(g1: str, g1x: str, g2: str, g3: str, g4: str, g7: str) -> dict:
    return {19: (g1, 1, 1, 7), 20: (g1 + "+me", 1, 1, 1), 15: (g1x, 1, 2, 4), 14: (g2, 2, 2, 3), 9: (g3, 3, 4, 2),
            5: (g4, 4, 4, 1), 0: (g7, 7, 8, 1)}


MIG_80GB = _mig("1g.10gb", "1g.20gb", "2g.20gb", "3g.40gb", "4g.40gb", "7g.80gb")
MIG_141GB = _mig("1g.18gb", "1g.35gb", "2g.35gb", "3g.71gb", "4g.71gb", "7g.141gb")
MIG_180GB = _mig("1g.23gb", "1g.45gb", "2g.45gb", "3g.90gb", "4g.90gb", "7g.180gb")
MIG_288GB = _mig("1g.34gb", "1g.67gb", "2g.67gb", "3g.135gb", "4g.135gb", "7g.269gb")

_A100_SWITCH = ("Bridge: NVIDIA Corporation GA100 [A100 NVSwitch] (rev a1)", 6)
_H100_SWITCH = ("Bridge: NVIDIA Corporation GH100 [H100 NVSwitch] (rev a1)", 4)

NVIDIA = {
    "a100-80": dict(name="NVIDIA A100-SXM4-80GB", mem=81920, pl_def=400, pl_min=100, pl_max=400, boost=1410, idle_w=62,
                    arch="Ampere", cc="8.0", slow_temp=85, shut_temp=92, hbm="HBM2e", pci_name="GA100 [A100 SXM4 80GB]",
                    nvlinks=12, nvlink_gbs="25", mem_clock=1593, mig=MIG_80GB, nvswitch=_A100_SWITCH),
    "h100-80": dict(name="NVIDIA H100 80GB HBM3", mem=81559, pl_def=700, pl_min=200, pl_max=700, boost=1980, idle_w=72,
                    arch="Hopper", cc="9.0", slow_temp=87, shut_temp=92, hbm="HBM3", pci_name="GH100 [H100 SXM5 80GB]",
                    nvlinks=18, nvlink_gbs="26.562", mem_clock=2619, mig=MIG_80GB, nvswitch=_H100_SWITCH),
    "h200-141": dict(name="NVIDIA H200", mem=143771, pl_def=700, pl_min=200, pl_max=700, boost=1980, idle_w=75,
                     arch="Hopper", cc="9.0", slow_temp=87, shut_temp=92, hbm="HBM3e", pci_name="GH100 [H200 SXM 141GB]",
                     nvlinks=18, nvlink_gbs="26.562", mem_clock=3201, mig=MIG_141GB, nvswitch=_H100_SWITCH),
    # 275040 MiB is what a DGX B300 reports (GPU feature discovery label in github.com/NVIDIA/k8s-device-plugin issue 1682,
    # user-posted). The power figures and the clocks are modelled (see the module notes).
    # HGX B200 SXM. MIG profile names are from the MIG guide's B200 180GB table (checked 2026-12-30) and the PCI name from
    # pci.ids (10de:2901). The MiB total, the 1000 W limit and compute capability 10.0 are from memory.
    "b200-180": dict(name="NVIDIA B200", mem=183359, pl_def=1000, pl_min=400, pl_max=1000, boost=2100, idle_w=110,
                     arch="Blackwell", cc="10.0", slow_temp=87, shut_temp=92, hbm="HBM3e", pci_name="GB100 [B200]",
                     nvlinks=18, nvlink_gbs="50", mem_clock=None, mig=MIG_180GB, nvswitch=None),
    "b300-288": dict(name="NVIDIA B300", mem=275040, pl_def=1100, pl_min=400, pl_max=1100, boost=2000, idle_w=140,
                     arch="Blackwell Ultra", cc="10.3", slow_temp=87, shut_temp=92, hbm="HBM3e",
                     pci_name="GB110 [B300 SXM6 AC]", nvlinks=18, nvlink_gbs="50", mem_clock=None, mig=MIG_288GB, nvswitch=None),
    "gb300-288": dict(name="NVIDIA GB300", mem=288 * 1024, pl_def=1400, pl_min=400, pl_max=1400, boost=2000, idle_w=160,
                      arch="Blackwell Ultra", cc="10.3", slow_temp=87, shut_temp=92, hbm="HBM3e", pci_name="GB110 [GB300]",
                      nvlinks=18, nvlink_gbs="50", mem_clock=None, mig=MIG_288GB, nvswitch=None),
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

_AMD_PARTS = {"SPX": 1, "DPX": 2, "QPX": 4, "CPX": 8}

AMD = {
    "mi300x": dict(name="AMD Instinct MI300X", mem_gb=192, hbm="HBM3", tbp_w=750, isa="gfx942", form="OAM", cooling="air",
                   compute_partitions=_AMD_PARTS, memory_partitions=("NPS1", "NPS2", "NPS4")),
    "mi325x": dict(name="AMD Instinct MI325X", mem_gb=256, hbm="HBM3E", tbp_w=1000, isa="gfx942", form="OAM", cooling="air",
                   compute_partitions=_AMD_PARTS, memory_partitions=("NPS1", "NPS2", "NPS4")),
    "mi350x": dict(name="AMD Instinct MI350X", mem_gb=288, hbm="HBM3E", tbp_w=1000, isa="gfx950", form="OAM", cooling="air",
                   compute_partitions=_AMD_PARTS, memory_partitions=("NPS1", "NPS2", "NPS4")),
    "mi355x": dict(name="AMD Instinct MI355X", mem_gb=288, hbm="HBM3E", tbp_w=1400, isa="gfx950", form="OAM", cooling="liquid",
                   compute_partitions=_AMD_PARTS, memory_partitions=("NPS1", "NPS2", "NPS4")),
}

# Server and rack platforms. `psus` is (fitted, needed for full speed, kW each); None means not confirmed.
# Sources: DGX H100/H200 user guide (8U, 10.2 kW, six 3.3 kW PSUs, 4+2); DGX B300 user guide (10U, 14.5 kW, twelve PSUs,
# N+N); Dell XE9680 spec sheet (6U) and XE9780 product page (10U, air); NVL72 reference architecture (18 compute trays of
# 4 GPUs and 2 Grace CPUs, 9 NVLink switch trays of 2 ASICs, eight 33 kW power shelves of six 5.5 kW PSUs, up to 142 kW,
# liquid cooled). NOT CONFIRMED (from memory): Dell PSU counts and ratings, iDRAC10 on the XE9780, and every figure of the
# generic HGX / Instinct partner servers.
PLATFORMS = {
    "dgx-h200": dict(vendor="NVIDIA", model="DGX H200", u=8, gpu="h200-141", gpus=8, psus=(6, 4, 3.3), max_kw=10.2,
                     bmc="DGX BMC", cooling="air", nics=8, confirmed=True),
    "dgx-b300": dict(vendor="NVIDIA", model="DGX B300", u=10, gpu="b300-288", gpus=8, psus=(12, 6, 3.2), max_kw=14.5,
                     bmc="DGX BMC", cooling="air", nics=8, confirmed=True),
    "xe9680-h200": dict(vendor="Dell", model="PowerEdge XE9680 (HGX H200 8-GPU)", u=6, gpu="h200-141", gpus=8,
                        psus=(6, 3, 2.8), max_kw=10.2, bmc="iDRAC9", cooling="air", nics=8, confirmed=False),
    "xe9680-mi300x": dict(vendor="Dell", model="PowerEdge XE9680 (MI300X 8-GPU)", u=6, gpu="mi300x", gpus=8,
                          psus=(6, 3, 2.8), max_kw=10.0, bmc="iDRAC9", cooling="air", nics=8, confirmed=False),
    "xe9780-b300": dict(vendor="Dell", model="PowerEdge XE9780 (HGX B300 8-GPU)", u=10, gpu="b300-288", gpus=8,
                        psus=(12, 6, 3.2), max_kw=14.5, bmc="iDRAC10", cooling="air", nics=8, confirmed=False),
    "mi355x-server": dict(vendor="AMD partner", model="8 x MI355X liquid-cooled server", u=8, gpu="mi355x", gpus=8,
                          psus=(8, 4, 3.3), max_kw=14.0, bmc="OpenBMC", cooling="liquid", nics=8, confirmed=False),
    "gb300-tray": dict(vendor="NVIDIA", model="GB300 NVL72 compute tray", u=1, gpu="gb300-288", gpus=4, psus=(0, 0, 0),
                       max_kw=7.0, bmc="tray BMC", cooling="liquid", nics=4, confirmed=True),
}

NVL72 = dict(compute_trays=18, gpus_per_tray=4, grace_per_tray=2, switch_trays=9, asics_per_switch_tray=2,
             power_shelves=8, shelf_kw=33.0, psus_per_shelf=6, psu_kw=5.5, max_kw=142.0, cooling="liquid")
