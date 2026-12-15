from django.http import JsonResponse
from django.views.decorators.http import require_POST

from loans import services


@require_POST
def disburse_naive(request, loan_id):
    services.disburse_naive(loan_id)
    return JsonResponse({"status": "disbursed"})


@require_POST
def disburse_with_intent(request, loan_id):
    services.disburse_with_intent(loan_id)
    return JsonResponse({"status": "disbursed"})
