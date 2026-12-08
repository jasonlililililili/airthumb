class AirThumbError(Exception):
    """Base exception for expected AirThumb failures."""


class DeviceError(AirThumbError):
    """A device operation could not be completed."""


class StaleGenerationError(AirThumbError):
    """An action used an out-of-date element map."""


class PolicyError(AirThumbError):
    """A guarded operation violated a configured policy."""
