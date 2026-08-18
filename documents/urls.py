from django.urls import path
from . import views

urlpatterns = [
    path('process/', views.process_documents, name='process_documents'),
    path('ask/', views.ask_for_information, name='ask_for_information'),
    path('list/', views.list_and_download_documents, name='list_and_download_documents'),
]