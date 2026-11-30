from __future__ import annotations
from .safe_errors import safe_exception

from fastapi import APIRouter, Depends, HTTPException

from .access_control import require_finops_access

from .finops_optimization_models import (
    AWSOptimizationObservation,
    OptimizationReport,
)
from .finops_optimization_service import (
    FinOpsOptimizationService,
)


router = APIRouter(
    dependencies=[Depends(require_finops_access)],
    prefix="/api/v1/finops/optimization",
    tags=["FinOps Optimization"],
)


service = FinOpsOptimizationService()


@router.get(
    "/kubernetes",
    response_model=OptimizationReport,
)
def analyze_kubernetes_optimization() -> OptimizationReport:
    try:
        return service.analyze_kubernetes()
    except Exception as exc:
        raise safe_exception(502) from exc


@router.post(
    "/aws",
    response_model=OptimizationReport,
)
def analyze_aws_optimization(
    observation: AWSOptimizationObservation,
) -> OptimizationReport:
    try:
        return service.analyze_aws(
            observation
        )
    except Exception as exc:
        raise safe_exception(400) from exc


@router.post(
    "/all",
    response_model=OptimizationReport,
)
def analyze_all_optimization(
    observation: AWSOptimizationObservation | None = None,
) -> OptimizationReport:
    try:
        return service.analyze_all(
            observation
        )
    except Exception as exc:
        raise safe_exception(502) from exc
