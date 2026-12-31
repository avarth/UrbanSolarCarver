"""Tregenza patch geometry in sky_patches.py."""
import shutil
from pathlib import Path

import numpy as np
import pytest
import torch


def test_solid_angles_cover_the_hemisphere_once():
    from urbansolarcarver.sun_and_sky.sky_patches import tregenza_solid_angles
    omega = tregenza_solid_angles()
    assert omega.shape == (145,)
    np.testing.assert_allclose(omega.sum(), 2 * np.pi, rtol=1e-6)


def test_solid_angles_unaffected_by_ladybug_reinhart_cache():
    # ladybug-core's ViewSphere.tregenza_solid_angles returns the Reinhart
    # list once reinhart_solid_angles has been read on the same object.
    from ladybug.viewsphere import view_sphere
    from urbansolarcarver.sun_and_sky.sky_patches import tregenza_solid_angles
    _ = view_sphere.reinhart_solid_angles
    assert tregenza_solid_angles().shape == (145,)


def test_daylight_weights_are_shares_of_the_overcast_sky():
    """CIE overcast brightness times solid angle, scaled to sum to 1: a sample point whose whole sky is hidden counts its whole
    area, so a daylight score is in m² of weighted sky (as Night cooling's weights, which also sum to 1)."""
    import torch
    from urbansolarcarver.sun_and_sky.sky_patches import (
        compute_EPW_based_weights, fetch_tregenza_patch_directions, tregenza_solid_angles)
    weights = compute_EPW_based_weights("daylight", "", [], device=torch.device("cpu")).numpy()
    np.testing.assert_allclose(weights.sum(), 1.0, rtol=1e-6)
    cos_zenith = fetch_tregenza_patch_directions(torch.device("cpu")).numpy()[:, 2]
    brightness = tregenza_solid_angles() * (1.0 + 2.0 * cos_zenith) / 3.0
    np.testing.assert_allclose(weights, brightness / brightness.sum(), rtol=1e-5)


# The sky matrices at a typed site.

HOURS_EVERY_THIRD = list(range(0, 8760, 3))


def _site_of_the_file(epw_path):
    from urbansolarcarver.settings.site_location import SiteLocation
    from urbansolarcarver.settings.weather_file import read_weather_file
    location = read_weather_file(str(epw_path)).location
    return SiteLocation(location.latitude, location.longitude, location.time_zone)


@pytest.mark.slow
def test_irradiance_weights_with_the_files_own_location_typed_are_identical(example_epw_path):
    from urbansolarcarver.sun_and_sky.sky_patches import compute_EPW_based_weights
    plain = compute_EPW_based_weights("irradiance", str(example_epw_path), HOURS_EVERY_THIRD)
    typed = compute_EPW_based_weights("irradiance", str(example_epw_path), HOURS_EVERY_THIRD,
                                      site=_site_of_the_file(example_epw_path))
    assert torch.equal(plain, typed)


@pytest.mark.slow
def test_irradiance_weights_at_a_moved_site_differ(example_epw_path):
    from urbansolarcarver.settings.site_location import SiteLocation
    from urbansolarcarver.sun_and_sky.sky_patches import compute_EPW_based_weights
    moved = compute_EPW_based_weights("irradiance", str(example_epw_path), HOURS_EVERY_THIRD,
                                      site=SiteLocation(60.0, 10.0, 1.0))
    assert not torch.allclose(moved, compute_EPW_based_weights("irradiance", str(example_epw_path), HOURS_EVERY_THIRD))


@pytest.mark.slow
def test_benefit_weights_at_a_moved_site_differ(example_epw_path):
    from urbansolarcarver.settings.site_location import SiteLocation
    from urbansolarcarver.sun_and_sky.sky_patches import compute_EPW_based_weights
    moved = compute_EPW_based_weights("benefit", str(example_epw_path), HOURS_EVERY_THIRD,
                                      site=SiteLocation(60.0, 10.0, 1.0))
    assert not torch.allclose(moved, compute_EPW_based_weights("benefit", str(example_epw_path), HOURS_EVERY_THIRD))


def _write_epw_with_scaled_radiation(source, target, factor):
    """Copy an EPW file with direct normal (field 14) and diffuse horizontal (field 15) radiation multiplied by *factor*."""
    lines = Path(source).read_text().splitlines(keepends=True)
    for index in range(8, len(lines)):
        fields = lines[index].split(",")
        for column in (14, 15):
            fields[column] = f"{float(fields[column]) * factor:.1f}"
        lines[index] = ",".join(fields)
    Path(target).write_text("".join(lines))


@pytest.mark.slow
def test_get_weights_caches_per_site_and_per_file_content(tmp_path, example_epw_path):
    from urbansolarcarver.envelope.scoring import get_weights
    from urbansolarcarver.session import CarverSession
    from urbansolarcarver.settings.site_location import SiteLocation
    weather = tmp_path / "weather.epw"
    shutil.copy(example_epw_path, weather)
    site = SiteLocation(40.6, 22.95, 2.0)
    with CarverSession():
        first = get_weights("irradiance", "cpu", str(weather), HOURS_EVERY_THIRD, site=site)
        assert not torch.equal(first, get_weights("irradiance", "cpu", str(weather), HOURS_EVERY_THIRD))
        _write_epw_with_scaled_radiation(example_epw_path, weather, factor=0.5)
        halved = get_weights("irradiance", "cpu", str(weather), HOURS_EVERY_THIRD, site=site)
    assert not torch.allclose(halved, first)
    assert 0.4 < float(halved.sum() / first.sum()) < 0.6
