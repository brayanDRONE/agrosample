"""
URL Configuration for USDA Inspection System.
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.urls import re_path
from django.views.static import serve
from cherry_china_validation.stone_fruit_views import create_query, query_status

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('inspections.urls')),
    path('api/batch-description/', include('inspections.batch_description_urls')),
    path('api/cherry-china/', include('cherry_china_validation.urls')),
    path('api/carozo/queries/', create_query),
    path('api/carozo/queries/<int:query_id>/', query_status),
]

# Los informes y avatares no se sirven desde rutas públicas.
urlpatterns += [
    re_path(r'^media/(?P<path>(?:logos|favicons)/[^/]+)$', serve, {
        'document_root': settings.MEDIA_ROOT,
    }),
]
