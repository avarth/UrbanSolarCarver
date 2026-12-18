"""Band obstacles in preprocessing: the summary, the run report, the modes that ignore them and the fully-blocked warning."""
import numpy as np
import pytest

from _geometry import box_between
from test_context_preprocessing import _run, _scores, _south_neighbour

# A wall of sky 30 degrees high and 120 degrees wide, centred on south (bearing 180).
SOUTH_BAND = [{"name": "Far ridge", "outlines": [[[120, 0], [240, 0], [240, 30], [120, 30]]]}]
# Three bands of 120 degrees, since an outline edge longer than 180 degrees of bearing goes the short way round.
WHOLE_SKY = [{"name": "Everything", "outlines": [[[start, -90], [start + 120, -90], [start + 120, 90], [start, 90]]
                                                  for start in (0, 120, 240)]}]
SOUTH_VIEW = [{"name": "South", "outline": [[150, 0], [210, 0], [210, 20], [150, 20]]}]


def _report_text(tmp_path, **over):
    from urbansolarcarver.api_core._reporting import generate_run_report
    pre, summary, thr = _run(tmp_path / "run", threshold=True, **over)
    (tmp_path / "report").mkdir()
    text = generate_run_report(tmp_path / "report", pre.out_dir, thr.out_dir).read_text(encoding="utf-8")
    return summary, text


def test_a_daylight_run_reports_its_band_obstacles(tmp_path):
    summary, text = _report_text(tmp_path, sky_obstacles=SOUTH_BAND)
    entry = summary["sky_obstacles"]
    assert entry["rays_dropped"] > 0 and entry["rays_dropped"] < entry["rays_total"]
    assert 0.0 < entry["weight_dropped_share"] < 1.0
    assert "context" not in summary
    assert "Context and terrain" not in text
    line = [row for row in text.splitlines() if row.startswith("- **Rays dropped by distant features:**")]
    assert len(line) == 1
    dropped, total = entry["rays_dropped"], entry["rays_total"]
    assert line[0] == (f"- **Rays dropped by distant features:** {dropped:,} of {total:,} rays ({100 * dropped / total:.1f}%), "
                       f"{100 * entry['weight_dropped_share']:.1f}% of the ray weight")


def test_the_band_obstacles_line_follows_the_context_lines(tmp_path):
    summary, text = _report_text(tmp_path, context=_south_neighbour(), sky_obstacles=SOUTH_BAND)
    rows = text.splitlines()
    index = next(i for i, row in enumerate(rows) if row.startswith("- **Rays dropped by distant features:**"))
    assert any(row.startswith("- **Test points with every ray blocked:**") for row in rows[:index])
    assert "Context and terrain" in text


def test_a_run_without_obstacles_has_no_obstacle_report(tmp_path):
    summary, text = _report_text(tmp_path)
    assert "sky_obstacles" not in summary
    assert "distant features" not in text


@pytest.mark.slow
def test_a_views_criterion_ignores_obstacles(tmp_path):
    plain, plain_summary, _ = _run(tmp_path / "plain", mode="view", view_regions=SOUTH_VIEW)
    with_obstacles, summary, _ = _run(tmp_path / "with", mode="view", view_regions=SOUTH_VIEW, sky_obstacles=SOUTH_BAND)
    assert np.array_equal(_scores(plain), _scores(with_obstacles))
    assert plain_summary.get("view") == summary.get("view")
    assert "sky_obstacles" not in summary


def test_the_angle_rule_ignores_obstacles(tmp_path):
    plain, _, _ = _run(tmp_path / "plain", mode="tilted_plane")
    with_obstacles, summary, _ = _run(tmp_path / "with", mode="tilted_plane", sky_obstacles=SOUTH_BAND)
    assert np.array_equal(_scores(plain), _scores(with_obstacles))
    assert "sky_obstacles" not in summary


def test_obstacles_block_with_context_blocking_off(tmp_path):
    _, summary, _ = _run(tmp_path, context=box_between((4, 4, 4), (6, 6, 6)), context_blocks_rays=False,
                         sky_obstacles=SOUTH_BAND)
    assert summary["sky_obstacles"]["rays_dropped"] > 0
    assert summary["context"]["rays_dropped"] == 0


def test_every_ray_behind_obstacles_gives_the_fully_blocked_warning(tmp_path):
    pre, summary, _ = _run(tmp_path, sky_obstacles=WHOLE_SKY)
    issues = [issue for issue in pre.issues if issue.code == "test_points_blocked"]
    assert issues and "band obstacles" in issues[0].message
    assert summary["sky_obstacles"]["rays_dropped"] == summary["sky_obstacles"]["rays_total"]


def test_the_fully_blocked_warning_names_no_obstacles_without_a_table(tmp_path):
    pre, _, _ = _run(tmp_path, context=box_between((-5, 12, -5), (15, 20, 5)))
    issues = [issue for issue in pre.issues if issue.code == "test_points_blocked"]
    assert issues and "band obstacles" not in issues[0].message
