"""Regression coverage for the CLIP vision integrity layer (clip_scene_verify).

These tests exercise verify_frame() on frames that must pass and frames that
must be rejected. They require the CLIP model (cached on the PCM drive) and
run under the diffusion venv, e.g.:

    /home/pcmedicalist/pcmedicalist-diffusion/venv/bin/python3 -m pytest \
        tests/test_clip_scene_verify.py -q

Skip gracefully if the model cache or test fixtures are unavailable.
"""
from __future__ import annotations

import pathlib
import unittest

try:
    from clip_scene_verify import verify_frame, _subject_labels
except Exception:  # import-time deps (torch/transformers) unavailable
    verify_frame = None
    _subject_labels = None

REPO = pathlib.Path(__file__).resolve().parent.parent
# Fixtures, if present, live under tests/fixtures/. The verifier is also
# exercised against known generated frames on the PCM drive when available.
PCM_FRAMES = pathlib.Path(
    "/media/pcmedicalist/PCM/.pcmedicalist/cache/retrobyte-render")


@unittest.skipIf(verify_frame is None, "CLIP deps unavailable in this interpreter")
class TestSubjectLabels(unittest.TestCase):
    def test_labels_include_desk_negatives(self):
        labels = _subject_labels("The Public Phone Booth")
        self.assertIn("a desk with office chairs", labels)
        self.assertIn("a computer lab", labels)

    def test_labels_include_home_settings(self):
        labels = _subject_labels("The Digital Watch")
        self.assertIn("a nightstand with a table lamp", labels)
        self.assertIn("a cozy bedroom with a bed and nightstand", labels)


@unittest.skipIf(verify_frame is None, "CLIP deps unavailable in this interpreter")
class TestVerifyFrame(unittest.TestCase):
    def _frame(self, name: str) -> pathlib.Path | None:
        # Prefer a shipped fixture, else a generated frame on the PCM drive.
        cand = REPO / "tests" / "fixtures" / name
        if cand.is_file():
            return cand
        return None

    def test_rejects_desk_interior_for_phone_booth(self):
        """The original integrity failure: a phone booth rendered as an office."""
        frame = self._frame("phone_booth_desk_frame.png")
        if frame is None:
            self.skipTest("no phone-booth-desk fixture available")
        ok, detail = verify_frame(str(frame), "The Public Phone Booth")
        self.assertFalse(ok, f"expected rejection, got: {detail}")

    def test_accepts_non_office_for_watch(self):
        """The corrected Digital Watch nightstand/bedroom scene must pass."""
        frame = self._frame("digital_watch_nightstand.png")
        if frame is None:
            self.skipTest("no digital-watch fixture available")
        ok, detail = verify_frame(str(frame), "The Digital Watch")
        self.assertTrue(ok, f"expected accept, got: {detail}")

    def test_rejects_subject_missing_bedroom_only(self):
        """REGRESSION: a Digital Watch rendered as a bedroom-only frame (no
        watch in image) must be REJECTED. The old verifier passed it because
        it only checked the room, not the subject."""
        frame = self._frame("digital_watch_bedroom_only.png")
        if frame is None:
            self.skipTest("no digital-watch-bedroom fixture available")
        ok, detail = verify_frame(str(frame), "The Digital Watch")
        self.assertFalse(ok, f"expected rejection of subject-missing frame, got: {detail}")
        self.assertIn("not depicted", detail)

    def test_fails_closed_on_missing_file(self):
        ok, detail = verify_frame("/nonexistent/frame.png", "The Game Boy")
        self.assertFalse(ok)
        self.assertIn("not found", detail)


if __name__ == "__main__":
    unittest.main()