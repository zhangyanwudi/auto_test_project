from django.urls import path

from . import views

urlpatterns = [
    # 项目（前置条件来源）
    path('projects/', views.project_list),
    path('projects/prepare/', views.project_prepare),
    # 会话
    path('sessions/', views.sessions),
    path('sessions/lookup/', views.session_lookup),
    path('sessions/<int:pk>/', views.session_detail),
    path('sessions/<int:pk>/explore/', views.session_explore),
    path('sessions/<int:pk>/repair/', views.session_repair),
    path('sessions/<int:pk>/verify/', views.session_verify),
    path('sessions/<int:pk>/generate/', views.session_generate),
    path('sessions/<int:pk>/confirm/', views.session_confirm),
    path('sessions/<int:pk>/clear-chat/', views.session_clear_chat),
    # 任务
    path('jobs/<str:job_id>/', views.job_detail),
    # 用例库
    path('cases/', views.cases),
    path('cases/search/', views.case_name_search),
    path('cases/<str:case_key>/run/', views.case_run),
    path('cases/<str:case_key>/expected-json/', views.case_expected_json),
    path('cases/<str:case_key>/runs/', views.case_runs),
    path('cases/<str:case_key>/runs/<str:run_id>/', views.case_run_detail),
    path('cache/', views.cache_detail),
    path('screenshot/', views.screenshot),
    # 测试套
    path('suites/', views.suites),
    path('suites/<str:pk>/', views.suite_detail),
    path('suites/<str:pk>/run/', views.suite_run),
]
