"""Technology tracks added after the Linux labs: each module builds graded labs on the simulated host and registers them
into `linux_labs.LABS`, so provisioning, the per-task checks and grading are the ones those labs already use.
Imported once from the end of linux_labs.py."""
from . import git_labs  # noqa: F401
from . import redis_labs  # noqa: F401
from . import hpc_labs  # noqa: F401
from . import msg_labs  # noqa: F401
from . import sec_labs  # noqa: F401
from . import platform_labs  # noqa: F401
from . import prod_aiinfra  # noqa: F401
from . import prod_aiml  # noqa: F401
from . import prod_amd  # noqa: F401
from . import prod_aws  # noqa: F401
from . import prod_azure  # noqa: F401
from . import prod_baremetal  # noqa: F401
from . import prod_commvault  # noqa: F401
from . import prod_dellemc  # noqa: F401
from . import prod_gcp  # noqa: F401
from . import prod_gpu  # noqa: F401
from . import prod_linux  # noqa: F401
from . import prod_netapp  # noqa: F401
from . import prod_networking  # noqa: F401
from . import prod_openstack  # noqa: F401
from . import prod_rhel  # noqa: F401
from . import prod_terraform  # noqa: F401
from . import prod_vmware  # noqa: F401
