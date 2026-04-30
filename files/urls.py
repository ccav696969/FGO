from django.urls import path

from .views import (
    FileCategoryDetailApiView,
    FileCategoryApiView,
    FileChunkUploadView,
    FileDownloadView,
    FileFolderDetailApiView,
    FileFolderApiView,
    FileGenerateHlsView,
    FileListView,
    FilePreviewMetaView,
    FilePreviewStreamView,
    FileRateView,
    ShowcasePageView,
    FileTagDetailApiView,
    FileTagApiView,
    FileTreeView,
    FileThumbnailGetView,
    FileUploadCompleteView,
    FileUploadPageView,
    ManageFilesView,
    FileMoveView,
    TaxonomyManagePageView,
)

urlpatterns = [
    # 页面
    path("manage/", ManageFilesView.as_view(), name="files_manage"),
    path("taxonomy/", TaxonomyManagePageView.as_view(), name="files_taxonomy"),
    path("showcase/", ShowcasePageView.as_view(), name="files_showcase"),
    path("upload/", FileUploadPageView.as_view(), name="files_upload"),

    # API：分块上传（服务端不做合并）
    path("api/chunk/upload/", FileChunkUploadView.as_view(), name="files_api_chunk_upload"),
    path("api/upload/complete/", FileUploadCompleteView.as_view(), name="files_api_upload_complete"),
    path("api/list/", FileListView.as_view(), name="files_api_list"),
    path("api/tree/", FileTreeView.as_view(), name="files_api_tree"),
    path("api/file/move/", FileMoveView.as_view(), name="files_api_file_move"),
    path("api/rate/", FileRateView.as_view(), name="files_api_rate"),
    path("api/download/", FileDownloadView.as_view(), name="files_api_download"),
    path("api/preview/meta/", FilePreviewMetaView.as_view(), name="files_api_preview_meta"),
    path("api/preview/stream/", FilePreviewStreamView.as_view(), name="files_api_preview_stream"),
    path("api/hls/generate/", FileGenerateHlsView.as_view(), name="files_api_hls_generate"),
    path("api/thumbnail/get/", FileThumbnailGetView.as_view(), name="files_api_thumbnail_get"),
    path("api/categories/", FileCategoryApiView.as_view(), name="files_api_categories"),
    path("api/categories/<int:category_id>/", FileCategoryDetailApiView.as_view(), name="files_api_category_detail"),
    path("api/tags/", FileTagApiView.as_view(), name="files_api_tags"),
    path("api/tags/<int:tag_id>/", FileTagDetailApiView.as_view(), name="files_api_tag_detail"),
    path("api/folders/", FileFolderApiView.as_view(), name="files_api_folders"),
    path("api/folders/<int:folder_id>/", FileFolderDetailApiView.as_view(), name="files_api_folder_detail"),
]

