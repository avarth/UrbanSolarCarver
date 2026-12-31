"""The site location (site_location.py): a typed latitude, longitude and time zone, and the Ladybug location built from it."""
from types import SimpleNamespace

import pytest

from urbansolarcarver.settings.site_location import SiteLocation, distance_km, ladybug_location, site_of

GOLDEN = "src/urbansolarcarver/example_projects/weather/USA_CO_Golden-NREL.724666_TMY3.epw"


def test_site_location_with_a_weather_file_takes_the_file_elevation():
    location = ladybug_location(SiteLocation(40.5965, 22.9519, 2.0), GOLDEN)
    assert (location.city, location.latitude, location.longitude, location.time_zone, location.elevation) == (
        "Site", 40.5965, 22.9519, 2.0, 1829.0)


def test_site_location_without_a_weather_file_has_elevation_zero():
    assert ladybug_location(SiteLocation(40.5965, 22.9519, 2.0), None).elevation == 0


def test_no_site_gives_the_weather_file_location():
    location = ladybug_location(None, GOLDEN)
    assert (location.latitude, location.longitude, location.time_zone) == (39.74, -105.18, -7.0)


def test_no_site_and_no_weather_file_is_refused():
    with pytest.raises(ValueError, match="No location"):
        ladybug_location(None, None)


def test_site_of_reads_all_three_or_none():
    assert site_of(SimpleNamespace(latitude=1.0, longitude=2.0, time_zone=0.0)) == SiteLocation(1.0, 2.0, 0.0)
    assert site_of(SimpleNamespace(latitude=None, longitude=None, time_zone=None)) is None


def test_distance_thessaloniki_to_athens_is_about_300_km():
    assert distance_km(40.6401, 22.9444, 37.9838, 23.7275) == pytest.approx(302, abs=3)


def test_site_location_is_hashable_for_the_caches():
    assert hash(SiteLocation(1.0, 2.0, 0.0)) == hash(SiteLocation(1.0, 2.0, 0.0))


# --- the sun at the site (get_sun_vectors) ---------------------------------------------------------------------

def test_sun_vectors_with_the_files_own_location_typed_are_identical(example_epw_path):
    import torch
    from ladybug.dt import DateTime

    from urbansolarcarver.sun_and_sky.sun import get_sun_vectors
    from urbansolarcarver.settings.weather_file import read_weather_file
    own = read_weather_file(str(example_epw_path)).location
    moments = [DateTime(6, 21, hour) for hour in range(5, 20)]
    plain = get_sun_vectors(str(example_epw_path), moments)
    typed = get_sun_vectors(str(example_epw_path), moments,
                            site=SiteLocation(own.latitude, own.longitude, own.time_zone))
    assert torch.equal(plain, typed)


def test_sun_vectors_at_a_moved_site_follow_ladybugs_sunpath_there():
    from ladybug.dt import DateTime
    from ladybug.sunpath import Sunpath

    from urbansolarcarver.sun_and_sky.sun import get_sun_vectors
    moments = [DateTime(12, 21, 12)]
    vector = get_sun_vectors(None, moments, min_altitude=0.0, site=SiteLocation(40.6, 22.95, 2.0))[0]
    expected = Sunpath(40.6, 22.95, 2.0).calculate_sun_from_date_time(moments[0]).sun_vector_reversed
    assert vector.tolist() == pytest.approx([expected.x, expected.y, expected.z], abs=1e-6)


def test_sun_vectors_without_a_site_or_a_weather_file_are_refused():
    from ladybug.dt import DateTime

    from urbansolarcarver.sun_and_sky.sun import get_sun_vectors
    with pytest.raises(ValueError, match="No location"):
        get_sun_vectors(None, [DateTime(6, 21, 12)])


def test_a_time_zone_unlike_the_longitude_shifts_the_clock_not_solar_time():
    # Model frame with north_deg 0: +Y north, +X east. Madrid (3.70 W) keeps UTC+1, so its solar noon is after 12:00 clock time.
    from ladybug.dt import DateTime

    from urbansolarcarver.sun_and_sky.sun import get_sun_vectors
    madrid_utc1 = SiteLocation(40.42, -3.70, 1.0)
    noon = [DateTime(3, 21, 12)]
    solar_noon = get_sun_vectors(None, noon, min_altitude=0.0, time_basis="solar", site=madrid_utc1)[0]
    assert abs(solar_noon[0].item()) < 0.01        # due south at solar noon
    clock_noon = get_sun_vectors(None, noon, min_altitude=0.0, site=madrid_utc1)[0]
    assert clock_noon[0].item() > 0.1              # at 12:00 UTC+1 the sun is still east of south in Madrid


def test_locations_at_the_limits_find_the_sun():
    from ladybug.dt import DateTime

    from urbansolarcarver.sun_and_sky.sun import get_sun_vectors
    for site in (SiteLocation(89.5, 0.0, 0.0), SiteLocation(0.0, 180.0, 12.0), SiteLocation(-14.3, -170.7, 14.0)):
        moments = [DateTime(6, 21, hour) for hour in range(24)]
        assert len(get_sun_vectors(None, moments, min_altitude=0.0, site=site)) > 0


@pytest.mark.slow
def test_sun_ray_set_follows_the_typed_location_without_a_weather_file():
    import numpy as np
    import torch
    from ladybug.dt import DateTime

    from ladybug.sunpath import Sunpath

    from urbansolarcarver.envelope.carving import sun_ray_set
    settings = SimpleNamespace(epw_path=None, min_altitude=5.0, north_deg=0.0, time_basis="standard",
                               latitude=40.6, longitude=22.95, time_zone=2.0)
    points = np.zeros((1, 3), dtype=np.float32)
    normals = np.array([[0.0, 0.0, 1.0]], dtype=np.float32)
    rays = sun_ray_set(torch.device("cpu"), points, normals, settings, [DateTime(6, 21, 12)])
    assert rays is not None and len(rays.directions) == 1
    expected = Sunpath(40.6, 22.95, 2.0).calculate_sun_from_date_time(DateTime(6, 21, 12)).sun_vector_reversed
    assert rays.directions[0].tolist() == pytest.approx([expected.x, expected.y, expected.z], abs=1e-5)
