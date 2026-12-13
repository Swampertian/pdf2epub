"""E-reader screen sizes (pixels, portrait) used to fit comic pages."""
from dataclasses import dataclass

DEFAULT_DEVICE = "kindle-paperwhite"


@dataclass(frozen=True)
class Device:
    name: str
    width: int
    height: int


DEVICES: dict[str, Device] = {
    device.name: device
    for device in (
        Device("kindle-basic", 1072, 1448),
        Device("kindle-paperwhite", 1236, 1648),
        Device("kindle-oasis", 1264, 1680),
        Device("kindle-colorsoft", 1264, 1680),
        Device("kindle-scribe", 1860, 2480),
        Device("kobo-clara", 1072, 1448),
        Device("kobo-libra", 1264, 1680),
        Device("kobo-elipsa", 1404, 1872),
        Device("kobo-sage", 1440, 1920),
    )
}


def get_device(name: str) -> Device:
    try:
        return DEVICES[name]
    except KeyError:
        raise ValueError(f"Unknown device profile: {name!r} (choose from {', '.join(DEVICES)})") from None
