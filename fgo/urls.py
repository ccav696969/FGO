"""
URL configuration for fgo project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from files.views import custom_404

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="files_showcase", permanent=False)),
    path('admin/', admin.site.urls),
    # 文件上传与管理
    path('files/', include('files.urls')),
]

# 开发环境下提供 MEDIA 访问（生产环境建议由 Nginx/对象存储处理）
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    # 开发环境下提供静态资源访问（用于 pages 中通过 {% static %} 引入的 js/css）
    from django.contrib.staticfiles.urls import staticfiles_urlpatterns

    urlpatterns += staticfiles_urlpatterns()

urlpatterns += [
    re_path(r"^.*$", custom_404),
]

handler404 = "files.views.custom_404"
