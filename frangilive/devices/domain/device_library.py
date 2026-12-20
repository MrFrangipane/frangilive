from dataclasses import dataclass, field

from .device import Device


@dataclass
class DeviceLibrary:
    name: str
    devices: list[Device] = field(default_factory=list)

    def __post_init__(self):
        self._devices_index = {device.name: device for device in self.devices}

    def get_device(self, name: str) -> Device | None:
        return self._devices_index.get(name)

    @property
    def devices_with_midi(self) -> list[Device]:
        return [i for i in self.devices if i.has_midi]

    @property
    def devices_with_output(self) -> list[Device]:
        return [i for i in self.devices if i.outputs]

    @property
    def devices_with_input(self) -> list[Device]:
        return [i for i in self.devices if i.inputs]
