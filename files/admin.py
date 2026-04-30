from django.contrib import admin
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

admin.site.register(FileInfo)
admin.site.register(FileCategory)
admin.site.register(FileTag)
admin.site.register(FileFolder)
admin.site.register(FileCategoryRelationship)
admin.site.register(FileTagRelationship)
admin.site.register(FileInFolder)
admin.site.register(FileRating)
