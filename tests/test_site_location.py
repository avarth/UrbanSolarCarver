"""The site location (site_location.py): a typed latitude, longitude and time zone, and the Ladybug location built from it."""
from types import SimpleNamespace

import pytest

from urbansolarcarver.site_location import SiteLocation, distance_km, ladybug_location, site_of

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
