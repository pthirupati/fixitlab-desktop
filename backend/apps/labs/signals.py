import logging
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from .models import LabSession
from .provisioner.docker_provisioner import DockerProvisioner
from .provisioner.simulation import sim_store

logger = logging.getLogger(__name__)


@receiver(post_save, sender=LabSession)
def handle_lab_status_change(sender, instance, created, **kwargs):
    """Clean up Docker container when session ends. Uses update() to avoid recursive signal."""
    if created:
        return

    if instance.status in ["COMPLETED", "FAILED", "TERMINATED", "EXPIRED"]:
        _forget_sim_state(instance.id)

    if instance.status in ["FAILED", "TERMINATED", "EXPIRED"]:
        # "sim-" ids are simulated labs: there is no container to remove.
        if instance.container_id and not instance.container_id.startswith("sim-"):
            try:
                provisioner = DockerProvisioner()
                provisioner.terminate(instance.container_id, session_id=str(instance.id))
                logger.info(f"Terminated container for session {instance.id}")
            except Exception as e:
                logger.error(f"Failed to terminate container for session {instance.id}: {e}")


@receiver(post_delete, sender=LabSession)
def handle_lab_deleted(sender, instance, **kwargs):
    _forget_sim_state(instance.id)


def _forget_sim_state(session_id):
    """An ended lab keeps no durable simulator state."""
    try:
        sim_store.forget(session_id)
    except Exception:
        logger.warning("Could not delete simulator state for session %s", session_id, exc_info=True)
