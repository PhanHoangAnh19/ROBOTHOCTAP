"""
session_gate.py — Hai quyết định nhỏ của vòng lặp main_monitor, tách riêng để test nhẹ.

Tách khỏi main_monitor (file nặng, import MediaPipe) để test tự động không cần camera/model.
"""


import math


def can_accept_followup(tutor, capture, llm_busy: bool, queue_empty: bool) -> bool:
    """
    Chỉ nhận câu hỏi gõ từ terminal khi:
      - có phiên học (tutor),
      - KHÔNG đang chạy CaptureRetry (capture is None),
      - LLM không bận,
      - và có câu đang chờ trong hàng đợi.
    Thiếu điều kiện capture sẽ khiến luồng hỏi tiếp và luồng chụp tranh nhau phiên (#21).
    """
    return tutor is not None and capture is None and not llm_busy and not queue_empty


def format_latency(latency_ms) -> str:
    """Định dạng độ trễ cho HUD/báo cáo; None/âm/NaN/không phải số → '--' thay vì nổ TypeError."""
    if isinstance(latency_ms, (int, float)) and math.isfinite(latency_ms) and latency_ms >= 0:
        return f"{latency_ms / 1000:.1f}s"
    return "--"
