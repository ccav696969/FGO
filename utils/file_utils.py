import os
import re
import uuid

from django.conf import settings
from django.utils import timezone


_BLAKE3_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def get_chunk_storage_path(blake3_hash: str, chunk_uuid: str, uploaded_at=None) -> str:
    """
    获取某个分块在服务器上的落地路径（严格遵守你要求的规则）。

    路径规则：
    MEDIA_ROOT/files/{year}/{month}/{day}/{blake3_hash}/{chunk_uuid}.chunk
    """
    if not settings.MEDIA_ROOT:
        raise RuntimeError("settings.MEDIA_ROOT 未配置，无法落地上传的分块。")
    if not blake3_hash:
        raise ValueError("blake3_hash 不能为空")
    if not chunk_uuid:
        raise ValueError("chunk_uuid 不能为空")

    blake3_hash = str(blake3_hash).strip().lower()
    if not _BLAKE3_HEX_RE.match(blake3_hash):
        raise ValueError("blake3_hash 非法（期望 64 位小写十六进制）")

    try:
        chunk_uuid_obj = uuid.UUID(str(chunk_uuid))
    except (TypeError, ValueError):
        raise ValueError("chunk_uuid 非法（期望 UUID）")
    chunk_uuid = str(chunk_uuid_obj)

    if uploaded_at is None:
        uploaded_at = timezone.now()

    # 允许传入“日期/时间对象”，用于生成年/月/日目录
    year = uploaded_at.year
    month = uploaded_at.month
    day = uploaded_at.day

    base_dir = os.path.join(
        str(settings.MEDIA_ROOT),
        "files",
        str(year),
        str(month),
        str(day),
        blake3_hash,
    )
    filename = f"{chunk_uuid}.chunk"
    return os.path.join(base_dir, filename)


def save_chunk_file(chunk_file, storage_path: str) -> dict:
    """
    将单个分块文件永久保存到磁盘（服务器不做任何合并）。

    - 如果目标文件已存在，则会进行基础一致性校验（大小一致则跳过，大小不一致则抛错）。
    - 为避免写入过程中出现半成品文件，写入 tmp 后通过 os.replace 原子替换。
    """
    if chunk_file is None:
        raise ValueError("chunk_file 不能为空")
    if not storage_path:
        raise ValueError("storage_path 不能为空")

    storage_dir = os.path.dirname(storage_path)
    os.makedirs(storage_dir, exist_ok=True)

    # Django UploadedFile 通常有 size；兜底从文件对象取。
    try:
        expected_size = int(getattr(chunk_file, "size", 0) or 0)
    except (TypeError, ValueError):
        expected_size = 0

    if os.path.exists(storage_path):
        if expected_size and os.path.getsize(storage_path) != expected_size:
            raise ValueError(
                f"目标分块已存在，但大小不一致：existing={os.path.getsize(storage_path)}, "
                f"upload={expected_size}"
            )
        return {"saved": False, "path": storage_path, "size": os.path.getsize(storage_path)}

    tmp_path = f"{storage_path}.{uuid.uuid4().hex}.tmp"
    with open(tmp_path, "wb") as f:
        # UploadedFile 提供 chunks() 可避免一次性读入内存
        for c in chunk_file.chunks():
            f.write(c)
    os.replace(tmp_path, storage_path)

    size = os.path.getsize(storage_path)
    return {"saved": True, "path": storage_path, "size": size}


def get_file_storage_dir(blake3_hash: str, uploaded_at=None) -> str:
    """
    获取文件（包括缩略图等附属文件）落地目录：
    MEDIA_ROOT/files/{year}/{month}/{day}/{blake3_hash}/
    """
    if uploaded_at is None:
        uploaded_at = timezone.now()
    year = uploaded_at.year
    month = uploaded_at.month
    day = uploaded_at.day
    base_dir = os.path.join(
        str(settings.MEDIA_ROOT),
        "files",
        str(year),
        str(month),
        str(day),
        blake3_hash,
    )
    return base_dir


def save_atomic_bytes(data: bytes, storage_path: str) -> None:
    """
    把 bytes 原子写入磁盘（写入 tmp 后 os.replace）。
    """
    if data is None:
        raise ValueError("data 不能为空")
    if not storage_path:
        raise ValueError("storage_path 不能为空")

    storage_dir = os.path.dirname(storage_path)
    os.makedirs(storage_dir, exist_ok=True)

    tmp_path = f"{storage_path}.{uuid.uuid4().hex}.tmp"
    with open(tmp_path, "wb") as f:
        f.write(data)
    os.replace(tmp_path, storage_path)

