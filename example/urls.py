from django.urls import path

from loans import views

urlpatterns = [
    path("loans/<int:loan_id>/disburse/naive", views.disburse_naive),
    path("loans/<int:loan_id>/disburse/with-intent", views.disburse_with_intent),
]
