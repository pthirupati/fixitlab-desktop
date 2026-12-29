"""GPU Feature Discovery and the AMD GPU Operator."""
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_labs_gpu2 as gpu2
from tests.k8s_lab_case import LOCMEM_CACHE, LabChecks

GFD, AMD = "k8s-gpu-feature-discovery-scheduling", "k8s-amd-gpu-operator"

_JOB = gpu2._job("train-h100", gpu2._CUDA, "nvidia.com/gpu", "nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3")
_CONFIG = gpu2._DEVICE_CONFIG.replace("amd-vgpu", "amd-gpu").replace("enableNodeLabeller: false", "enableNodeLabeller: true")
_INSTALL = ["helm repo add rocm https://rocm.github.io/gpu-operator",
            "helm install amd-gpu-operator rocm/gpu-operator-charts -n kube-amd-gpu --create-namespace"]

FIX = {
    GFD: ["helm upgrade gpu-operator -n gpu-operator nvidia/gpu-operator", "kubectl delete job train-h100",
          ("write", "jobs/train-h100.yaml", _JOB), "kubectl apply -f jobs/train-h100.yaml"],
    AMD: [*_INSTALL, ("write", "amd/deviceconfig.yaml", _CONFIG), "kubectl apply -f amd/deviceconfig.yaml"],
}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sGpuOperatorLabTests(LabChecks, SimpleTestCase):
    SLUGS = list(FIX)
    FIX = FIX

    def test_device_config_is_unknown_until_the_chart_is_installed(self):
        sid = self.start(AMD)
        self.run_cmds(sid, [])
        from apps.vmware_sim import k8s_engine as ke
        res = ke.run_command(sid, "kubectl apply -f amd/deviceconfig.yaml")
        self.assertIn('no matches for kind "DeviceConfig"', res["output"])

    def test_labels_and_gpus_go_with_the_device_config(self):
        sid = self.start(AMD)
        self.run_cmds(sid, FIX[AMD])
        self.assertIn("amd.com/gpu.product-name=Instinct_MI300X", self.output(sid, "kubectl describe node gpu-worker-1"))
        self.run_cmds(sid, ["kubectl delete deviceconfig deviceconfig -n kube-amd-gpu"])
        self.assertNotIn("product-name", self.output(sid, "kubectl describe node gpu-worker-1"))

    def test_nvidia_labels_name_each_model(self):
        sid = self.start(GFD)
        self.run_cmds(sid, FIX[GFD][:1])
        self.assertIn("nvidia.com/gpu.product=NVIDIA-A100-SXM4-80GB", self.output(sid, "kubectl describe node gpu-worker-1"))
        self.assertIn("nvidia.com/gpu.product=NVIDIA-H100-80GB-HBM3", self.output(sid, "kubectl describe node gpu-worker-2"))
