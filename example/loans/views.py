from django.http import JsonResponse
from django.views.decorators.http import require_POST

from loans import services


@require_POST
def disburse(request, loan_id):
    services.disburse_naive(loan_id)
    return JsonResponse({"status": "disbursed"})
