"""Unit tests for scoring: the sky weights of radiative cooling and the weights cached in the session."""
import numpy as np
import pytest


# --- Radiative cooling protection cone (min_sky_elevation_deg) ---

class TestRadiativeCoolingCone:
    def _weights(self, cutoff):
        import torch
        from urbansolarcarver.sun_and_sky.sky_patches import compute_radiative_cooling_weights
        return compute_radiative_cooling_weights(
            14.0, 1.8, torch.device("cpu"), min_elevation_deg=cutoff
        )

    def _elevations(self):
        import torch
        from urbansolarcarver.sun_and_sky.sky_patches import fetch_tregenza_patch_directions
        dirs = fetch_tregenza_patch_directions(torch.device("cpu"))
        return np.degrees(np.arcsin(np.clip(dirs[:, 2].numpy(), -1, 1)))

    def test_zero_cutoff_is_pure_model(self):
        w = self._weights(0.0)
        assert abs(float(w.sum()) - 1.0) < 1e-5
        assert (w.numpy() > 0).all(), "full hemisphere: every patch contributes"

    def test_cutoff_zeroes_low_patches_and_renormalizes(self):
        w = self._weights(30.0).numpy()
        elev = self._elevations()
        assert (w[elev < 30.0] == 0.0).all()
        assert (w[elev >= 30.0] > 0.0).all()
        assert abs(w.sum() - 1.0) < 1e-5
        # Renormalization: surviving patches gain weight vs the full model.
        w0 = self._weights(0.0).numpy()
        zenith = int(np.argmax(elev))
        assert w[zenith] > w0[zenith]

    def test_high_cutoff_keeps_zenith(self):
        w = self._weights(85.0).numpy()
        elev = self._elevations()
        assert (w[elev < 85.0] == 0.0).all()
        assert abs(w.sum() - 1.0) < 1e-5

    def test_cutoff_excluding_everything_raises(self):
        with pytest.raises(ValueError, match="excludes every"):
            self._weights(95.0)


# --- Sky weights cached in the session ---

class TestSkyWeightsCachedInTheSession:
    """get_weights runs the sky matrix once per distinct request within a
    CarverSession; a changed EPW file or setting computes new weights."""

    HOURS_OF_ONE_SUMMER_DAY = list(range(4344, 4368))  # keeps the sky matrix small

    @staticmethod
    def _count_sky_matrix_runs(monkeypatch):
        from urbansolarcarver.envelope import scoring
        runs = []
        compute = scoring.compute_EPW_based_weights

        def counting(*args, **kwargs):
            runs.append(1)
            return compute(*args, **kwargs)

        monkeypatch.setattr(scoring, "compute_EPW_based_weights", counting)
        return runs

    def _weights(self, epw, **settings):
        from urbansolarcarver.envelope.scoring import get_weights
        return get_weights("irradiance", device="cpu", epw_file=str(epw),
                           hoys=self.HOURS_OF_ONE_SUMMER_DAY, **settings)

    def test_the_same_request_reuses_the_weights(self, monkeypatch, example_epw_path):
        from urbansolarcarver.session import CarverSession
        runs = self._count_sky_matrix_runs(monkeypatch)
        with CarverSession("cpu"):
            first = self._weights(example_epw_path)
            second = self._weights(example_epw_path)
        assert len(runs) == 1
        assert second is first

    def test_a_changed_epw_at_the_same_path_is_read_again(self, tmp_path, monkeypatch, example_epw_path):
        import shutil
        from urbansolarcarver.session import CarverSession
        epw = tmp_path / "weather.epw"
        shutil.copy(example_epw_path, epw)
        runs = self._count_sky_matrix_runs(monkeypatch)
        with CarverSession("cpu"):
            self._weights(epw)
            lines = epw.read_text(encoding="utf-8", errors="replace").splitlines(True)
            lines[0] = lines[0].replace(lines[0].split(",")[1], "Renamed City", 1)
            epw.write_text("".join(lines), encoding="utf-8")
            self._weights(epw)
        assert len(runs) == 2

    def test_a_changed_setting_computes_new_weights(self, monkeypatch, example_epw_path):
        from urbansolarcarver.session import CarverSession
        runs = self._count_sky_matrix_runs(monkeypatch)
        with CarverSession("cpu"):
            self._weights(example_epw_path, north_deg=0.0)
            self._weights(example_epw_path, north_deg=30.0)
        assert len(runs) == 2

    def test_without_a_session_nothing_is_kept(self, monkeypatch, example_epw_path):
        runs = self._count_sky_matrix_runs(monkeypatch)
        self._weights(example_epw_path)
        self._weights(example_epw_path)
        assert len(runs) == 2
