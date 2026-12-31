"""RunContext: issues with their stage, progress, cancelling, and the error classes."""
import warnings, pytest
from urbansolarcarver.run_context import (RunContext, Issue, criterion_context, run_context, report_issue,
                                          report_progress, stage_context, active_context)
from urbansolarcarver.errors import (RunCancelled, ConfigError, ConfigFieldError, InputError,
                                     StageChainError, UrbanSolarCarverError, UrbanSolarCarverWarning)

def test_issues_are_collected_with_their_stage_and_repeats_kept():
    context = RunContext()
    with run_context(context), stage_context("thresholding"):
        report_issue("nothing_carved", "all kept")
        report_issue("nothing_carved", "all kept")
    assert context.issues == [Issue("thresholding", "nothing_carved", "all kept")] * 2

def test_an_issue_keeps_the_values_of_its_message_by_name():
    context = RunContext()
    with run_context(context), stage_context("massing"):
        report_issue("raised_part", "a part starts 3.00 m above the lowest point", height_m="3.00")
    issue, = context.issues
    assert issue.values == {"height_m": "3.00"} and issue != Issue("massing", issue.code, issue.message)
    assert len({issue, issue}) == 1         # an issue can still be put in a set

def test_an_issue_names_the_criterion_being_run_and_a_stage_reads_only_the_issues_of_its_own_criterion():
    context = RunContext()
    with run_context(context):
        for criterion_id in ("1", "2"):
            with criterion_context(criterion_id), stage_context("thresholding"):
                report_issue("nothing_carved", "all kept")
                of_the_stage = context.issues_of("thresholding")
                assert [issue.criterion for issue in of_the_stage] == [criterion_id]
        with stage_context("exporting"):
            report_issue("no_mesh", "nothing to export")
    assert [(issue.stage, issue.criterion) for issue in context.issues] == [("thresholding", "1"), ("thresholding", "2"), ("exporting", None)]
    assert context.current_criterion is None

def test_without_a_context_an_issue_is_a_warning():
    with pytest.warns(UrbanSolarCarverWarning, match="all kept"):
        report_issue("nothing_carved", "all kept")

def test_stage_context_without_an_active_context_collects_and_warns():
    with pytest.warns(UrbanSolarCarverWarning):
        with stage_context("massing") as context:
            report_issue("no_plates_fit", "none")
    assert context.issues_of("massing") == (Issue("massing", "no_plates_fit", "none"),)
    assert active_context() is None

def test_progress_reaches_the_callback_with_the_stage():
    calls = []
    with run_context(RunContext(on_progress=lambda s, d, t: calls.append((s, d, t)))), stage_context("preprocessing"):
        report_progress(2, 5)
    assert calls == [("preprocessing", 2, 5)]

def test_cancel_raises_run_cancelled():
    context = RunContext()
    context.cancel()
    with pytest.raises(RunCancelled):
        context.raise_if_cancelled()

def test_exception_classes_keep_their_builtin_bases():
    assert issubclass(ConfigError, ValueError) and issubclass(InputError, ValueError)
    assert issubclass(StageChainError, ValueError)
    assert ConfigError("bad", [ConfigFieldError("voxel_size", "too small")]).errors[0].field == "voxel_size"
    assert all(issubclass(c, UrbanSolarCarverError) for c in (ConfigError, InputError, StageChainError, RunCancelled))

def test_config_warnings_land_in_an_active_run_context():
    from urbansolarcarver.settings.pydantic_schemas import UserConfig
    context = RunContext()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with run_context(context):
            UserConfig(max_volume_path="v", test_surface_path="s", out_dir="o",
                       mode="radiative_cooling")
    assert [i.code for i in context.issues] == ["experimental_mode"]
