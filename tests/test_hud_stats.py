"""Disk, network and power for the HUD's gauges: real numbers, or left out when unknown."""

from __future__ import annotations

import types

from edith.server import edith_brain


def _fake_psutil(battery):
    io = iter(
        [
            types.SimpleNamespace(bytes_recv=0, bytes_sent=0),
            types.SimpleNamespace(bytes_recv=2048 * 10, bytes_sent=1024 * 10),
        ]
    )
    return types.SimpleNamespace(
        disk_usage=lambda _p: types.SimpleNamespace(
            used=275 * 2**30, total=316 * 2**30
        ),
        net_io_counters=lambda: next(io),
        sensors_battery=lambda: battery,
    )


def test_disk_network_and_battery():
    edith_brain._NET_LAST.clear()
    ps = _fake_psutil(types.SimpleNamespace(percent=81.6, power_plugged=True))
    first = edith_brain._disk_net_power(ps, 100.0)
    assert first["disk"] == {"used": 275, "total": 316}
    assert "net" not in first  # a speed needs two readings
    second = edith_brain._disk_net_power(ps, 110.0)
    assert second["net"] == {"down": 2.0, "up": 1.0}  # KB/s over 10 s
    assert second["power"] == {"pct": 82, "plugged": True}


def test_a_desktop_without_a_battery_shows_no_power_gauge():
    edith_brain._NET_LAST.clear()
    assert "power" not in edith_brain._disk_net_power(_fake_psutil(None), 1.0)
