"""Đọc ngưỡng thử nghiệm từ môi trường local."""
import os


def env_threshold(name, default, low, high):
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
        if low <= value <= high:
            return value
    except ValueError:
        pass
    print(f"{name} ngoài khoảng [{low}, {high}]; dùng mặc định {default}.")
    return default
