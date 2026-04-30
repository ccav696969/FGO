import uuid
from datetime import timezone as dt_timezone

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from files.models import (
    FileCategory,
    FileCategoryRelationship,
    FileFolder,
    FileInFolder,
    FileInfo,
    FileTag,
    FileTagRelationship,
)
from utils.file_utils import get_chunk_storage_path


class FileUtilsTests(TestCase):
    def test_get_chunk_storage_path_rejects_invalid_blake3_hash(self):
        with self.assertRaises(ValueError):
            get_chunk_storage_path(
                blake3_hash="invalid_hash",
                chunk_uuid=str(uuid.uuid4()),
                uploaded_at=timezone.now(),
            )

    def test_get_chunk_storage_path_rejects_path_traversal(self):
        with self.assertRaises(ValueError):
            get_chunk_storage_path(
                blake3_hash="../" * 20,
                chunk_uuid=str(uuid.uuid4()),
                uploaded_at=timezone.now(),
            )

    def test_get_chunk_storage_path_is_deterministic_on_same_day(self):
        blake3_hash = "a" * 64
        chunk_uuid = uuid.uuid4()

        uploaded_at1 = timezone.now()
        uploaded_at2 = uploaded_at1.replace(hour=1, minute=2, second=3, microsecond=0)

        p1 = get_chunk_storage_path(
            blake3_hash=blake3_hash,
            chunk_uuid=str(chunk_uuid),
            uploaded_at=uploaded_at1,
        )
        p2 = get_chunk_storage_path(
            blake3_hash=blake3_hash,
            chunk_uuid=str(chunk_uuid),
            uploaded_at=uploaded_at2,
        )
        self.assertEqual(p1, p2)
        expected_prefix = (
            str(settings.MEDIA_ROOT).replace("\\", "/")
            + f"/files/{uploaded_at1.year}/{uploaded_at1.month}/{uploaded_at1.day}/"
            + blake3_hash
        )
        self.assertIn(expected_prefix, p1.replace("\\", "/"))


class FileApiTests(TestCase):
    def setUp(self):
        self.category = FileCategory.objects.create(name="设计")
        self.tag = FileTag.objects.create(name="首页")
        self.folder = FileFolder.objects.create(name="项目文件")
        self.file_info = FileInfo.objects.create(
            blake3_hash="b" * 64,
            name="demo.jpg",
            size=1024,
            file_type="image",
            mime_type="image/jpeg",
            extension="jpg",
            uploaded_at=timezone.now(),
            source_file_data={
                "total_chunks": 1,
                "uploaded_at": timezone.now().astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z"),
            },
        )
        FileCategoryRelationship.objects.create(file_info=self.file_info, category=self.category)
        FileTagRelationship.objects.create(file_info=self.file_info, tag=self.tag)
        FileInFolder.objects.create(file_info=self.file_info, folder=self.folder, display_name=self.file_info.name)

    def test_pages_render(self):
        self.assertEqual(self.client.get(reverse("files_showcase")).status_code, 200)
        self.assertEqual(self.client.get(reverse("files_manage")).status_code, 200)
        self.assertEqual(self.client.get(reverse("files_upload")).status_code, 200)
        self.assertEqual(self.client.get(reverse("files_taxonomy")).status_code, 200)

    def test_list_api_returns_file_with_relationships(self):
        response = self.client.get(reverse("files_api_list"), {"page": 1, "page_size": 20})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["total"], 1)
        item = payload["items"][0]
        self.assertEqual(item["name"], "demo.jpg")
        self.assertEqual(item["categories"][0]["name"], "设计")
        self.assertEqual(item["tags"][0]["name"], "首页")
        self.assertEqual(item["folders"][0]["name"], "项目文件")

    def test_tree_api_returns_folder_and_file(self):
        response = self.client.get(reverse("files_api_tree"))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["roots"]), 1)
        self.assertEqual(payload["roots"][0]["name"], "项目文件")
        self.assertEqual(payload["roots"][0]["files"][0]["name"], "demo.jpg")

    def test_taxonomy_crud_endpoints(self):
        create_response = self.client.post(
            reverse("files_api_tags"),
            data='{"name":"活动页","color":"#ff6600"}',
            content_type="application/json",
        )
        self.assertEqual(create_response.status_code, 200)
        tag_id = create_response.json()["id"]

        update_response = self.client.put(
            reverse("files_api_tag_detail", kwargs={"tag_id": tag_id}),
            data='{"name":"活动页新版","color":"#ff7700"}',
            content_type="application/json",
        )
        self.assertEqual(update_response.status_code, 200)

        delete_response = self.client.delete(reverse("files_api_tag_detail", kwargs={"tag_id": tag_id}))
        self.assertEqual(delete_response.status_code, 200)

    def test_rate_api_creates_rating(self):
        response = self.client.post(
            reverse("files_api_rate"),
            data=f'{{"file_id": {self.file_info.id}, "score": 5}}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["rating_avg"], 5.0)
        self.assertEqual(payload["rating_count"], 1)
