import re

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from inspections.plan_usage import PlanUsageError, reserve_usage
from .models import StoneFruitQuery
from .quota import get_account_quota


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_query(request):
    raw = request.data.get('csgs')
    if isinstance(raw, str):
        raw = re.split(r'[\s,;]+', raw)
    if not isinstance(raw, list) or not raw or any(not isinstance(code, str) or not re.fullmatch(r'\d{3,12}', code.strip()) for code in raw):
        return Response({'message': 'Ingrese uno o más CSG de 3 a 12 dígitos.'}, status=status.HTTP_400_BAD_REQUEST)
    csgs = list(dict.fromkeys(code.strip() for code in raw))
    try:
        with transaction.atomic():
            usage = reserve_usage(request.user, 'carozo')
            query = StoneFruitQuery.objects.create(user=request.user, plan_usage=usage, csgs=csgs)
    except PlanUsageError as error:
        return Response({'message': str(error), 'quota': get_account_quota(request.user)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
    return Response({'query_id': query.pk, 'status': query.status, 'quota': get_account_quota(request.user)}, status=status.HTTP_202_ACCEPTED)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def query_status(request, query_id):
    query = get_object_or_404(StoneFruitQuery, pk=query_id, user=request.user)
    quota = get_account_quota(request.user)
    query.refresh_from_db()
    return Response({
        'query_id': query.pk, 'status': query.status, 'results': query.results,
        'message': query.error_message, 'quota': quota,
    })
