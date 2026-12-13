from django.urls import path
from . import views

urlpatterns = [
    path('analyze/', views.analyze),
    path('analyses/<int:pk>/', views.analysis_detail),
    path('analyses/<int:pk>/decisions/', views.analysis_decisions),
    path('analyses/<int:pk>/confirm/', views.analysis_confirm),
    path('analyses/<int:pk>/requirements/<str:req_id>/', views.analysis_requirement_update),
    path('jobs/<str:job_id>/', views.job_status),
    path('drafts/', views.draft_list),
    path('drafts/<int:pk>/promote/', views.draft_promote),
    path('drafts/<int:pk>/cases/', views.draft_cases),
    path('drafts/<int:pk>/cases/<int:node_id>/', views.draft_case_update),
    path('drafts/<int:pk>/cases/<int:node_id>/rewrite/', views.draft_case_rewrite),
    path('corrections/', views.correction_create),
    path('corrections/list/', views.correction_list),
    path('patterns/', views.pattern_list),
]
