# Tầng schema: chặn ảnh bị nhét vào trường văn bản (Q11: server không nhận payload chứa ảnh).
import re
from typing import Annotated

from pydantic import AfterValidator

# Một ảnh JPEG nhỏ nhất mã hóa base64 cũng dài hàng nghìn ký tự liền nhau không dấu cách.
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/=_-]{256,}")


def reject_image_text(value: str) -> str:
    if "data:image" in value.lower() or _BASE64_RUN.search(value):
        raise ValueError("Trường văn bản không được chứa dữ liệu ảnh")
    return value


TextNoImage = Annotated[str, AfterValidator(reject_image_text)]
