from django.urls import path

from loans import views

urlpatterns = [
    path("loans/<int:loan_id>/disburse", views.disburse),
]
