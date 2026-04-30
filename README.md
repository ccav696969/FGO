# FGO 文件管理系统

基于 Django 6 构建的文件管理系统，提供分块上传、分类与标签维护、目录管理、展示页、预览页、缩略图获取、文件下载、评分以及视频 HLS 生成能力。

## 功能概览

- 分块上传文件，服务端只持久化分块，不在上传阶段合并原始文件
- 前端生成并加密图片 / 视频缩略图
- 分类、标签、目录三套基础数据维护
- 文件列表、树形浏览、展示页浏览
- 文件预览、下载、评分
- 视频 HLS 生成与播放

## 运行环境

- Python 3.10+
- Django 6.0.4
- SQLite
- 可选：Redis
- 可选：FFmpeg（视频 HLS 生成功能需要）

安装依赖：

```bash
pip install -r requirements.txt
```

初始化数据库：

```bash
python manage.py makemigrations files
python manage.py migrate
```

启动开发服务器：

```bash
python manage.py runserver
```

## 关键配置

配置文件：`fgo/settings.py`

- `DJANGO_SECRET_KEY`：生产环境必须显式配置
- `DJANGO_DEBUG`：默认 `true`
- `DJANGO_ALLOWED_HOSTS`：默认 `127.0.0.1,localhost`
- `USE_REDIS`：是否启用 Redis 缓存
- `REDIS_URL`：默认 `redis://127.0.0.1:6379/1`
- `SESSION_USE_REDIS`：是否将 Session 存入 Redis

静态与媒体目录：

- `STATIC_URL=/static/`
- `MEDIA_URL=/media/`
- `MEDIA_ROOT=BASE_DIR / "media"`

## 页面路由

- `GET /`：跳转到展示页
- `GET /files/showcase/`：展示页
- `GET /files/manage/`：文件管理页
- `GET /files/upload/`：上传页
- `GET /files/taxonomy/`：基础数据维护页

## API 总览

所有 `POST` / `PUT` / `DELETE` 请求在浏览器场景下都需要带上 `X-CSRFToken`。

### 1. 分块上传

#### `POST /files/api/chunk/upload/`

上传单个分块。

表单字段：

- `chunk`：分块文件
- `blake3_hash`：64 位十六进制哈希
- `chunk_index`：当前分块索引，从 `0` 开始
- `total_chunks`：总分块数
- `original_name`：原始文件名
- `uploaded_at`：ISO 8601 时间

示例：

```bash
curl -X POST "http://127.0.0.1:8000/files/api/chunk/upload/" \
  -F "chunk=@chunk-0.bin" \
  -F "blake3_hash=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" \
  -F "chunk_index=0" \
  -F "total_chunks=10" \
  -F "original_name=demo.mp4" \
  -F "uploaded_at=2026-04-24T12:00:00Z"
```

#### `POST /files/api/upload/complete/`

通知服务端上传完成并写入数据库。

请求体核心字段：

- `source_file_data.upload_id`
- `source_file_data.blake3_hash`
- `source_file_data.total_chunks`
- `source_file_data.chunk_size`
- `source_file_data.total_size`
- `source_file_data.original_name`
- `source_file_data.chunks`
- `source_file_data.uploaded_at`

可选字段：

- `width`
- `height`
- `duration`
- `thumbnail`
- `album`
- `subject`
- `category_ids`
- `tag_ids`
- `folder_id`
- `relative_dir_path`

示例：

```bash
curl -X POST "http://127.0.0.1:8000/files/api/upload/complete/" \
  -H "Content-Type: application/json" \
  -d '{
    "source_file_data": {
      "upload_id": "e8d8d9d8-6c57-4f7e-b4eb-d07c4af6de3f",
      "blake3_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "total_chunks": 2,
      "chunk_size": 8388608,
      "total_size": 10000000,
      "original_name": "demo.jpg",
      "chunks": [
        {"index": 0, "uuid": "11111111-1111-1111-1111-111111111111", "size": 8388608},
        {"index": 1, "uuid": "22222222-2222-2222-2222-222222222222", "size": 1611392}
      ],
      "uploaded_at": "2026-04-24T12:00:00Z",
      "category_ids": [1],
      "tag_ids": [2, 3],
      "folder_id": 4,
      "relative_dir_path": "相册/2026"
    }
  }'
```

### 2. 文件查询与树形结构

#### `GET /files/api/list/`

查询文件列表。

查询参数：

- `q`：关键字（文件名 / BLAKE3 / 分类 / 标签 / 目录）
- `folder_id`
- `folder_path`
- `category_id`
- `tag_id`
- `sort_by`：`created_time | name | size | rating`
- `sort_dir`：`asc | desc`
- `page`
- `page_size`

示例：

```bash
curl "http://127.0.0.1:8000/files/api/list/?q=旅行&sort_by=created_time&sort_dir=desc&page=1&page_size=20"
```

#### `GET /files/api/tree/`

获取目录树和目录内文件。

示例：

```bash
curl "http://127.0.0.1:8000/files/api/tree/"
```

#### `POST /files/api/file/move/`

移动文件到指定目录。

```bash
curl -X POST "http://127.0.0.1:8000/files/api/file/move/" \
  -H "Content-Type: application/json" \
  -d '{"file_id": 10, "target_folder_id": 3}'
```

#### `POST /files/api/rate/`

为文件评分。

```bash
curl -X POST "http://127.0.0.1:8000/files/api/rate/" \
  -H "Content-Type: application/json" \
  -d '{"file_id": 10, "score": 5}'
```

### 3. 预览、缩略图、下载、HLS

#### `GET /files/api/preview/meta/?id=<file_id>`

获取预览元信息。

```bash
curl "http://127.0.0.1:8000/files/api/preview/meta/?id=10"
```

#### `GET /files/api/preview/stream/?id=<file_id>`

流式预览原始文件内容。

```bash
curl -L "http://127.0.0.1:8000/files/api/preview/stream/?id=10" -o preview.bin
```

#### `GET /files/api/thumbnail/get/?id=<file_id>`

获取加密缩略图及其解密所需元信息。

```bash
curl "http://127.0.0.1:8000/files/api/thumbnail/get/?id=10"
```

#### `GET /files/api/download/?id=<file_id>`

下载文件。

```bash
curl -L "http://127.0.0.1:8000/files/api/download/?id=10" -o output.bin
```

#### `POST /files/api/hls/generate/`

为视频文件生成 HLS。

```bash
curl -X POST "http://127.0.0.1:8000/files/api/hls/generate/" \
  -H "Content-Type: application/json" \
  -d '{"id": 10}'
```

说明：

- HLS 输出目录：`media/hls/<year>/<month>/<day>/<blake3_hash>/`
- 视频预览优先使用 HLS，缺失时回退原始流

### 4. 基础数据 API

#### 分类

- `GET /files/api/categories/?q=&sort=`
- `POST /files/api/categories/`
- `PUT /files/api/categories/<id>/`
- `DELETE /files/api/categories/<id>/`

创建示例：

```bash
curl -X POST "http://127.0.0.1:8000/files/api/categories/" \
  -H "Content-Type: application/json" \
  -d '{"name":"设计稿","color":"#3b82f6","sort_order":10,"parent_id":null}'
```

更新示例：

```bash
curl -X PUT "http://127.0.0.1:8000/files/api/categories/1/" \
  -H "Content-Type: application/json" \
  -d '{"name":"设计资产","color":"#2563eb","parent_id":null}'
```

#### 标签

- `GET /files/api/tags/?q=&sort=`
- `POST /files/api/tags/`
- `PUT /files/api/tags/<id>/`
- `DELETE /files/api/tags/<id>/`

```bash
curl -X POST "http://127.0.0.1:8000/files/api/tags/" \
  -H "Content-Type: application/json" \
  -d '{"name":"紧急","color":"#f97316"}'
```

#### 目录

- `GET /files/api/folders/?q=&sort=`
- `POST /files/api/folders/`
- `PUT /files/api/folders/<id>/`
- `DELETE /files/api/folders/<id>/`

```bash
curl -X POST "http://127.0.0.1:8000/files/api/folders/" \
  -H "Content-Type: application/json" \
  -d '{"name":"项目文件","color":"#22c55e","parent_id":null}'
```

## 质量检查命令

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python -m compileall manage.py fgo files utils
```

## 备注

- 开发环境下，Django 会提供静态资源和媒体资源访问
- 生产环境建议由 Nginx、对象存储或 CDN 处理静态与媒体文件
- 视频 HLS 生成功能依赖本机可执行的 `ffmpeg`
