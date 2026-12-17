"""Read the current model evaluation and its completed history."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/model-performance")


@router.get("/current")
def current(request: Request):
    return request.app.state.model_performance.current()


@router.get("/history")
def history(request: Request):
    return request.app.state.model_performance.history()


@router.get("/history/{experiment_id}/{cycle_id}")
def completed(experiment_id: UUID, cycle_id: UUID, request: Request):
    result = request.app.state.model_performance.get(str(experiment_id), str(cycle_id))
    if not result or result["status"] != "completed":
        raise HTTPException(404, "Completed evaluation not found.")
    return result
