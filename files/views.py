import json
import mimetypes
import os
import re
import base64
import binascii
import subprocess
import tempfile
from datetime import timezone as dt_timezone
import uuid

from django.conf import settings
from django.db import transaction
from django.db.utils import IntegrityError
from django.db.models import Prefetch, Q, Avg, Count
from django.utils.dateparse import parse_datetime
from django.http import HttpRequest, JsonResponse
from django.http import StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.csrf import csrf_exempt
from django.core.paginator import Paginator

from .models import (
    FileCategory,
    FileCategoryRelationship,
    FileFolder,
    FileInFolder,
    FileInfo,
    FileRating,
    FileTag,
    FileTagRelationship,
)
from utils.file_utils import (
    get_chunk_storage_path,
    get_file_storage_dir,
    save_atomic_bytes,
    save_chunk_file,
)

_BLAKE3_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

FILES_MAX_CHUNK_SIZE = int(getattr(settings, "FILES_MAX_CHUNK_SIZE", 50 * 1024 * 1024))  # 50MB
FILES_MAX_TOTAL_CHUNKS = int(getattr(settings, "FILES_MAX_TOTAL_CHUNKS", 200000))
FILES_MAX_ORIGINAL_NAME_LEN = int(getattr(settings, "FILES_MAX_ORIGINAL_NAME_LEN", 512))
FILES_VERIFY_CHUNKS_MAX = int(getattr(settings, "FILES_VERIFY_CHUNKS_MAX", 5000))
FILES_STREAM_CHUNK_SIZE = int(getattr(settings, "FILES_STREAM_CHUNK_SIZE", 64 * 1024))
FILES_HLS_GENERATE_TIMEOUT = int(getattr(settings, "FILES_HLS_GENERATE_TIMEOUT", 1800))


def _parse_id_list(raw_value):
    if raw_value is None:
        return []
    if isinstance(raw_value, list):
        values = raw_value
    elif isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return []
        values = [s for s in text.split(",") if s.strip()]
    else:
        return []
    output = []
    for v in values:
        try:
            output.append(int(v))
        except (TypeError, ValueError):
            continue
    return output


def _tree_nodes(queryset):
    by_parent = {}
    for node in queryset:
        pid = node.parent_id or 0
        by_parent.setdefault(pid, []).append(node)
    for pid in by_parent:
        by_parent[pid].sort(key=lambda x: (x.sort_order, x.name))

    def build(parent_id):
        result = []
        for item in by_parent.get(parent_id, []):
            result.append(
                {
                    "id": item.id,
                    "name": item.name,
                    "path": item.path,
                    "parent_id": item.parent_id,
                    "color": getattr(item, "color", None),
                    "sort_order": getattr(item, "sort_order", 0),
                    "children": build(item.id),
                }
            )
        return result

    return build(0)


def _collect_chunk_paths(info):
    if not isinstance(info.source_file_data, dict):
        return None, "文件元数据缺失"
    total_chunks = int(info.source_file_data.get("total_chunks") or 0)
    uploaded_at_text = str(info.source_file_data.get("uploaded_at") or "").strip()
    if total_chunks <= 0 or not uploaded_at_text:
        return None, "分块信息缺失"

    uploaded_at_dt = parse_datetime(uploaded_at_text)
    if uploaded_at_dt is None:
        return None, "上传时间格式非法"
    if uploaded_at_dt.tzinfo is None:
        uploaded_at_dt = timezone.make_aware(uploaded_at_dt, dt_timezone.utc)

    chunk_paths = []
    for idx in range(total_chunks):
        chunk_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"{info.blake3_hash}:{idx}")
        chunk_path = get_chunk_storage_path(
            blake3_hash=info.blake3_hash,
            chunk_uuid=str(chunk_uuid),
            uploaded_at=uploaded_at_dt,
        )
        if not os.path.exists(chunk_path):
            return None, f"文件分块缺失（chunk_index={idx}）"
        chunk_paths.append(chunk_path)
    return chunk_paths, None


def _hls_file_exists(rel_path):
    if not rel_path:
        return False
    abs_path = os.path.join(str(settings.MEDIA_ROOT), rel_path)
    return os.path.exists(abs_path)


def custom_404(request: HttpRequest, exception=None):
    return render(request, "404.html", {"request_path": request.path}, status=404)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class ManageFilesView(View):
    """
    文件管理页面（Bootstrap + 原生 JS）。

    只负责渲染模板；列表数据与上传由模板内 JS 调用 API 完成。
    """

    template_name = "files/manage_page.html"

    def get(self, request: HttpRequest):
        return render(
            request,
            self.template_name,
            {
                "page_title": "文件管理",
            },
        )


@method_decorator(ensure_csrf_cookie, name="dispatch")
class FileUploadPageView(View):
    """
    文件上传页（与管理页同模板，通过变量控制显示区域）。
    """

    template_name = "files/upload_page.html"

    def get(self, request: HttpRequest):
        return render(
            request,
            self.template_name,
            {
                "page_title": "文件上传",
            },
        )


@method_decorator(ensure_csrf_cookie, name="dispatch")
class TaxonomyManagePageView(View):
    template_name = "files/taxonomy_page.html"

    def get(self, request: HttpRequest):
        return render(request, self.template_name, {"page_title": "基础数据管理"})


@method_decorator(ensure_csrf_cookie, name="dispatch")
class ShowcasePageView(View):
    template_name = "files/showcase_page.html"

    def get(self, request: HttpRequest):
        return render(request, self.template_name, {"page_title": "文件展示"})

@method_decorator(csrf_exempt, name='dispatch')
class FileCategoryApiView(View):
    def get(self, request: HttpRequest):
        q = (request.GET.get("q") or "").strip()
        sort = (request.GET.get("sort") or "path").strip()
        order_by = "path" if sort not in {"name", "sort_order", "created_time"} else sort
        items = FileCategory.objects.only("id", "name", "path", "parent_id", "color", "sort_order")
        if q:
            items = items.filter(Q(name__icontains=q) | Q(path__icontains=q))
        items = items.order_by(order_by)
        return JsonResponse({"ok": True, "items": _tree_nodes(items)})

    def post(self, request: HttpRequest):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)

        name = str(body.get("name") or "").strip()
        parent_id = body.get("parent_id")
        sort_order = int(body.get("sort_order") or 0)
        description = str(body.get("description") or "").strip() or None
        color = str(body.get("color") or "#3b82f6").strip() or "#3b82f6"
        if not name:
            return JsonResponse({"ok": False, "error": "分类名称不能为空"}, status=400)

        parent = None
        if parent_id:
            parent = FileCategory.objects.filter(id=parent_id).first()
            if not parent:
                return JsonResponse({"ok": False, "error": "父分类不存在"}, status=404)
        try:
            category = FileCategory.objects.create(
                name=name,
                parent=parent,
                sort_order=sort_order,
                color=color,
                description=description,
            )
        except IntegrityError:
            return JsonResponse({"ok": False, "error": "同级下分类名称重复"}, status=409)
        return JsonResponse({"ok": True, "id": category.id, "path": category.path})

@method_decorator(csrf_exempt, name='dispatch')
class FileTagApiView(View):
    def get(self, request: HttpRequest):
        q = (request.GET.get("q") or "").strip()
        sort = (request.GET.get("sort") or "name").strip()
        order_by = "name" if sort not in {"name", "created_time"} else sort
        queryset = FileTag.objects.only("id", "name", "color", "description")
        if q:
            queryset = queryset.filter(name__icontains=q)
        items = [
            {"id": t.id, "name": t.name, "color": t.color, "description": t.description}
            for t in queryset.order_by(order_by)
        ]
        return JsonResponse({"ok": True, "items": items})

    def post(self, request: HttpRequest):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)
        name = str(body.get("name") or "").strip()
        color = str(body.get("color") or "#3b82f6").strip() or "#3b82f6"
        description = str(body.get("description") or "").strip() or None
        if not name:
            return JsonResponse({"ok": False, "error": "标签名称不能为空"}, status=400)
        try:
            tag = FileTag.objects.create(name=name, color=color, description=description)
        except IntegrityError:
            return JsonResponse({"ok": False, "error": "标签已存在"}, status=409)
        return JsonResponse({"ok": True, "id": tag.id, "name": tag.name})

@method_decorator(csrf_exempt, name='dispatch')
class FileFolderApiView(View):
    def get(self, request: HttpRequest):
        q = (request.GET.get("q") or "").strip()
        sort = (request.GET.get("sort") or "path").strip()
        order_by = "path" if sort not in {"name", "sort_order", "created_time"} else sort
        items = FileFolder.objects.only("id", "name", "path", "parent_id", "color", "sort_order")
        if q:
            items = items.filter(Q(name__icontains=q) | Q(path__icontains=q))
        items = items.order_by(order_by)
        return JsonResponse({"ok": True, "items": _tree_nodes(items)})

    def post(self, request: HttpRequest):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)
        name = str(body.get("name") or "").strip()
        parent_id = body.get("parent_id")
        color = str(body.get("color") or "#22c55e").strip() or "#22c55e"
        if not name:
            return JsonResponse({"ok": False, "error": "文件夹名称不能为空"}, status=400)
        parent = None
        if parent_id:
            parent = FileFolder.objects.filter(id=parent_id).first()
            if not parent:
                return JsonResponse({"ok": False, "error": "父文件夹不存在"}, status=404)
        try:
            folder = FileFolder.objects.create(name=name, parent=parent, color=color)
        except IntegrityError:
            return JsonResponse({"ok": False, "error": "同级文件夹名称重复"}, status=409)
        return JsonResponse({"ok": True, "id": folder.id, "path": folder.path})

@method_decorator(csrf_exempt, name='dispatch')
class FileCategoryDetailApiView(View):
    def put(self, request: HttpRequest, category_id: int):
        category = FileCategory.objects.filter(id=category_id).first()
        if not category:
            return JsonResponse({"ok": False, "error": "分类不存在"}, status=404)
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)
        if "name" in body:
            name = str(body.get("name") or "").strip()
            if not name:
                return JsonResponse({"ok": False, "error": "分类名称不能为空"}, status=400)
            category.name = name
        if "sort_order" in body:
            category.sort_order = int(body.get("sort_order") or 0)
        if "parent_id" in body:
            parent_id = body.get("parent_id")
            if parent_id in ("", None):
                category.parent = None
            else:
                try:
                    parent_id_int = int(parent_id)
                except (TypeError, ValueError):
                    return JsonResponse({"ok": False, "error": "parent_id 非法"}, status=400)
                if parent_id_int == category.id:
                    return JsonResponse({"ok": False, "error": "父级不能是自己"}, status=400)
                parent = FileCategory.objects.filter(id=parent_id_int).first()
                if not parent:
                    return JsonResponse({"ok": False, "error": "父级分类不存在"}, status=404)
                category.parent = parent
        if "color" in body:
            category.color = str(body.get("color") or "#3b82f6").strip() or "#3b82f6"
        try:
            category.save()
        except IntegrityError:
            return JsonResponse({"ok": False, "error": "同级下分类名称重复"}, status=409)
        return JsonResponse({"ok": True})

    def delete(self, request: HttpRequest, category_id: int):
        obj = FileCategory.objects.filter(id=category_id).first()
        if not obj:
            return JsonResponse({"ok": False, "error": "分类不存在"}, status=404)
        obj.delete()
        return JsonResponse({"ok": True})

@method_decorator(csrf_exempt, name='dispatch')
class FileTagDetailApiView(View):
    def put(self, request: HttpRequest, tag_id: int):
        tag = FileTag.objects.filter(id=tag_id).first()
        if not tag:
            return JsonResponse({"ok": False, "error": "标签不存在"}, status=404)
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)
        if "name" in body:
            name = str(body.get("name") or "").strip()
            if not name:
                return JsonResponse({"ok": False, "error": "标签名称不能为空"}, status=400)
            tag.name = name
        if "color" in body:
            tag.color = str(body.get("color") or "#3b82f6").strip() or "#3b82f6"
        if "description" in body:
            tag.description = str(body.get("description") or "").strip() or None
        try:
            tag.save()
        except IntegrityError:
            return JsonResponse({"ok": False, "error": "标签名称重复"}, status=409)
        return JsonResponse({"ok": True})

    def delete(self, request: HttpRequest, tag_id: int):
        obj = FileTag.objects.filter(id=tag_id).first()
        if not obj:
            return JsonResponse({"ok": False, "error": "标签不存在"}, status=404)
        obj.delete()
        return JsonResponse({"ok": True})

@method_decorator(csrf_exempt, name='dispatch')
class FileFolderDetailApiView(View):
    def put(self, request: HttpRequest, folder_id: int):
        folder = FileFolder.objects.filter(id=folder_id).first()
        if not folder:
            return JsonResponse({"ok": False, "error": "文件夹不存在"}, status=404)
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)
        if "name" in body:
            name = str(body.get("name") or "").strip()
            if not name:
                return JsonResponse({"ok": False, "error": "文件夹名称不能为空"}, status=400)
            folder.name = name
        if "sort_order" in body:
            folder.sort_order = int(body.get("sort_order") or 0)
        if "parent_id" in body:
            parent_id = body.get("parent_id")
            if parent_id in ("", None):
                folder.parent = None
            else:
                try:
                    parent_id_int = int(parent_id)
                except (TypeError, ValueError):
                    return JsonResponse({"ok": False, "error": "parent_id 非法"}, status=400)
                if parent_id_int == folder.id:
                    return JsonResponse({"ok": False, "error": "父级不能是自己"}, status=400)
                parent = FileFolder.objects.filter(id=parent_id_int).first()
                if not parent:
                    return JsonResponse({"ok": False, "error": "父级文件夹不存在"}, status=404)
                folder.parent = parent
        if "color" in body:
            folder.color = str(body.get("color") or "#22c55e").strip() or "#22c55e"
        try:
            folder.save()
        except IntegrityError:
            return JsonResponse({"ok": False, "error": "同级文件夹名称重复"}, status=409)
        return JsonResponse({"ok": True})

    def delete(self, request: HttpRequest, folder_id: int):
        obj = FileFolder.objects.filter(id=folder_id).first()
        if not obj:
            return JsonResponse({"ok": False, "error": "文件夹不存在"}, status=404)
        obj.delete()
        return JsonResponse({"ok": True})

@method_decorator(csrf_exempt, name='dispatch')
class FileChunkUploadView(View):
    """
    POST /files/api/chunk/upload/

    接收单个分块并永久保存到服务器：
    MEDIA_ROOT/files/{year}/{month}/{day}/{blake3_hash}/{chunk_uuid}.chunk

    服务器不做合并，只保存分块文件。
    """

    # 让 CSRF 校验保持在 Django 默认行为（前端会带 X-CSRFToken）
    def post(self, request: HttpRequest):
        chunk_file = request.FILES.get("chunk")
        blake3_hash = (request.POST.get("blake3_hash") or "").strip().lower()
        original_name = (request.POST.get("original_name") or "").strip()
        uploaded_at_str = (request.POST.get("uploaded_at") or "").strip()

        try:
            chunk_index = int(request.POST.get("chunk_index"))
            total_chunks = int(request.POST.get("total_chunks"))
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "chunk_index/total_chunks 必须是整数"}, status=400)

        if not chunk_file:
            return JsonResponse({"ok": False, "error": "缺少上传分块文件：chunk"}, status=400)
        if not blake3_hash or not _BLAKE3_HEX_RE.match(blake3_hash):
            return JsonResponse({"ok": False, "error": "blake3_hash 非法（期望 64 位小写十六进制）"}, status=400)
        if total_chunks <= 0 or total_chunks > FILES_MAX_TOTAL_CHUNKS:
            return JsonResponse({"ok": False, "error": "total_chunks 不合法"}, status=400)
        if chunk_index < 0 or total_chunks <= 0 or chunk_index >= total_chunks:
            return JsonResponse({"ok": False, "error": "chunk_index/total_chunks 参数不合法"}, status=400)
        original_name = os.path.basename(original_name)
        if not original_name:
            return JsonResponse({"ok": False, "error": "original_name 不能为空"}, status=400)
        if len(original_name) > FILES_MAX_ORIGINAL_NAME_LEN:
            return JsonResponse({"ok": False, "error": "original_name 太长"}, status=400)

        chunk_size = int(getattr(chunk_file, "size", 0) or 0)
        if FILES_MAX_CHUNK_SIZE > 0 and chunk_size > FILES_MAX_CHUNK_SIZE:
            return JsonResponse(
                {"ok": False, "error": f"chunk 文件过大（{chunk_size} > {FILES_MAX_CHUNK_SIZE}）"},
                status=413,
            )

        # 为了便于“分块级别”去重/幂等，这里采用确定性 UUID：
        # 同一文件（blake3_hash）同一分块下标（chunk_index）会生成同一个 chunk_uuid。
        chunk_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"{blake3_hash}:{chunk_index}")

        try:
            uploaded_at_dt = None
            if uploaded_at_str:
                uploaded_at_dt = parse_datetime(uploaded_at_str)
                if uploaded_at_dt is None:
                    return JsonResponse({"ok": False, "error": "uploaded_at 非法"}, status=400)
                if uploaded_at_dt.tzinfo is None:
                    uploaded_at_dt = timezone.make_aware(uploaded_at_dt, dt_timezone.utc)

            storage_path = get_chunk_storage_path(
                blake3_hash=blake3_hash,
                chunk_uuid=str(chunk_uuid),
                uploaded_at=uploaded_at_dt or timezone.now(),
            )
            saved_info = save_chunk_file(chunk_file=chunk_file, storage_path=storage_path)
        except ValueError as e:
            return JsonResponse({"ok": False, "error": str(e)}, status=409)

        return JsonResponse(
            {
                "ok": True,
                "chunk_uuid": str(chunk_uuid),
                "chunk_index": chunk_index,
                "total_chunks": total_chunks,
                "size": saved_info.get("size"),
            }
        )

@method_decorator(csrf_exempt, name='dispatch')
class FileUploadCompleteView(View):
    """
    POST /files/api/upload/complete/

    所有分块上传完成后，前端提交 source_file_data：
    - 由前端负责生成 JSON（含 chunk_uuid 列表）
    - 服务器只创建/更新 FileInfo 元数据记录

    服务器不进行任何合并操作。
    """

    @transaction.atomic
    def post(self, request: HttpRequest):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)

        source_file_data = body.get("source_file_data", body)
        if not isinstance(source_file_data, dict):
            return JsonResponse({"ok": False, "error": "source_file_data 必须为对象"}, status=400)

        required_keys = [
            "upload_id",
            "blake3_hash",
            "total_chunks",
            "chunk_size",
            "total_size",
            "original_name",
            "chunks",
            "uploaded_at",
        ]
        for k in required_keys:
            if k not in source_file_data:
                return JsonResponse({"ok": False, "error": f"缺少字段：{k}"}, status=400)

        blake3_hash = str(source_file_data.get("blake3_hash") or "").strip().lower()
        original_name = str(source_file_data.get("original_name") or "").strip()
        chunk_size = int(source_file_data.get("chunk_size") or 0)
        total_size = int(source_file_data.get("total_size") or 0)
        total_chunks = int(source_file_data.get("total_chunks") or 0)
        chunks = source_file_data.get("chunks") or []
        uploaded_at = str(source_file_data.get("uploaded_at") or "").strip()
        upload_id = source_file_data.get("upload_id")

        # 可选媒体属性（由前端提取并提交）
        width = source_file_data.get("width")
        height = source_file_data.get("height")
        duration = source_file_data.get("duration")
        thumbnail = source_file_data.get("thumbnail") or {}

        # 上传页可选业务字段
        album = source_file_data.get("album")
        subject = source_file_data.get("subject")
        category_ids = _parse_id_list(source_file_data.get("category_ids"))
        tag_ids = _parse_id_list(source_file_data.get("tag_ids"))
        folder_id = source_file_data.get("folder_id")
        relative_dir_path = str(source_file_data.get("relative_dir_path") or "").strip()

        if not blake3_hash or not _BLAKE3_HEX_RE.match(blake3_hash):
            return JsonResponse({"ok": False, "error": "blake3_hash 非法（期望 64 位小写十六进制）"}, status=400)
        original_name = os.path.basename(original_name)
        if not original_name:
            return JsonResponse({"ok": False, "error": "original_name 不能为空"}, status=400)
        if len(original_name) > FILES_MAX_ORIGINAL_NAME_LEN:
            return JsonResponse({"ok": False, "error": "original_name 太长"}, status=400)
        if chunk_size <= 0 or chunk_size > FILES_MAX_CHUNK_SIZE:
            return JsonResponse({"ok": False, "error": "chunk_size 不合法"}, status=400)
        if total_chunks <= 0 or total_chunks > FILES_MAX_TOTAL_CHUNKS or total_size < 0:
            return JsonResponse({"ok": False, "error": "total_chunks/total_size 不合法"}, status=400)
        if not isinstance(chunks, list) or len(chunks) != total_chunks:
            return JsonResponse(
                {"ok": False, "error": "chunks 数量必须等于 total_chunks"},
                status=400,
            )
        if not uploaded_at:
            return JsonResponse({"ok": False, "error": "uploaded_at 不能为空"}, status=400)
        if upload_id is None or str(upload_id).strip() == "":
            return JsonResponse({"ok": False, "error": "upload_id 不能为空"}, status=400)

        uploaded_at_dt = parse_datetime(uploaded_at)
        if uploaded_at_dt is None:
            return JsonResponse({"ok": False, "error": "uploaded_at 非法"}, status=400)
        if uploaded_at_dt.tzinfo is None:
            uploaded_at_dt = timezone.make_aware(uploaded_at_dt, dt_timezone.utc)

        # 为了阻止客户端“伪造 chunk_uuid / 伪造文件完成”，这里在可控规模内做落盘一致性校验。
        # 大文件（chunk 很多）会跳过完整校验，避免完成接口变成巨量 IO。
        verify_all = total_chunks <= FILES_VERIFY_CHUNKS_MAX
        to_verify_indexes = list(range(total_chunks)) if verify_all else [0, total_chunks - 1]
        for idx in to_verify_indexes:
            expected_chunk_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"{blake3_hash}:{idx}")
            expected_path = get_chunk_storage_path(
                blake3_hash=blake3_hash,
                chunk_uuid=str(expected_chunk_uuid),
                uploaded_at=uploaded_at_dt,
            )
            if not os.path.exists(expected_path):
                return JsonResponse(
                    {"ok": False, "error": f"缺少分块文件：chunk_index={idx}"},
                    status=409,
                )

        # 仅保存必要元数据，避免 source_file_data 里包含巨大 chunks 列表导致数据库膨胀与信任边界模糊。
        sanitized_source_file_data = {
            "upload_id": upload_id,
            "blake3_hash": blake3_hash,
            "total_chunks": total_chunks,
            "chunk_size": chunk_size,
            "total_size": total_size,
            "original_name": original_name,
            "uploaded_at": uploaded_at,
        }

        # 基于文件后缀做一个基础归类（不影响你要求的“分块不合并”）
        _, ext = os.path.splitext(original_name)
        ext = ext.lstrip(".").lower() if ext else ""

        mime_type, _ = mimetypes.guess_type(original_name)
        mime_type = mime_type or "unknown"

        # 文件大类：保持简单、可扩展
        if ext in {"mp4", "mkv", "webm", "mov", "avi"}:
            file_type = "video"
        elif ext in {"mp3", "wav", "flac", "aac", "ogg"}:
            file_type = "audio"
        elif ext in {"jpg", "jpeg", "png", "gif", "webp", "bmp"}:
            file_type = "image"
        else:
            file_type = "unknown"

        try:
            # select_for_update 保证同一 blake3_hash 的并发创建/更新是串行的
            info = FileInfo.objects.select_for_update().filter(blake3_hash=blake3_hash).first()
            existed = info is not None
            if info is None:
                info = FileInfo(blake3_hash=blake3_hash, code=uuid.uuid4())

            info.name = original_name
            info.size = total_size
            info.file_type = file_type
            info.mime_type = mime_type
            info.extension = ext or None
            info.storage_mode = "chunked"
            info.source_file_data = sanitized_source_file_data
            info.status = FileInfo.Status.ENABLE
            info.is_deleted = False
            info.uploaded_at = uploaded_at_dt

            # 同步：source_addr 保存上传落盘目录（相对 MEDIA_ROOT）
            storage_dir = get_file_storage_dir(blake3_hash=blake3_hash, uploaded_at=uploaded_at_dt)
            info.source_addr = os.path.relpath(storage_dir, start=str(settings.MEDIA_ROOT)).replace("\\", "/")

            # 同步：album/subject（上传页可选输入）
            if album is not None:
                album_str = str(album).strip()
                if album_str == "":
                    info.album = None
                else:
                    info.album = album_str[:255]
            if subject is not None:
                subject_str = str(subject).strip()
                info.subject = subject_str if subject_str != "" else None

            # 写入媒体属性（可选）
            if width is not None:
                try:
                    info.width = int(width)
                except (TypeError, ValueError):
                    info.width = None
            if height is not None:
                try:
                    info.height = int(height)
                except (TypeError, ValueError):
                    info.height = None
            if duration is not None:
                try:
                    d = float(duration)
                    info.duration = d if d >= 0 else None
                except (TypeError, ValueError):
                    info.duration = None

            # 写入缩略图（密文由前端生成并上传）
            # thumbnail 期望结构：
            # {
            #   "ciphertext_b64": "...",
            #   "iv_b64": "...",
            #   "salt_b64": "...",
            #   "iterations": 150000,
            #   "format": "image/jpeg",
            #   "thumb_width": 320,
            #   "thumb_height": 180
            # }
            if isinstance(thumbnail, dict) and thumbnail.get("ciphertext_b64"):
                thumb_ciphertext_b64 = thumbnail.get("ciphertext_b64") or ""
                try:
                    thumb_bytes = base64.b64decode(thumb_ciphertext_b64.encode("utf-8"))
                except (binascii.Error, ValueError):
                    return JsonResponse({"ok": False, "error": "thumbnail ciphertext_b64 非法"}, status=400)

                thumb_path = os.path.join(storage_dir, f"{info.code}.thumb.enc")
                save_atomic_bytes(data=thumb_bytes, storage_path=thumb_path)

                # 保存缩略图信息到 DB（不存密文，密文已落盘）
                info.thumbnail_addr = os.path.relpath(thumb_path, start=str(settings.MEDIA_ROOT)).replace("\\", "/")
                info.thumbnail_format = thumbnail.get("format") or "image/jpeg"
                if thumbnail.get("thumb_width") is not None:
                    try:
                        info.thumbnail_width = int(thumbnail.get("thumb_width"))
                    except (TypeError, ValueError):
                        info.thumbnail_width = None
                if thumbnail.get("thumb_height") is not None:
                    try:
                        info.thumbnail_height = int(thumbnail.get("thumb_height"))
                    except (TypeError, ValueError):
                        info.thumbnail_height = None

                # 让前端能解密：保存 KDF/AEAD 所需参数（仍然不包含密文）
                thumb_crypto = {
                    "algo": thumbnail.get("algo") or "AES-GCM",
                    "iterations": thumbnail.get("iterations"),
                    "salt_b64": thumbnail.get("salt_b64"),
                    "iv_b64": thumbnail.get("iv_b64"),
                    "format": info.thumbnail_format,
                    "thumb_width": info.thumbnail_width,
                    "thumb_height": info.thumbnail_height,
                }
                if not isinstance(info.source_file_data, dict) or info.source_file_data is None:
                    info.source_file_data = {}
                info.source_file_data["thumbnail_crypto"] = thumb_crypto

            info.save()

        except IntegrityError:
            # 并发创建 blake3_hash 时触发唯一约束：重取后更新。
            existed = True
            try:
                info = FileInfo.objects.get(blake3_hash=blake3_hash)
                info.name = original_name
                info.size = total_size
                info.file_type = file_type
                info.mime_type = mime_type
                info.extension = ext or None
                info.storage_mode = "chunked"
                existing_data = info.source_file_data if isinstance(info.source_file_data, dict) else {}
                merged = dict(existing_data)
                merged.update(sanitized_source_file_data)
                info.source_file_data = merged
                info.status = FileInfo.Status.ENABLE
                info.is_deleted = False
                info.uploaded_at = uploaded_at_dt

                storage_dir = get_file_storage_dir(blake3_hash=blake3_hash, uploaded_at=uploaded_at_dt)
                info.source_addr = os.path.relpath(storage_dir, start=str(settings.MEDIA_ROOT)).replace("\\", "/")

                # 同步：album/subject（上传页可选输入）
                if album is not None:
                    album_str = str(album).strip()
                    info.album = album_str[:255] if album_str != "" else None
                if subject is not None:
                    subject_str = str(subject).strip()
                    info.subject = subject_str if subject_str != "" else None

                # 尽力同步媒体属性（并发时以已存在的数据为准）
                if width is not None:
                    try:
                        info.width = int(width)
                    except (TypeError, ValueError):
                        info.width = None
                if height is not None:
                    try:
                        info.height = int(height)
                    except (TypeError, ValueError):
                        info.height = None
                if duration is not None:
                    try:
                        d = float(duration)
                        info.duration = d if d >= 0 else None
                    except (TypeError, ValueError):
                        info.duration = None

                # 缩略图：如果已有则不覆盖（密文是随机加密的）
                if (
                    isinstance(thumbnail, dict)
                    and thumbnail.get("ciphertext_b64")
                    and not info.thumbnail_addr
                ):
                    thumb_ciphertext_b64 = thumbnail.get("ciphertext_b64") or ""
                    try:
                        thumb_bytes = base64.b64decode(thumb_ciphertext_b64.encode("utf-8"))
                    except (binascii.Error, ValueError):
                        return JsonResponse({"ok": False, "error": "thumbnail ciphertext_b64 非法"}, status=400)

                    thumb_path = os.path.join(storage_dir, f"{info.code}.thumb.enc")
                    save_atomic_bytes(data=thumb_bytes, storage_path=thumb_path)
                    info.thumbnail_addr = os.path.relpath(thumb_path, start=str(settings.MEDIA_ROOT)).replace("\\", "/")
                    info.thumbnail_format = thumbnail.get("format") or "image/jpeg"
                    if thumbnail.get("thumb_width") is not None:
                        try:
                            info.thumbnail_width = int(thumbnail.get("thumb_width"))
                        except (TypeError, ValueError):
                            info.thumbnail_width = None
                    if thumbnail.get("thumb_height") is not None:
                        try:
                            info.thumbnail_height = int(thumbnail.get("thumb_height"))
                        except (TypeError, ValueError):
                            info.thumbnail_height = None

                    thumb_crypto = {
                        "algo": thumbnail.get("algo") or "AES-GCM",
                        "iterations": thumbnail.get("iterations"),
                        "salt_b64": thumbnail.get("salt_b64"),
                        "iv_b64": thumbnail.get("iv_b64"),
                        "format": info.thumbnail_format,
                        "thumb_width": info.thumbnail_width,
                        "thumb_height": info.thumbnail_height,
                    }
                    if not isinstance(info.source_file_data, dict) or info.source_file_data is None:
                        info.source_file_data = {}
                    info.source_file_data["thumbnail_crypto"] = thumb_crypto
                info.save()
            except Exception as e:
                return JsonResponse({"ok": False, "error": f"保存 FileInfo 失败：{str(e)}"}, status=500)
        except Exception as e:
            return JsonResponse({"ok": False, "error": f"保存 FileInfo 失败：{str(e)}"}, status=500)

        target_folder = None
        if folder_id:
            try:
                target_folder = FileFolder.objects.filter(id=int(folder_id)).first()
            except (TypeError, ValueError):
                target_folder = None
        if relative_dir_path:
            target_folder = FileFolder.get_or_create_by_relative_path(relative_dir_path, root_folder=target_folder)

        if target_folder:
            FileInFolder.objects.update_or_create(
                file_info=info,
                folder=target_folder,
                defaults={"display_name": info.name},
            )

        if category_ids:
            valid_categories = list(FileCategory.objects.filter(id__in=category_ids))
            FileCategoryRelationship.objects.filter(file_info=info).exclude(
                category_id__in=[c.id for c in valid_categories]
            ).delete()
            for category in valid_categories:
                FileCategoryRelationship.objects.get_or_create(file_info=info, category=category)

        if tag_ids:
            valid_tags = list(FileTag.objects.filter(id__in=tag_ids))
            FileTagRelationship.objects.filter(file_info=info).exclude(
                tag_id__in=[t.id for t in valid_tags]
            ).delete()
            for tag in valid_tags:
                FileTagRelationship.objects.get_or_create(file_info=info, tag=tag)

        return JsonResponse(
            {
                "ok": True,
                "code": str(info.code),
                "id": info.id,
                "blake3_hash": info.blake3_hash,
                "name": info.name,
                "size": info.size,
                "storage_mode": info.storage_mode,
                "existed": existed,
            }
        )


class FileListView(View):
    """
    GET /files/api/list/

    支持：
    - 按文件夹：folder_id / folder_path
    - 按分类：category_id
    - 按标签：tag_id
    - 搜索：q（按 文件名/BLAKE3/分类名/标签名/文件夹名 做模糊匹配）
    - 分页：page / page_size
    """

    def get(self, request: HttpRequest):
        q = (request.GET.get("q") or "").strip()
        folder_id = request.GET.get("folder_id")
        folder_path = (request.GET.get("folder_path") or "").strip()
        category_id = request.GET.get("category_id")
        tag_id = request.GET.get("tag_id")
        sort_by = (request.GET.get("sort_by") or "created_time").strip()
        sort_dir = (request.GET.get("sort_dir") or "desc").strip().lower()

        try:
            page = int(request.GET.get("page") or 1)
        except ValueError:
            page = 1
        try:
            page_size = int(request.GET.get("page_size") or 20)
        except ValueError:
            page_size = 20
        page_size = max(1, min(page_size, 50))
        page = max(1, page)

        queryset = FileInfo.objects.filter(is_deleted=False, status=FileInfo.Status.ENABLE).only(
            "id",
            "code",
            "name",
            "size",
            "extension",
            "blake3_hash",
            "storage_mode",
            "level",
            "created_time",
            "uploaded_at",
            "width",
            "height",
            "duration",
            "thumbnail_addr",
            "source_addr",
            "album",
            "subject",
            "file_type",
            "hls_addr",
            "mime_type",
        )

        # 过滤：文件夹
        if folder_id:
            try:
                queryset = queryset.filter(folder_links__folder_id=int(folder_id))
            except ValueError:
                pass
        if folder_path:
            queryset = queryset.filter(folder_links__folder__path=folder_path)

        # 过滤：分类
        if category_id:
            try:
                queryset = queryset.filter(categories__category_id=int(category_id))
            except ValueError:
                pass

        # 过滤：标签
        if tag_id:
            try:
                queryset = queryset.filter(tags__tag_id=int(tag_id))
            except ValueError:
                pass

        # 搜索
        if q:
            queryset = queryset.filter(
                Q(name__icontains=q)
                | Q(blake3_hash__icontains=q)
                | Q(categories__category__name__icontains=q)
                | Q(tags__tag__name__icontains=q)
                | Q(folder_links__folder__name__icontains=q)
                | Q(folder_links__folder__path__icontains=q)
            )

        queryset = (
            queryset.distinct()
            .annotate(rating_avg=Avg("ratings__score"), rating_count=Count("ratings"))
            .prefetch_related(
                Prefetch("folder_links", queryset=FileInFolder.objects.select_related("folder")),
                Prefetch("categories", queryset=FileCategoryRelationship.objects.select_related("category")),
                Prefetch("tags", queryset=FileTagRelationship.objects.select_related("tag")),
            )
        )
        if sort_by == "rating":
            if sort_dir == "asc":
                queryset = queryset.order_by("rating_avg", "rating_count", "-created_time")
            else:
                queryset = queryset.order_by("-rating_avg", "-rating_count", "-created_time")
        else:
            sort_field_map = {
                "created_time": "created_time",
                "name": "name",
                "size": "size",
            }
            sort_field = sort_field_map.get(sort_by, "created_time")
            order_expr = f"-{sort_field}" if sort_dir != "asc" else sort_field
            queryset = queryset.order_by(order_expr)

        paginator = Paginator(queryset, page_size)
        page_obj = paginator.get_page(page)

        def to_iso_z(dt):
            # 统一输出：例如 2026-03-25T14:30:00Z（忽略时区偏移）
            if not dt:
                return None
            if dt.tzinfo is None:
                dt = timezone.make_aware(dt, dt_timezone.utc)
            return dt.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z")

        items = []
        for f in page_obj.object_list:
            # prefetch_related 会把 related_name 绑定成 RelatedManager，因此需要使用 .all() 取出可迭代结果
            folder_links = getattr(f, "folder_links", None)
            if hasattr(folder_links, "all"):
                folder_links = folder_links.all()
            folders = [
                {
                    "id": link.folder.id,
                    "name": link.folder.name,
                    "path": link.folder.path,
                    "color": link.folder.color,
                }
                for link in (folder_links or [])
                if getattr(link, "folder", None)
            ]

            categories_links = getattr(f, "categories", None)
            if hasattr(categories_links, "all"):
                categories_links = categories_links.all()
            categories = [
                {
                    "id": rel.category.id,
                    "name": rel.category.name,
                    "path": rel.category.path,
                    "color": rel.category.color,
                }
                for rel in (categories_links or [])
                if getattr(rel, "category", None)
            ]

            tags_links = getattr(f, "tags", None)
            if hasattr(tags_links, "all"):
                tags_links = tags_links.all()
            tags = [
                {
                    "id": rel.tag.id,
                    "name": rel.tag.name,
                    "color": rel.tag.color,
                }
                for rel in (tags_links or [])
                if getattr(rel, "tag", None)
            ]
            items.append(
                {
                    "id": f.id,
                    "code": str(f.code),
                    "name": f.name,
                    "size": f.size,
                    "extension": f.extension,
                    "blake3_hash": f.blake3_hash,
                    "storage_mode": f.storage_mode,
                    "level": f.level,
                    "created_time": to_iso_z(f.created_time),
                    "uploaded_at": to_iso_z(getattr(f, "uploaded_at", None)),
                    "width": f.width,
                    "height": f.height,
                    "duration": f.duration,
                    "thumbnail_addr": f.thumbnail_addr,
                    "source_addr": getattr(f, "source_addr", None),
                    "album": getattr(f, "album", None),
                    "subject": getattr(f, "subject", None),
                    "file_type": f.file_type,
                    "hls_addr": f.hls_addr,
                    "hls_ready": _hls_file_exists(f.hls_addr),
                    "rating_avg": (round(float(f.rating_avg), 2) if f.rating_avg is not None else None),
                    "rating_count": int(f.rating_count or 0),
                    "folders": folders,
                    "categories": categories,
                    "tags": tags,
                }
            )

        return JsonResponse(
            {
                "ok": True,
                "page": page_obj.number,
                "page_size": page_size,
                "total": paginator.count,
                "total_pages": paginator.num_pages,
                "items": items,
            }
        )


class FileThumbnailGetView(View):
    """
    获取加密缩略图（不解密）

    GET /files/api/thumbnail/get/?id=<FileInfo.id>

    响应示例：
    {
      "ok": true,
      "id": 1,
      "format": "image/jpeg",
      "thumb_width": 320,
      "thumb_height": 180,
      "thumbnail_crypto": { "algo": "...", "iterations": 150000, "salt_b64": "...", "iv_b64": "..." },
      "ciphertext_b64": "..."
    }
    """

    def get(self, request: HttpRequest):
        file_id = (request.GET.get("id") or "").strip()
        if not file_id:
            return JsonResponse({"ok": False, "error": "缺少参数：id"}, status=400)
        try:
            file_id_int = int(file_id)
        except ValueError:
            return JsonResponse({"ok": False, "error": "id 非法"}, status=400)

        info = FileInfo.objects.filter(
            id=file_id_int, is_deleted=False, status=FileInfo.Status.ENABLE
        ).first()
        if not info or not info.thumbnail_addr:
            return JsonResponse({"ok": False, "error": "缩略图不存在"}, status=404)

        thumb_path = os.path.join(str(settings.MEDIA_ROOT), info.thumbnail_addr)
        if not os.path.exists(thumb_path):
            return JsonResponse({"ok": False, "error": "缩略图文件不存在"}, status=404)

        with open(thumb_path, "rb") as f:
            ciphertext_bytes = f.read()
        ciphertext_b64 = base64.b64encode(ciphertext_bytes).decode("utf-8")

        thumb_crypto = {}
        if isinstance(info.source_file_data, dict):
            thumb_crypto = info.source_file_data.get("thumbnail_crypto") or {}

        return JsonResponse(
            {
                "ok": True,
                "id": info.id,
                "format": info.thumbnail_format,
                "thumb_width": info.thumbnail_width,
                "thumb_height": info.thumbnail_height,
                "thumbnail_crypto": thumb_crypto,
                "ciphertext_b64": ciphertext_b64,
            }
        )


class FileDownloadView(View):
    """
    按分块流式下载文件。

    GET /files/api/download/?id=<FileInfo.id>
    """

    def get(self, request: HttpRequest):
        file_id = (request.GET.get("id") or "").strip()
        if not file_id:
            return JsonResponse({"ok": False, "error": "缺少参数：id"}, status=400)
        try:
            file_id_int = int(file_id)
        except ValueError:
            return JsonResponse({"ok": False, "error": "id 非法"}, status=400)

        info = FileInfo.objects.filter(
            id=file_id_int,
            is_deleted=False,
            status=FileInfo.Status.ENABLE,
        ).first()
        if not info:
            return JsonResponse({"ok": False, "error": "文件不存在"}, status=404)

        chunk_paths, err = _collect_chunk_paths(info)
        if err:
            return JsonResponse({"ok": False, "error": f"{err}，无法下载"}, status=409)

        def iter_chunks(paths):
            for path in paths:
                with open(path, "rb") as f:
                    while True:
                        data = f.read(FILES_STREAM_CHUNK_SIZE)
                        if not data:
                            break
                        yield data

        filename = info.name or f"{info.blake3_hash}.bin"
        resp = StreamingHttpResponse(
            iter_chunks(chunk_paths),
            content_type=(info.mime_type if info.mime_type and info.mime_type != "unknown" else "application/octet-stream"),
        )
        resp["Content-Disposition"] = f'attachment; filename="{filename}"'
        resp["Content-Length"] = str(info.size or 0)
        return resp


class FilePreviewMetaView(View):
    def get(self, request: HttpRequest):
        file_id = (request.GET.get("id") or "").strip()
        if not file_id:
            return JsonResponse({"ok": False, "error": "缺少参数：id"}, status=400)
        try:
            file_id_int = int(file_id)
        except ValueError:
            return JsonResponse({"ok": False, "error": "id 非法"}, status=400)

        info = FileInfo.objects.filter(id=file_id_int, is_deleted=False, status=FileInfo.Status.ENABLE).first()
        if not info:
            return JsonResponse({"ok": False, "error": "文件不存在"}, status=404)

        hls_ready = _hls_file_exists(info.hls_addr)
        media_prefix = "/" + str(settings.MEDIA_URL).strip("/")
        return JsonResponse(
            {
                "ok": True,
                "id": info.id,
                "name": info.name,
                "mime_type": info.mime_type,
                "file_type": info.file_type,
                "hls_addr": info.hls_addr,
                "hls_ready": hls_ready,
                "stream_url": f"/files/api/preview/stream/?id={info.id}",
                "hls_url": (f"{media_prefix}/{info.hls_addr}") if (hls_ready and info.hls_addr) else None,
            }
        )


class FilePreviewStreamView(View):
    def get(self, request: HttpRequest):
        file_id = (request.GET.get("id") or "").strip()
        if not file_id:
            return JsonResponse({"ok": False, "error": "缺少参数：id"}, status=400)
        try:
            file_id_int = int(file_id)
        except ValueError:
            return JsonResponse({"ok": False, "error": "id 非法"}, status=400)

        info = FileInfo.objects.filter(id=file_id_int, is_deleted=False, status=FileInfo.Status.ENABLE).first()
        if not info:
            return JsonResponse({"ok": False, "error": "文件不存在"}, status=404)

        chunk_paths, err = _collect_chunk_paths(info)
        if err:
            return JsonResponse({"ok": False, "error": f"{err}，无法预览"}, status=409)

        def iter_chunks(paths):
            for path in paths:
                with open(path, "rb") as f:
                    while True:
                        data = f.read(FILES_STREAM_CHUNK_SIZE)
                        if not data:
                            break
                        yield data

        filename = info.name or f"{info.blake3_hash}.bin"
        resp = StreamingHttpResponse(
            iter_chunks(chunk_paths),
            content_type=(info.mime_type if info.mime_type and info.mime_type != "unknown" else "application/octet-stream"),
        )
        resp["Content-Disposition"] = f'inline; filename="{filename}"'
        resp["Content-Length"] = str(info.size or 0)
        return resp


class FileGenerateHlsView(View):
    @transaction.atomic
    def post(self, request: HttpRequest):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)
        file_id = body.get("id")
        try:
            file_id_int = int(file_id)
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "id 非法"}, status=400)

        info = FileInfo.objects.select_for_update().filter(id=file_id_int, is_deleted=False, status=FileInfo.Status.ENABLE).first()
        if not info:
            return JsonResponse({"ok": False, "error": "文件不存在"}, status=404)
        if info.file_type != "video":
            return JsonResponse({"ok": False, "error": "仅视频文件支持生成 HLS"}, status=400)

        if info.hls_addr and _hls_file_exists(info.hls_addr):
            return JsonResponse({"ok": True, "already_ready": True, "hls_addr": info.hls_addr})

        chunk_paths, err = _collect_chunk_paths(info)
        if err:
            return JsonResponse({"ok": False, "error": f"{err}，无法生成 HLS"}, status=409)

        uploaded_at_dt = getattr(info, "uploaded_at", None)
        if uploaded_at_dt is None and isinstance(info.source_file_data, dict):
            uploaded_at_text = str(info.source_file_data.get("uploaded_at") or "").strip()
            if uploaded_at_text:
                uploaded_at_dt = parse_datetime(uploaded_at_text)
                if uploaded_at_dt and uploaded_at_dt.tzinfo is None:
                    uploaded_at_dt = timezone.make_aware(uploaded_at_dt, dt_timezone.utc)
        if uploaded_at_dt is None:
            uploaded_at_dt = timezone.now()
        uploaded_at_dt = uploaded_at_dt.astimezone(dt_timezone.utc)

        hls_rel_dir = (
            f"hls/{uploaded_at_dt.year:04d}/{uploaded_at_dt.month:02d}/{uploaded_at_dt.day:02d}/{info.blake3_hash}"
        )
        hls_abs_dir = os.path.join(str(settings.MEDIA_ROOT), hls_rel_dir)
        os.makedirs(hls_abs_dir, exist_ok=True)
        hls_abs_index = os.path.join(hls_abs_dir, "index.m3u8")

        with tempfile.NamedTemporaryFile(suffix=(f".{info.extension}" if info.extension else ".bin"), delete=False) as tmp:
            tmp_path = tmp.name
            for path in chunk_paths:
                with open(path, "rb") as chunk_file:
                    while True:
                        data = chunk_file.read(1024 * 1024)
                        if not data:
                            break
                        tmp.write(data)

        try:
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                tmp_path,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-start_number",
                "0",
                "-hls_time",
                "6",
                "-hls_list_size",
                "0",
                "-hls_segment_filename",
                os.path.join(hls_abs_dir, "seg_%06d.ts"),
                "-f",
                "hls",
                hls_abs_index,
            ]
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FILES_HLS_GENERATE_TIMEOUT,
                check=False,
            )
            if proc.returncode != 0:
                if os.path.exists(hls_abs_index):
                    try:
                        os.remove(hls_abs_index)
                    except OSError:
                        pass
                return JsonResponse({"ok": False, "error": f"ffmpeg 执行失败：{proc.stderr[-600:]}"}, status=500)
            if not os.path.exists(hls_abs_index):
                return JsonResponse({"ok": False, "error": "HLS 生成失败：未找到 index.m3u8"}, status=500)
            info.hls_addr = f"{hls_rel_dir}/index.m3u8".replace("\\", "/")
            info.save(update_fields=["hls_addr", "updated_time"])
            return JsonResponse({"ok": True, "hls_addr": info.hls_addr})
        except subprocess.TimeoutExpired:
            return JsonResponse({"ok": False, "error": f"ffmpeg 执行超时（>{FILES_HLS_GENERATE_TIMEOUT}秒）"}, status=504)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


class FileTreeView(View):
    def get(self, request: HttpRequest):
        folders = list(FileFolder.objects.only("id", "name", "path", "color", "parent_id").order_by("path"))
        files = (
            FileInfo.objects.filter(is_deleted=False, status=FileInfo.Status.ENABLE)
            .only("id", "name", "file_type", "size")
            .prefetch_related(Prefetch("folder_links", queryset=FileInFolder.objects.select_related("folder")))
            .order_by("-created_time")
        )
        folder_nodes = {}
        roots = []
        for folder in folders:
            folder_nodes[folder.id] = {
                "id": folder.id,
                "name": folder.name,
                "path": folder.path,
                "color": folder.color,
                "children": [],
                "files": [],
                "parent_id": folder.parent_id,
            }
        for folder in folders:
            node = folder_nodes[folder.id]
            if folder.parent_id and folder.parent_id in folder_nodes:
                folder_nodes[folder.parent_id]["children"].append(node)
            else:
                roots.append(node)

        ungrouped = []
        for f in files:
            links = list(f.folder_links.all()) if hasattr(f.folder_links, "all") else []
            file_item = {
                "id": f.id,
                "name": f.name,
                "file_type": f.file_type,
                "size": f.size,
            }
            if not links:
                ungrouped.append(file_item)
                continue
            for link in links:
                if link.folder_id in folder_nodes:
                    folder_nodes[link.folder_id]["files"].append(file_item)
        return JsonResponse({"ok": True, "roots": roots, "ungrouped_files": ungrouped})


class FileMoveView(View):
    @transaction.atomic
    def post(self, request: HttpRequest):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)

        file_id = body.get("file_id")
        target_folder_id = body.get("target_folder_id")
        try:
            file_id_int = int(file_id)
            target_folder_id_int = int(target_folder_id)
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "file_id/target_folder_id 非法"}, status=400)

        info = (
            FileInfo.objects.select_for_update()
            .filter(id=file_id_int, is_deleted=False, status=FileInfo.Status.ENABLE)
            .first()
        )
        if not info:
            return JsonResponse({"ok": False, "error": "文件不存在"}, status=404)
        folder = FileFolder.objects.filter(id=target_folder_id_int).first()
        if not folder:
            return JsonResponse({"ok": False, "error": "目标文件夹不存在"}, status=404)

        FileInFolder.objects.update_or_create(
            file_info=info,
            folder=folder,
            defaults={"display_name": info.name},
        )
        FileInFolder.objects.filter(file_info=info).exclude(folder=folder).delete()
        return JsonResponse({"ok": True})


class FileRateView(View):
    @transaction.atomic
    def post(self, request: HttpRequest):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "请求体必须是合法 JSON"}, status=400)

        file_id = body.get("file_id")
        score = body.get("score")
        try:
            file_id_int = int(file_id)
            score_int = int(score)
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "file_id/score 非法"}, status=400)
        if score_int < 1 or score_int > 5:
            return JsonResponse({"ok": False, "error": "score 必须在 1~5"}, status=400)

        info = (
            FileInfo.objects.select_for_update()
            .filter(id=file_id_int, is_deleted=False, status=FileInfo.Status.ENABLE)
            .first()
        )
        if not info:
            return JsonResponse({"ok": False, "error": "文件不存在"}, status=404)

        client_ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "unknown"))
        ua = request.META.get("HTTP_USER_AGENT", "")[:80]
        rater_key = f"{client_ip}|{ua}"

        FileRating.objects.update_or_create(
            file_info=info,
            rater_key=rater_key,
            defaults={"score": score_int},
        )

        stats = FileRating.objects.filter(file_info=info).aggregate(avg=Avg("score"), cnt=Count("id"))
        return JsonResponse(
            {
                "ok": True,
                "file_id": info.id,
                "rating_avg": (round(float(stats.get("avg")), 2) if stats.get("avg") is not None else None),
                "rating_count": int(stats.get("cnt") or 0),
            }
        )
