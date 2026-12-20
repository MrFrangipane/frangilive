import logging
import re
import subprocess

_logger = logging.getLogger(__name__)
_APLAY_CARD_RE = re.compile(r"^card\s+(\d+):\s+([^\s]+)\s+\[([^\]]+)\]", re.MULTILINE)

SAMPLE_RATE_HZ = 48000
# Periods per buffer by connection type: PCI interfaces keep up with 2, USB needs a third to avoid xruns.
PERIODS_PER_BUFFER = {"PCI": 2}
DEFAULT_PERIODS_PER_BUFFER = 3


class JackServer:
    """The JACK server (jackdbus), configured and (re)started with jack_control on the ALSA card found by aplay."""

    def __init__(self, jack_control_command: tuple[str, ...] = ("jack_control",)):
        self._jack_control_command = list(jack_control_command)

    def start(self, interface_name: str, buffer_size: int, driver: str, connection_type: str) -> str:
        """Returns the ALSA device the server runs on (e.g. `hw:1`)."""
        _logger.info("Detecting audio interface '%s'...", interface_name)
        hardware_name = self.detect_hardware_name(interface_name)
        _logger.info("Starting JACK server...")
        periods = PERIODS_PER_BUFFER.get(connection_type, DEFAULT_PERIODS_PER_BUFFER)
        try:
            self._run("stop")
            self._run("ds", driver)
            self._run("dps", "device", hardware_name)
            self._run("dps", "period", str(buffer_size))
            self._run("dps", "nperiods", str(periods))
            self._run("dps", "rate", str(SAMPLE_RATE_HZ))
            self._run("start")
        except Exception as e:
            _logger.error("Failed to start JACK server via jack_control: %s", e)
            raise
        return hardware_name

    def stop(self) -> None:
        try:
            self._run("stop")
        except Exception as e:
            _logger.warning("Failed to stop JACK server: %s", e)

    @staticmethod
    def detect_hardware_name(interface_name: str) -> str:
        """The first `aplay -l` card whose id or label contains `interface_name` (case-insensitive)."""
        output = subprocess.check_output(["aplay", "-l"], text=True)
        for card_number, card_id, card_label in _APLAY_CARD_RE.findall(output):
            if interface_name.lower() in card_id.lower() or interface_name.lower() in card_label.lower():
                hardware_name = f"hw:{card_number}"
                _logger.info("Detected audio interface '%s' as %s: %s [%s]",
                             interface_name, hardware_name, card_id, card_label)
                return hardware_name
        raise RuntimeError(f"Could not detect audio interface '{interface_name}' in aplay -l output:\n{output}")

    def _run(self, *args: str) -> bytes:
        command = [*self._jack_control_command, *args]
        try:
            return subprocess.check_output(command, stderr=subprocess.STDOUT)
        except subprocess.CalledProcessError as e:
            _logger.error("jack_control failed with exit code %s while running: %s\n%s",
                          e.returncode, " ".join(command), e.output.decode(errors="replace"))
            raise
