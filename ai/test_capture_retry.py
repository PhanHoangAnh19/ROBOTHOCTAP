import cv2
import numpy as np
import pytest

from ai.detectors.capture_retry import CaptureRetry
from ai.detectors.privacy_gate import PrivacyGateDetector


@pytest.fixture
def gate(monkeypatch):
    detector = PrivacyGateDetector.__new__(PrivacyGateDetector)
    detector.max_skin_ratio = 0.08
    detector.max_cluster_ratio = 0.05
    detector.min_blur_score = 60
    detector.min_luminance = 45
    detector.max_clipped_fraction = 0.06
    monkeypatch.setattr(detector, "detect_faces", lambda image: (0, []))
    monkeypatch.setattr(detector, "compute_skin_segmentation", lambda image: (0.0, 0.0, None, []))
    return detector


def sharp_page():
    pixels = np.tile(np.array([45, 230], dtype=np.uint8), (16, 8))
    return np.repeat(pixels[:, :, None], 3, axis=2)


def test_sharp_page_passes_first_attempt(gate):
    image = sharp_page()
    result, finished = CaptureRetry().step(0, image, gate.evaluate_image)
    assert finished and result["status_code"] == "SAFE_PAGE"
    assert np.array_equal(result["sanitized_image"], image)


def test_blurry_page_retries_on_fresh_frame(gate):
    retry = CaptureRetry()
    result, finished = retry.step(0, np.full((16, 16, 3), 150, np.uint8), gate.evaluate_image)
    assert not finished and result["status_code"] == "TOO_BLURRY"
    assert result["sanitized_image"] is None
    assert retry.step(0.1, sharp_page(), gate.evaluate_image) == (None, False)
    result, finished = retry.step(0.5, sharp_page(), gate.evaluate_image)
    assert finished and result["is_safe"]


@pytest.mark.parametrize(("level", "code"), [(20, "TOO_DARK"), (255, "TOO_BRIGHT")])
def test_bad_lighting_exhausts_three_retries(gate, level, code):
    retry = CaptureRetry()
    for index in range(4):
        result, finished = retry.step(index * 0.5, np.full((16, 16, 3), level, np.uint8),
                                      gate.evaluate_image)
        assert not result["is_safe"] and result["status_code"] == code
        assert result["sanitized_image"] is None
        assert finished == (index == 3)


def test_privacy_rejection_has_priority(gate, monkeypatch):
    monkeypatch.setattr(gate, "detect_faces", lambda image: (1, [(0, 0, 10, 10)]))
    result, finished = CaptureRetry(retries=0).step(
        0, sharp_page(), lambda image: gate.evaluate_image(image, auto_anonymize=False)
    )
    assert finished and result["status_code"] == "FACE_DETECTED"
    assert result["sanitized_image"] is None


def test_waiting_for_fresh_page_has_deadline(gate):
    retry = CaptureRetry(frame_timeout=3)
    assert retry.step(0, None, gate.evaluate_image) == (None, False)
    assert retry.step(3, None, gate.evaluate_image) == (None, True)


def test_partial_glare_is_rejected(gate):
    image = sharp_page()
    image[2:6, 2:5] = 255  # 4.7%: above the blob limit but below the total limit.
    result = gate.evaluate_image(image)
    assert result["status_code"] == "TOO_BRIGHT"
    assert not result["is_safe"]
    assert result["sanitized_image"] is None


def test_dispersed_clipping_hits_total_limit(gate):
    image = sharp_page()
    image[::3, ::3] = 255  # 14.1% clipped, with no large connected region.
    assert gate.evaluate_image(image)["status_code"] == "TOO_BRIGHT"


def test_raw_preview_does_not_use_page_glare_threshold(gate):
    image = sharp_page()
    image[2:6, 2:5] = 255
    assert gate.evaluate_image(image, is_page_crop=False)["is_safe"]


@pytest.mark.parametrize("code", ["TOO_DARK", "TOO_BRIGHT", "FACE_DETECTED"])
@pytest.mark.parametrize("find_edges", [True, False])
def test_monitor_logs_once_and_never_sends_rejected_page(monkeypatch, code, find_edges):
    from itertools import count
    from types import SimpleNamespace
    from unittest.mock import Mock

    from ai import main_monitor as monitor

    image = sharp_page() if find_edges else np.full((480, 640, 3), 230, np.uint8)
    if not find_edges:
        cv2.putText(image, "35 + 19", (145, 245), cv2.FONT_HERSHEY_SIMPLEX, 2, (20, 20, 20), 5)
    publisher = Mock()
    publisher.fetch_settings.return_value = {
        "posture_bad_threshold_seconds": 10, "reminder_cooldown_seconds": 120,
        "debounce_seconds": 3, "source": "fixture",
    }
    tutor = Mock(configured=False)
    camera = Mock()
    camera.read.return_value = (True, image)
    detector = Mock()
    detector.evaluate_image.return_value = {
        "is_safe": False, "status_code": code, "reason": "fixture",
        "sanitized_image": None,
    }
    for name, value in {
        "_load_pose_detector": Mock(return_value=None),
        "_load_face_detector": Mock(return_value=None),
        "BackendEventPublisher": Mock(return_value=publisher),
        "PageTutorClient": Mock(return_value=tutor),
        "PrivacyGateDetector": Mock(return_value=detector),
        "_process_page_and_gate": Mock(return_value=(None, image if find_edges else None, {"is_stable": False})),
        "_show_gate_subwindow": Mock(),
        "optimize_for_llm": Mock(),
    }.items():
        monkeypatch.setattr(monitor, name, value)
    monkeypatch.setattr(monitor, "time", SimpleNamespace(time=lambda: 1.0, perf_counter=count(step=0.5).__next__))
    for name, value in {
        "VideoCapture": Mock(return_value=camera),
        "imshow": Mock(),
        "waitKey": Mock(side_effect=[-1, ord("c")] + [-1] * 10 + [ord("q")]),
        "destroyAllWindows": Mock(),
        "imwrite": Mock(side_effect=AssertionError("Default capture must not save images")),
    }.items():
        monkeypatch.setattr(monitor.cv2, name, value)
    threads = []
    monkeypatch.setattr(monitor, "threading", SimpleNamespace(
        Thread=lambda target, args, daemon: SimpleNamespace(start=lambda: threads.append((target, args)))
    ))

    monitor.run_monitor(False, False, enable_tts=False)
    for target, args in threads:
        target(*args)

    assert detector.evaluate_image.call_count == 4  # Initial shot plus three retries.
    camera.set.assert_any_call(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    camera.set.assert_any_call(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    if not find_edges:
        sent_to_gate = detector.evaluate_image.call_args.args[0]
        assert 0 < sent_to_gate.shape[0] < image.shape[0]
        assert 0 < sent_to_gate.shape[1] < image.shape[1]
    monitor.optimize_for_llm.assert_not_called()
    tutor.ask_page.assert_not_called()
    publisher.send_llm_log.assert_not_called()
    publisher.send_privacy_block.assert_called_once_with(code, "fixture")


def test_center_fallback_rejects_an_empty_wall():
    from ai.main_monitor import _center_page_candidate

    wall = np.full((480, 640, 3), 230, np.uint8)
    assert _center_page_candidate(wall) is None
