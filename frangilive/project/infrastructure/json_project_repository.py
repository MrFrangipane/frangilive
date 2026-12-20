import json
import logging
import os
from datetime import datetime
from pathlib import Path

from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.project.domain.project import Project, ProjectSnapshot
from frangilive.project.interfaces.project_repository import ProjectRepository

_logger = logging.getLogger(__name__)

FORMAT = "frangilive.project"
VERSION = 1  # Bump on an incompatible change, and convert older files in load()


class JsonProjectRepository(ProjectRepository):
    """
    The project as one JSON file: {"format": ..., "version": ..., "midi_clock", "port_defaults", "cue_list"}.

    Guards, so a file is never lost:
    - Saves write a temporary file, then replace the project file: a crash mid-save leaves the previous one.
    - A file that cannot be read is renamed aside (project.json.unreadable-<time>) before the app starts an
      empty project, which would otherwise be saved over it.
    - A file from a newer version of the app is left alone, and saving is turned off for the session.
    """

    def __init__(self, file_path: str | Path = "project.json"):
        self.file_path = Path(file_path)
        self.read_only = False

    def load(self, library: DeviceLibrary) -> Project | None:
        if not self.file_path.exists():
            return None
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("format") != FORMAT:
                raise ValueError(f"not a {FORMAT} file")
            version = data.get("version")
            if not isinstance(version, int):
                raise ValueError("no format version")
            if version > VERSION:
                self.read_only = True
                _logger.error("%s is from a newer version of Frangilive (format %d, this one reads %d): "
                              "not loaded, and not saved this session", self.file_path, version, VERSION)
                return None
            return Project.from_snapshot(ProjectSnapshot.from_dict(data), library)
        except Exception as e:
            self._move_aside(e)
            return None

    def save(self, project: Project) -> None:
        if self.read_only:
            _logger.warning("Not saving %s: it is from a newer version of Frangilive", self.file_path)
            return
        temporary = self.file_path.with_name(self.file_path.name + ".tmp")
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            data = {"format": FORMAT, "version": VERSION, **project.to_snapshot().to_dict()}
            temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(temporary, self.file_path)
        except Exception:
            _logger.exception("Failed to save %s", self.file_path)

    def _move_aside(self, error: Exception) -> None:
        aside = self.file_path.with_name(f"{self.file_path.name}.unreadable-{datetime.now():%Y%m%d-%H%M%S}")
        try:
            os.replace(self.file_path, aside)
            _logger.error("Cannot read %s (%s): moved to %s, starting an empty project",
                          self.file_path, error, aside)
        except OSError:
            # Could not move it: never save over it
            self.read_only = True
            _logger.exception("Cannot read %s (%s), nor move it aside: not saving this session",
                              self.file_path, error)
