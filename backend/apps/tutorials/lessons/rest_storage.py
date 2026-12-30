"""Further lessons so that every level of the storage tracks has at least three."""
from __future__ import annotations

from . import rest_storage_azure, rest_storage_commvault, rest_storage_dellemc, rest_storage_gcp, rest_storage_netapp, rest_storage_nmap, rest_storage_shell, rest_storage_wireshark

_PARTS = (rest_storage_nmap, rest_storage_wireshark, rest_storage_shell, rest_storage_netapp, rest_storage_dellemc, rest_storage_commvault, rest_storage_azure, rest_storage_gcp)

# tracks this module completes: the depth test asks for three lessons at every level of each
DEEPENED: tuple = ("Nmap", "Wireshark", "Shell scripting", "NetApp", "Dell EMC", "Commvault", "Azure", "GCP")
# (lesson, task, commands that write the expected answer without looking at anything)
ANSWER_ONLY: tuple = tuple(entry for part in _PARTS for entry in part.ANSWER_ONLY)
LESSONS: tuple = tuple(one for part in _PARTS for one in part.LESSONS)
