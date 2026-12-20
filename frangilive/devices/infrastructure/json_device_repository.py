import json
from importlib.resources import as_file, files

from frangilive.devices.domain.device import Device
from frangilive.devices.domain.audio_port import AudioPort
from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.devices.domain.midi_port import MidiPort
from frangilive.devices.interfaces.device_repository import DeviceRepository


class JsonDeviceRepository(DeviceRepository):
    def load_library(self) -> DeviceLibrary:
        resource_path = files("frangilive.resources").joinpath("devices.json")
        with as_file(resource_path) as p, open(p, "r") as f:
            data = json.load(f)

        devices = []
        # "audio_instruments": files generated before the rename to Device
        for device_data in data.get("devices", data.get("audio_instruments", [])):
            inputs = [AudioPort(name=p["name"], left=p["left"], right=p.get("right")) for p in device_data.get("inputs", [])]
            outputs = [AudioPort(name=p["name"], left=p["left"], right=p.get("right")) for p in device_data.get("outputs", [])]
            devices.append(Device(
                name=device_data["name"],
                inputs=inputs,
                outputs=outputs,
                default_input_name=device_data.get("default_input_name"),
                default_output_name=device_data.get("default_output_name"),
                icon_name=device_data.get("icon_name"),
                midi_inputs=[MidiPort(**p) for p in device_data.get("midi_inputs", [])],
            ))

        return DeviceLibrary(name=data["name"], devices=devices)
