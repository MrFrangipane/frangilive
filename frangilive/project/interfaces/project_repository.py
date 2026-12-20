from abc import ABC, abstractmethod

from frangilive.devices.domain.device_library import DeviceLibrary
from frangilive.project.domain.project import Project


class ProjectRepository(ABC):
    @abstractmethod
    def load(self, library: DeviceLibrary) -> Project | None:
        """The saved project, or None when there is none to load (the app then starts an empty one)."""

    @abstractmethod
    def save(self, project: Project) -> None:
        """Saves the project. Never raises: a failed save during a show is logged."""
