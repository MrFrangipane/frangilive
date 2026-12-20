import logging
import subprocess
import time

_logger = logging.getLogger(__name__)

# Time for Overwitch to register its JACK clients after a restart, so the first wiring pass finds most ports
# (the wiring worker connects the rest later).
OVERWITCH_SETTLE_S = 1.0


class OverwitchService:
    """Overwitch (Elektron Overbridge devices as JACK clients), run as a systemd user service."""

    def __init__(self, unit: str = "overwitch"):
        self._unit = unit

    def restart(self) -> None:
        """Must follow a JACK server (re)start. A failure is logged, not raised: the rest of the rig still works."""
        _logger.info("Starting Overwitch...")
        try:
            subprocess.check_output(["systemctl", "--user", "restart", self._unit])
            time.sleep(OVERWITCH_SETTLE_S)
        except Exception as e:
            _logger.warning("Failed to start overwitch: %s", e)
