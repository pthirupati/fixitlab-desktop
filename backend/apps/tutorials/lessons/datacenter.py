"""Datacenter: reaching a powered-off server through its management controller."""
from __future__ import annotations

from .base import Lesson, quiz, run, task


def _off(env):
    env.engine._power_state = "off"  # noqa: SLF001


def _on(env):
    return env.engine._power_state == "on", "The chassis is still off."  # noqa: SLF001


BMC = Lesson(
    slug="datacenter-bmc-power", tech="Datacenter", title="The server is off: use the management controller", level="beginner", minutes=10,
    summary="Check chassis power, sensors and hardware identity, then power the server on.",
    simple="A server has a small separate computer, the BMC, that stays on and can switch the main one on or off.",
    analogy="A caretaker with a key who lives in the building even when the office is closed.",
    why="Nobody wants to drive to a datacenter to press a button. The BMC also tells you why the server is down.",
    words=(("BMC", "management controller"), ("IPMI", "a protocol to talk to it"), ("FRU", "replaceable part and its serial number")),
    diagram="flowchart LR\n  you -->|management network| bmc[\"BMC\"]\n  bmc -->|power control| host[\"server\"]\n  bmc --> sensors[\"sensors\"]",
    parts=(("BMC", "remote control and sensors", "only hands on site can help"), ("management network", "separate path", "no access when the host is down"),
           ("sensors", "temperature, fans, power", "faults are invisible")),
    failures=(("Cannot reach the BMC", "check the management network", "fix the network or go on site"),
              ("Powers off again", "read the event log and sensors", "fix heat or power before retrying"),
              ("Wrong server", "compare the serial number", "check FRU data before acting")),
    real_world="Check the serial number against the ticket before any power action. This lesson's BMC is a model, not real hardware.",
    setup=_off, sim_type="baremetal",
    steps=(
        run("power", "Is it on?", "Ask for the chassis power state.", ["ipmitool power status"], [r"ipmitool\s+.*power\s+status"],
            how="The chassis is off, but the BMC answers."),
        run("identify", "Is it the right server?", "Read the FRU data and the sensors.", ["ipmitool fru", "ipmitool sensor"],
            [r"ipmitool\s+.*fru", r"ipmitool\s+.*sensor"], how="Match the serial number and check temperatures."),
        task("on", "Power it on", "Turn the chassis on.", _on, ["ipmitool power on"], ["ipmitool power on"]),
        quiz("quiz", "Check your understanding", "Why is the BMC on a separate network?",
             ["It is faster", "So it stays reachable and isolated when the server or its network fails", "To use less power", "For DNS"], 1,
             "Management access must not depend on the thing being managed."),
    ),
)

LESSONS = (BMC,)
