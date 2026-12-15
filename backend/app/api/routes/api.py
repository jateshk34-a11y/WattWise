from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID
import logging

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi import status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from ...core.config import DATABASE_PATH, MAX_UPLOAD_BYTES
from ...schemas.api import (AssistantRequest, AssistantResponse, BillCalculationRequest, CompareRequest,
                            ConnectionAssignmentRequest, ConnectionCreateRequest,
                            ConnectionUpdateRequest, EstimateRequest, SaveBillRequest)
from backend.services.bill_comparison import compare_bills
from backend.services.bill_history import (BillHistoryError, delete_bill_record, initialize_database,
                              list_bill_records, save_confirmed_bill,
                              DuplicateBillingPeriodError)
from backend.services.connection_management import (
    DuplicateConnectionError,
    assign_bill_to_connection,
    create_connection,
    delete_connection,
    find_connection_by_consumer_number,
    find_connection_by_identifier,
    get_connection,
    list_connections,
    update_connection,
)
from backend.services.bill_reader import BillReaderError, extract_bill_data, parse_confirmed_value
from backend.services.calculator import calculate_bill
from backend.services.data_analyzer import analyze_consumption
from backend.agent.supervisor import AssistantWorkflowError, execute_assistant_request
from backend.services.explainer import sanitize_confirmed_bill
from backend.services.future_bill import estimate_future_bill
from backend.services.pdf_report import generate_pdf_report
from backend.services.predictor import predict_next_month_consumption
from backend.services.recommendations import generate_recommendations

router = APIRouter(prefix="/api")
log = logging.getLogger("wattwise.api")


def records(connection_id: int | None = None, *, unassigned_only: bool = False) -> list[dict[str, Any]]:
    try:
        return list_bill_records(DATABASE_PATH, connection_id=connection_id, unassigned_only=unassigned_only)
    except BillHistoryError as exc:
        log.exception("Database operation failed")
        raise HTTPException(503, "Bill history is temporarily unavailable.") from exc


def derived(connection_id: int | None = None):
    history = records(connection_id)
    analysis = analyze_consumption(history)
    recommendations = generate_recommendations(history)
    prediction = predict_next_month_consumption(history)
    return history, analysis, recommendations, prediction


def require_connection_scope(connection_id: int | None, *, legacy_allowed: bool = True) -> None:
    if connection_id is not None:
        if get_connection(connection_id, DATABASE_PATH) is None:
            raise HTTPException(404, "Connection not found.")
        return
    if not legacy_allowed or list_connections(DATABASE_PATH):
        raise HTTPException(422, "Select a connection before requesting connection-specific bill data.")


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/dashboard")
def dashboard(connection_id: int | None = None):
    require_connection_scope(connection_id)
    history = records(connection_id)
    latest = history[-1] if history else None
    analysis = analyze_consumption(history)
    return {"total_saved_bills": len(history), "latest_bill": latest,
            "monthly_summary": analysis["monthly_summaries"][-6:],
            "monthly_trend_data": analysis["monthly_trend_data"][-12:],
            "recent_bills": history[-5:][::-1]}


@router.post("/bills/read")
async def read_bill(file: UploadFile = File(...)):
    name = Path(file.filename or "").name
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "The file exceeds the 10 MB upload limit.")
    try:
        return extract_bill_data(name, content)
    except (BillReaderError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        log.exception("Unexpected error in local bill OCR pipeline")
        raise HTTPException(
            500,
            "Local bill OCR failed unexpectedly. Check the FastAPI terminal for the technical cause.",
        ) from exc


@router.get("/connections")
def connections():
    try:
        return list_connections(DATABASE_PATH)
    except BillHistoryError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/connections", status_code=status.HTTP_201_CREATED)
def add_connection(request: ConnectionCreateRequest):
    try:
        connection_id = create_connection(**request.model_dump(), db_path=DATABASE_PATH)
        return get_connection(connection_id, DATABASE_PATH)
    except DuplicateConnectionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (BillHistoryError, ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/connections/match")
def match_connection(consumer_number: str | None = None, identifier_type: str | None = None,
                     identifier_value: str | None = None, provider: str | None = None):
    try:
        if identifier_type is not None or identifier_value is not None:
            if not identifier_type or not identifier_value:
                raise ValueError("Provide both identifier_type and identifier_value.")
            match = find_connection_by_identifier(identifier_type, identifier_value, provider, DATABASE_PATH)
        elif consumer_number:
            match = find_connection_by_consumer_number(consumer_number, DATABASE_PATH)
        else:
            raise ValueError("Provide a Consumer Number or a typed identifier.")
        return {"connection": match}
    except (BillHistoryError, ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/connections/unassigned-bills")
def unassigned_bills():
    return records(unassigned_only=True)


@router.get("/connections/{connection_id}")
def connection_detail(connection_id: int):
    connection = get_connection(connection_id, DATABASE_PATH)
    if connection is None:
        raise HTTPException(404, "Connection not found.")
    return {**connection, "bills": records(connection_id)}


@router.patch("/connections/{connection_id}")
def edit_connection(connection_id: int, request: ConnectionUpdateRequest):
    try:
        update_connection(connection_id, request.model_dump(exclude_unset=True), DATABASE_PATH)
        return get_connection(connection_id, DATABASE_PATH)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'")) from exc
    except DuplicateConnectionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (BillHistoryError, ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/connections/{connection_id}")
def remove_connection(connection_id: int, confirm: bool = False):
    if not confirm:
        raise HTTPException(400, "Explicit connection deletion confirmation is required.")
    try:
        if not delete_connection(connection_id, DATABASE_PATH):
            raise HTTPException(404, "Connection not found.")
        return {"deleted": True, "bills_unassigned": True}
    except (BillHistoryError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/connections/{connection_id}/bills")
def connection_bills(connection_id: int):
    if get_connection(connection_id, DATABASE_PATH) is None:
        raise HTTPException(404, "Connection not found.")
    return records(connection_id)


@router.get("/connections/{connection_id}/analytics")
def connection_analytics(connection_id: int):
    return analytics(connection_id)


@router.get("/connections/{connection_id}/predictions/consumption")
def connection_prediction(connection_id: int):
    return prediction(connection_id)


@router.post("/bills/calculate")
def calculate(request: BillCalculationRequest):
    try:
        values = request.model_dump()
        values["units_consumed"] = values.pop("units_consumed_kwh")
        return calculate_bill(**values)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/bills")
def bills(search: str | None = None, year: str | None = None,
          connection_id: int | None = None, unassigned_only: bool = False):
    require_connection_scope(connection_id, legacy_allowed=unassigned_only)
    result = records(connection_id, unassigned_only=unassigned_only)
    if search:
        term = search.casefold()
        result = [r for r in result if term in (r.get("provider") or "").casefold() or term in r["billing_period"]]
    if year:
        if len(year) != 4 or not year.isdigit():
            raise HTTPException(422, "Year must contain four digits.")
        result = [r for r in result if r["billing_period"].startswith(year)]
    return result


@router.post("/bills")
def save_bill(request: SaveBillRequest):
    from fastapi.encoders import jsonable_encoder
    try:
        if request.connection_id is None and list_connections(DATABASE_PATH):
            raise HTTPException(422, "Select a connection before saving this bill.")
        data = jsonable_encoder(request)
        return {"id": save_confirmed_bill(data, DATABASE_PATH, data.get("connection_id"))}
    except DuplicateBillingPeriodError as exc:
        raise HTTPException(409, str(exc)) from exc
    except HTTPException:
        raise
    except (BillHistoryError, ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/bills/{bill_id}")
def bill_detail(bill_id: int, connection_id: int | None = None):
    result = next((r for r in records() if r["id"] == bill_id), None)
    if result is None or (result.get("connection_id") is not None and result.get("connection_id") != connection_id):
        raise HTTPException(404, "Bill record not found.")
    return result


@router.delete("/bills/{bill_id}")
def delete_bill(bill_id: int, confirm: bool = False, connection_id: int | None = None):
    if not confirm:
        raise HTTPException(400, "Explicit deletion confirmation is required.")
    try:
        selected = next((r for r in records() if r["id"] == bill_id), None)
        if selected is None or (selected.get("connection_id") is not None and selected.get("connection_id") != connection_id):
            raise HTTPException(404, "Bill record not found.")
        if not delete_bill_record(bill_id, DATABASE_PATH):
            raise HTTPException(404, "Bill record not found.")
        return {"deleted": True}
    except (BillHistoryError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/bills/{bill_id}/connection")
def assign_connection(bill_id: int, request: ConnectionAssignmentRequest):
    try:
        assign_bill_to_connection(bill_id, request.connection_id, DATABASE_PATH)
        return {"assigned": True, "connection_id": request.connection_id}
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'")) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except DuplicateBillingPeriodError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (BillHistoryError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/analytics")
def analytics(connection_id: int | None = None):
    require_connection_scope(connection_id)
    history = records(connection_id)
    result = analyze_consumption(history)
    result["bill_amount_trend_data"] = [
        {"billing_period": item["billing_period"], "total_payable": item["total_payable"]}
        for item in history
    ]
    return result


@router.get("/recommendations")
def recommendations(connection_id: int | None = None):
    require_connection_scope(connection_id)
    return generate_recommendations(records(connection_id))


@router.post("/bills/compare")
def compare(request: CompareRequest):
    require_connection_scope(request.connection_id)
    history = records()
    items = {r["id"]: r for r in history}
    if request.previous_bill_id not in items or request.current_bill_id not in items:
        raise HTTPException(404, "One or both bill records were not found.")
    if items[request.previous_bill_id].get("connection_id") != items[request.current_bill_id].get("connection_id"):
        raise HTTPException(422, "Bills from different connections cannot be compared.")
    if request.connection_id is not None and items[request.previous_bill_id].get("connection_id") != request.connection_id:
        raise HTTPException(404, "One or both bills do not belong to the selected connection.")
    try:
        return compare_bills(items[request.previous_bill_id], items[request.current_bill_id])
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/predictions/consumption")
def prediction(connection_id: int | None = None):
    require_connection_scope(connection_id)
    return predict_next_month_consumption(records(connection_id))


@router.post("/bills/estimate")
def estimate(request: EstimateRequest, connection_id: int | None = None):
    require_connection_scope(connection_id)
    history = records(connection_id)
    predicted = predict_next_month_consumption(history)
    try:
        return {"estimate": estimate_future_bill(predicted, **request.model_dump()),
                "optional_amounts_supplied": {k: v is not None for k, v in request.model_dump().items() if k != "per_unit_rate"},
                "assumptions": "Predicted kWh and only the user-entered rate and charges; blank optional charges excluded."}
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/reports/{report_id}/pdf")
def report(report_id: int, connection_id: int | None = None):
    all_records = records()
    selected = next((r for r in all_records if r["id"] == report_id), None)
    if selected is None or (selected.get("connection_id") is not None and selected.get("connection_id") != connection_id):
        raise HTTPException(404, "Bill record not found.")
    if selected.get("connection_id") is not None and connection_id is None:
        raise HTTPException(422, "Select a connection to download its report.")
    history = records(selected.get("connection_id"), unassigned_only=selected.get("connection_id") is None)
    analysis = analyze_consumption(history)
    recs = generate_recommendations(history)
    prediction_data = predict_next_month_consumption(history)
    connection_name = None
    if selected.get("connection_id") is not None:
        connection = get_connection(selected["connection_id"], DATABASE_PATH)
        connection_name = connection.get("connection_name") if connection else None
    prior = [r for r in history if r["billing_period"] < selected["billing_period"]]
    comparison = compare_bills(prior[-1], selected) if prior else None
    try:
        data = generate_pdf_report(selected, history, comparison=comparison,
                                   prediction=prediction_data, report_date=date.today(),
                                   connection_name=connection_name)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "The PDF report could not be generated.") from exc
    return StreamingResponse(BytesIO(data), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="wattwise-report-{selected["billing_period"]}.pdf"'})


@router.post("/assistant/chat")
def assistant(request: AssistantRequest, http_request: Request) -> AssistantResponse:
    try:
        if request.connection_id is not None and get_connection(request.connection_id, DATABASE_PATH) is None:
            raise HTTPException(404, "Connection not found.")
        if request.connection_id is None and (request.historical_context_consent or request.confirmed_bill_consent):
            require_connection_scope(None)
        checkpointer = getattr(http_request.app.state, "assistant_checkpointer", None)
        if checkpointer is None:
            raise RuntimeError("Assistant memory is not initialized.")
        # Only explicitly consented, allowlisted bill fields reach the specialist model.
        confirmed = (
            sanitize_confirmed_bill(request.confirmed_bill)
            if request.confirmed_bill_consent
            else None
        )
        result = execute_assistant_request(
            checkpointer,
            question=request.question,
            thread_id=str(request.thread_id),
            connection_id=request.connection_id,
            historical_consent=request.historical_context_consent,
            confirmed_bill=confirmed,
            bill_consent=request.confirmed_bill_consent,
            calculation_inputs=None,
            database_path=DATABASE_PATH,
            conversation_history=[item.model_dump() for item in request.conversation_history],
        )
        return AssistantResponse.model_validate(result)
    except HTTPException:
        raise
    except AssistantWorkflowError as exc:
        log.warning("Assistant workflow failed after routing: %s", type(exc.__cause__).__name__)
        raise HTTPException(
            503,
            {
                "message": "The assistant could not complete this request. Check its local configuration and try again.",
                "workflow_status": "failed",
                "thread_id": exc.thread_id,
                "selected_agent": exc.selected_agent,
                "executed_tools": exc.executed_tools,
                "error": type(exc.__cause__).__name__ if exc.__cause__ else "WorkflowError",
            },
        ) from exc
    except Exception as exc:
        # Upstream errors are deliberately normalized; details stay in server logs.
        log.warning("Assistant request failed: %s", type(exc).__name__)
        raise HTTPException(
            503,
            {
                "message": "The assistant could not complete this request. Check its local configuration and try again.",
                "workflow_status": "failed",
                "thread_id": str(request.thread_id),
                "error": type(exc).__name__,
            },
        ) from exc


@router.delete("/assistant/threads/{thread_id}")
def clear_assistant_thread(thread_id: UUID, http_request: Request):
    if thread_id.version != 4:
        raise HTTPException(422, "Conversation thread ID must be a UUID version 4.")
    checkpointer = getattr(http_request.app.state, "assistant_checkpointer", None)
    if checkpointer is None:
        raise HTTPException(503, "Assistant memory is not initialized.")
    checkpointer.delete_thread(str(thread_id))
    return {"status": "cleared", "thread_id": str(thread_id)}


@router.get("/openapi-info")
def api_info():
    return {"openapi": "/docs", "privacy": "Uploaded documents are processed locally. Assistant conversation memory is stored in a local SQLite checkpointer; bill context requires explicit consent."}

