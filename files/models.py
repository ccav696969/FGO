import uuid
from django.db import models
from django.utils.translation import gettext_lazy as _


class BaseModel(models.Model):
    """抽象基类"""
    created_time = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="创建时间")
    updated_time = models.DateTimeField(auto_now=True, db_index=True, verbose_name="更新时间")
    created_by = models.CharField(max_length=64, null=True, blank=True, verbose_name="创建人")
    updated_by = models.CharField(max_length=64, null=True, blank=True, verbose_name="更新人")

    class Meta:
        abstract = True


class FileInfo(BaseModel):
    """文件核心信息表"""

    class Status(models.TextChoices):
        ENABLE = "enable", _("启用")
        DISABLE = "disable", _("禁用")

    class Level(models.TextChoices):
        GENERAL = "general", _("普通")
        SENSITIVE = "sensitive", _("敏感")
        NSFW = "nsfw", _("NSFW")

    code = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True,
        db_index=True,
        verbose_name="文件唯一编码"
    )

    blake3_hash = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        verbose_name="BLAKE3 哈希（去重主键）"
    )

    name = models.CharField(max_length=512, verbose_name="原始文件名")
    size = models.BigIntegerField(default=0, verbose_name="文件大小（字节）")

    # 类型信息
    file_type = models.CharField(max_length=20, default="unknown", db_index=True, verbose_name="文件大类")
    mime_type = models.CharField(max_length=128, default="unknown", verbose_name="MIME 类型")
    extension = models.CharField(max_length=32, null=True, blank=True, db_index=True, verbose_name="后缀")

    # 媒体元数据
    width = models.PositiveIntegerField(null=True, blank=True, verbose_name="宽度")
    height = models.PositiveIntegerField(null=True, blank=True, verbose_name="高度")
    duration = models.FloatField(null=True, blank=True, verbose_name="时长（秒）")

    uploaded_at = models.DateTimeField(null=True, blank=True, db_index=True, verbose_name="上传时间")

    # 存储地址
    source_addr = models.TextField(null=True, blank=True, verbose_name="原始文件地址")
    source_file_data = models.JSONField(null=True, blank=True, verbose_name="原始文件数据")
    storage_mode = models.CharField(
        max_length=16,
        default="chunked",
        db_index=True,
        verbose_name="存储模式",
    )
    thumbnail_addr = models.CharField(max_length=512, null=True, blank=True, verbose_name="缩略图地址")
    thumbnail_format = models.CharField(max_length=32, null=True, blank=True, verbose_name="缩略图格式")
    thumbnail_width = models.PositiveIntegerField(null=True, blank=True, verbose_name="缩略图宽度")
    thumbnail_height = models.PositiveIntegerField(null=True, blank=True, verbose_name="缩略图高度")
    hls_addr = models.CharField(max_length=512, null=True, blank=True, verbose_name="HLS 地址")

    # 业务属性
    level = models.CharField(
        max_length=16,
        choices=Level.choices,
        default=Level.GENERAL,
        db_index=True,
        verbose_name="文件等级"
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ENABLE,
        db_index=True,
        verbose_name="状态"
    )

    author = models.CharField(max_length=64, null=True, blank=True, verbose_name="作者")
    album = models.CharField(max_length=255, null=True, blank=True, verbose_name="专辑")
    subject = models.TextField(null=True, blank=True, verbose_name="主题/描述")

    # 软删除（推荐方式）
    is_deleted = models.BooleanField(default=False, db_index=True, verbose_name="是否已删除")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="删除时间")

    remark = models.TextField(null=True, blank=True, verbose_name="备注")

    class Meta:
        db_table = 'file_info'
        verbose_name = "文件信息"
        verbose_name_plural = "文件信息"
        indexes = [
            models.Index(fields=['blake3_hash']),
            models.Index(fields=['file_type', 'status']),
            models.Index(fields=['-created_time']),
            models.Index(fields=['is_deleted']),
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"


# ====================== 分类体系（支持层级） ======================
class FileCategory(BaseModel):
    """文件分类（支持树形层级，例如：照片 > 人物 > 肖像）"""

    name = models.CharField(max_length=128, verbose_name="分类名称")
    
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='children',
        verbose_name="父分类"
    )
    path = models.CharField(
        max_length=1024,
        blank=True,
        db_index=True,
        verbose_name="物料化路径（如 /照片/风景/山川）"
    )
    sort_order = models.PositiveIntegerField(default=0, verbose_name="排序")
    icon = models.CharField(max_length=64, null=True, blank=True, verbose_name="图标（可选）")
    color = models.CharField(max_length=7, default="#3b82f6", verbose_name="分类颜色（Hex）")
    description = models.TextField(null=True, blank=True, verbose_name="分类描述")

    class Meta:
        db_table = 'file_category'
        verbose_name = "文件分类"
        verbose_name_plural = "文件分类"
        indexes = [
            models.Index(fields=['path']),
            models.Index(fields=['parent', 'sort_order']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['parent', 'name'], name='uniq_category_name_under_parent'),
        ]

    def __str__(self):
        return self.path or self.name

    def build_path(self):
        if self.parent and self.parent.path:
            return f"{self.parent.path}/{self.name}".replace("//", "/")
        return f"/{self.name}"

    def _refresh_descendant_paths(self):
        for child in self.children.all():
            new_path = child.build_path()
            if child.path != new_path:
                child.path = new_path
                child.save(update_fields=["path", "updated_time"])
            child._refresh_descendant_paths()

    def save(self, *args, **kwargs):
        self.path = self.build_path()
        super().save(*args, **kwargs)
        self._refresh_descendant_paths()


# ====================== 标签体系 ======================
class FileTag(BaseModel):
    """文件标签（通常扁平，可轻度层级）"""

    name = models.CharField(max_length=64, unique=True, verbose_name="标签名称")  # 标签通常全局唯一
    color = models.CharField(max_length=7, default="#3b82f6", verbose_name="标签颜色（Hex）")
    description = models.TextField(null=True, blank=True, verbose_name="标签描述")

    class Meta:
        db_table = 'file_tag'
        verbose_name = "文件标签"
        verbose_name_plural = "文件标签"
        indexes = [models.Index(fields=['name'])]

    def __str__(self):
        return f"#{self.name}"


# ====================== 文件夹体系（用户可见目录） ======================
class FileFolder(BaseModel):
    """用户可见的文件夹（支持多层目录）"""

    name = models.CharField(max_length=255, verbose_name="文件夹名称")
    
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='children',
        verbose_name="父文件夹"
    )
    path = models.CharField(
        max_length=2048,
        blank=True,
        db_index=True,
        verbose_name="完整路径（如 /我的图库/2026/旅行）"
    )
    sort_order = models.PositiveIntegerField(default=0, verbose_name="排序")
    icon = models.CharField(max_length=64, null=True, blank=True, verbose_name="图标")
    color = models.CharField(max_length=7, default="#22c55e", verbose_name="文件夹颜色（Hex）")

    class Meta:
        db_table = 'file_folder'
        verbose_name = "文件夹"
        verbose_name_plural = "文件夹"
        indexes = [
            models.Index(fields=['path']),
            models.Index(fields=['parent', 'sort_order']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['parent', 'name'], name='uniq_folder_name_under_parent'),
        ]

    def __str__(self):
        return self.path or f"/{self.name}/"

    def build_path(self):
        if self.parent and self.parent.path:
            return f"{self.parent.path}/{self.name}".replace("//", "/")
        return f"/{self.name}"

    def _refresh_descendant_paths(self):
        for child in self.children.all():
            new_path = child.build_path()
            if child.path != new_path:
                child.path = new_path
                child.save(update_fields=["path", "updated_time"])
            child._refresh_descendant_paths()

    @classmethod
    def get_or_create_by_relative_path(cls, relative_path, root_folder=None):
        path_text = str(relative_path or "").strip().replace("\\", "/")
        segments = [s for s in path_text.split("/") if s]
        current = root_folder
        for seg in segments:
            current, _ = cls.objects.get_or_create(name=seg, parent=current)
        return current or root_folder

    def save(self, *args, **kwargs):
        self.path = self.build_path()
        super().save(*args, **kwargs)
        self._refresh_descendant_paths()


# ====================== 关联关系表 ======================
class FileCategoryRelationship(BaseModel):
    """文件 ↔ 分类 关联（一对多或多对多，根据业务决定）"""

    file_info = models.ForeignKey(
        FileInfo,
        on_delete=models.CASCADE,
        related_name='categories',
        verbose_name="文件"
    )
    category = models.ForeignKey(
        FileCategory,
        on_delete=models.CASCADE,
        related_name='files',
        verbose_name="分类"
    )

    class Meta:
        db_table = 'file_category_relationship'
        verbose_name = "文件-分类关联"
        unique_together = ('file_info', 'category')
        indexes = [models.Index(fields=['file_info', 'category'])]


class FileTagRelationship(BaseModel):
    """文件 ↔ 标签 关联（多对多）"""

    file_info = models.ForeignKey(
        FileInfo,
        on_delete=models.CASCADE,
        related_name='tags',
        verbose_name="文件"
    )
    tag = models.ForeignKey(
        FileTag,
        on_delete=models.CASCADE,
        related_name='files',
        verbose_name="标签"
    )

    class Meta:
        db_table = 'file_tag_relationship'
        verbose_name = "文件-标签关联"
        unique_together = ('file_info', 'tag')
        indexes = [models.Index(fields=['file_info', 'tag'])]


class FileInFolder(BaseModel):
    """文件 ↔ 文件夹 关联（支持同一文件出现在多个文件夹）"""

    file_info = models.ForeignKey(
        FileInfo,
        on_delete=models.CASCADE,
        related_name='folder_links',
        verbose_name="文件"
    )
    folder = models.ForeignKey(
        FileFolder,
        on_delete=models.CASCADE,
        related_name='file_links',
        verbose_name="文件夹"
    )
    display_name = models.CharField(
        max_length=512,
        null=True,
        blank=True,
        verbose_name="在该文件夹中的展示名称"
    )
    sort_order = models.PositiveIntegerField(default=0, verbose_name="文件夹内排序")

    class Meta:
        db_table = 'file_in_folder'
        verbose_name = "文件-文件夹关联"
        unique_together = ('file_info', 'folder')
        indexes = [
            models.Index(fields=['folder', 'sort_order']),
            models.Index(fields=['file_info']),
        ]

    def __str__(self):
        return f"{self.file_info.name} → {self.folder}"


class FileRating(BaseModel):
    """文件评分（按客户端标识去重更新）"""

    file_info = models.ForeignKey(
        FileInfo,
        on_delete=models.CASCADE,
        related_name="ratings",
        verbose_name="文件",
    )
    score = models.PositiveSmallIntegerField(verbose_name="评分（1-5）")
    rater_key = models.CharField(max_length=128, db_index=True, verbose_name="评分人标识")

    class Meta:
        db_table = "file_rating"
        verbose_name = "文件评分"
        verbose_name_plural = "文件评分"
        constraints = [
            models.UniqueConstraint(fields=["file_info", "rater_key"], name="uniq_file_rater"),
        ]
        indexes = [
            models.Index(fields=["file_info", "score"]),
            models.Index(fields=["rater_key"]),
        ]

    def __str__(self):
        return f"{self.file_info_id}:{self.score}"