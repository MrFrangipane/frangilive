from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device import Device
from frangilive.devices.domain.device_library import DeviceLibrary

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PortDefaultsSnapshot:
    inputs: tuple[tuple[str, str], ...] = ()  # (device name, port name)
    outputs: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"inputs": dict(self.inputs), "outputs": dict(self.outputs)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PortDefaultsSnapshot:
        return cls(inputs=tuple((str(d), str(p)) for d, p in data.get("inputs", {}).items()),
                   outputs=tuple((str(d), str(p)) for d, p in data.get("outputs", {}).items()))


@dataclass
class PortDefaults:
    """
    The default ports chosen in this project, per device: the port a drag starts from or lands on. A device
    without a choice falls back to the rig's default (devices.json).
    """
    inputs: dict[str, str] = field(default_factory=dict)  # Device name -> port name
    outputs: dict[str, str] = field(default_factory=dict)

    def default_input(self, device: Device) -> AudioPort | None:
        name = self.inputs.get(device.name)
        return device.get_input(name) if name is not None else device.get_default_input()

    def default_output(self, device: Device) -> AudioPort | None:
        name = self.outputs.get(device.name)
        return device.get_output(name) if name is not None else device.get_default_output()

    def set_input(self, device: Device, port_name: str) -> None:
        """Raises ValueError when the device has no such input."""
        self.inputs[device.name] = device.get_input(port_name).name

    def set_output(self, device: Device, port_name: str) -> None:
        """Raises ValueError when the device has no such output."""
        self.outputs[device.name] = device.get_output(port_name).name

    def to_snapshot(self) -> PortDefaultsSnapshot:
        return PortDefaultsSnapshot(tuple(self.inputs.items()), tuple(self.outputs.items()))

    @classmethod
    def from_snapshot(cls, snapshot: PortDefaultsSnapshot, library: DeviceLibrary) -> PortDefaults:
        """Choices on devices or ports no longer in the rig are skipped with a warning."""
        defaults = cls()
        for pairs, setter in ((snapshot.inputs, defaults.set_input), (snapshot.outputs, defaults.set_output)):
            for device_name, port_name in pairs:
                device = library.get_device(device_name)
                try:
                    if device is None:
                        raise ValueError(f"device '{device_name}' not found in library '{library.name}'")
                    setter(device, port_name)
                except ValueError as e:
                    _logger.warning("Skipping default port: %s", e)
        return defaults
