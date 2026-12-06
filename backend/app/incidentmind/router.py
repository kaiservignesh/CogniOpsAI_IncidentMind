
import json
import asyncio
import base64
import binascii

from app.workflows.service import WorkflowPolicyService
from app.workflows.execution import WorkflowExecution

from app.core.logger import logger
from google.genai import types
from fastapi import WebSocket, WebSocketDisconnect
from app.auth.security import decode_access_token
from app.database.database import SessionLocal
from app.incidentmind.gemini_service import GeminiLiveService
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ai.service import AIService
from app.alerts.model import Alert
from app.auth.dependencies import get_current_user
from app.database.database import get_db
from app.models.situation import Situation
from app.models.user import User
from app.services.situation_service import get_situation_context
from fastapi.encoders import jsonable_encoder

router = APIRouter(
    prefix="/api/incidentmind",
    tags=["IncidentMind"],
)

# These statuses indicate that an item is no longer active.
TERMINAL_STATUSES = (
    "resolved",
    "closed",
    "completed",
    "cancelled",
)


@router.get("/overview")
def get_incidentmind_overview(
    db: Session = Depends(get_db),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
):
    # Alert statistics
    total_alerts = db.query(func.count(Alert.id)).scalar() or 0

    active_alerts = (
        db.query(func.count(Alert.id))
        .filter(
            func.lower(Alert.status).notin_(TERMINAL_STATUSES)
        )
        .scalar()
        or 0
    )

    critical_alerts = (
        db.query(func.count(Alert.id))
        .filter(func.lower(Alert.severity) == "critical")
        .filter(
            func.lower(Alert.status).notin_(TERMINAL_STATUSES)
        )
        .scalar()
        or 0
    )

    # Situation statistics
    total_situations = (
        db.query(func.count(Situation.id)).scalar() or 0
    )

    open_situations = (
        db.query(func.count(Situation.id))
        .filter(
            func.lower(Situation.status).notin_(TERMINAL_STATUSES)
        )
        .scalar()
        or 0
    )

    critical_situations = (
        db.query(func.count(Situation.id))
        .filter(func.lower(Situation.severity) == "critical")
        .filter(
            func.lower(Situation.status).notin_(TERMINAL_STATUSES)
        )
        .scalar()
        or 0
    )

    pending_investigations = (
        db.query(func.count(Situation.id))
        .filter(func.lower(Situation.ai_status) == "pending")
        .scalar()
        or 0
    )

    # Retrieve the five most recent situations
    recent_situations = (
        db.query(Situation)
        .order_by(Situation.created_at.desc())
        .limit(5)
        .all()
    )

    recent_items = [
        {
            "id": situation.id,
            "title": situation.title,
            "severity": situation.severity,
            "status": situation.status,
            "service": situation.service,
            "environment": situation.environment,
            "alert_count": situation.alert_count,
            "ai_status": situation.ai_status,
            "created_at": situation.created_at,
        }
        for situation in recent_situations
    ]

    # Generate a simple operational status
    if critical_situations > 0 or critical_alerts > 0:
        operational_status = "Critical"
    elif active_alerts > 0 or open_situations > 0:
        operational_status = "Attention Required"
    else:
        operational_status = "Healthy"

    return {
        "operational_status": operational_status,
        "statistics": {
            "total_alerts": total_alerts,
            "active_alerts": active_alerts,
            "critical_alerts": critical_alerts,
            "total_situations": total_situations,
            "open_situations": open_situations,
            "critical_situations": critical_situations,
            "pending_investigations": pending_investigations,
        },
        "recent_situations": recent_items,
    }


@router.post("/investigate/{situation_id}")
def investigate_situation(
    situation_id: int,
    db: Session = Depends(get_db),  # noqa: B008
    current_user: User = Depends(get_current_user),  # noqa: B008
):
    # Retrieve situation and associated alert context
    situation_context = get_situation_context(
        db,
        situation_id,
    )

    if situation_context is None:
        raise HTTPException(
            status_code=404,
            detail="Situation not found.",
        )

    try:
        # Reuse the existing AI investigation service
        ai_service = AIService()

        result = ai_service.analyze_situation(
            db=db,
            situation_id=situation_id,
            situation_context=situation_context,
        )

        if result is None:
            raise HTTPException(
                status_code=404,
                detail="Situation not found.",
            )

        if result["status"] == "Failed":
            raise HTTPException(
                status_code=503,
                detail=result.get(
                    "message",
                    "AI investigation failed.",
                ),
            )

        analyzed_situation = result["situation"]

        return {
            "situation_id": analyzed_situation.id,
            "investigation_status": analyzed_situation.ai_status,
            "incident": {
                "title": analyzed_situation.title,
                "description": analyzed_situation.description,
                "severity": analyzed_situation.severity,
                "status": analyzed_situation.status,
                "service": analyzed_situation.service,
                "environment": analyzed_situation.environment,
            },
            "analysis": {
                "summary": analyzed_situation.ai_summary,
                "root_cause": analyzed_situation.ai_root_cause,
                "recommendations": (
                    analyzed_situation.ai_recommendations
                ),
                "updated_at": analyzed_situation.ai_updated_at,
            },
            "evidence": {
                "alert_count": situation_context["alert_count"],
                "alerts": situation_context["alerts"],
                "correlation_score": (
                    situation_context.get("correlation_score")
                ),
                "correlation_method": (
                    situation_context.get("correlation_method")
                ),
                "correlation_reasons": (
                    situation_context.get("correlation_reasons")
                ),
            },
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                "Incident investigation failed. "
                "Check the backend logs for details."
            ),
        ) from exc



def execute_incidentmind_tool(
    function_name: str,
    arguments: dict,
    current_user: User,
) -> dict:
    """Execute IncidentMind tools with validation and approval checks."""

    db = SessionLocal()

    try:
        # =====================================================
        # Operational overview
        # =====================================================

        if function_name == "get_operational_overview":
            result = get_incidentmind_overview(
                db=db,
                current_user=current_user,
            )
            return jsonable_encoder(result)

        # =====================================================
        # Situation investigation
        # =====================================================

        if function_name == "investigate_situation":
            situation_id = arguments.get("situation_id")

            if (
                isinstance(situation_id, bool)
                or not isinstance(situation_id, int)
                or situation_id <= 0
            ):
                return {
                    "error": "A valid positive situation ID is required."
                }

            result = investigate_situation(
                situation_id=situation_id,
                db=db,
                current_user=current_user,
            )

            return jsonable_encoder(result)

        # =====================================================
        # Workflow service
        # =====================================================

        workflow_service = WorkflowPolicyService()

        # =====================================================
        # Prepare ServiceNow incident
        # =====================================================

        if function_name == "prepare_servicenow_incident":
            situation_id = arguments.get("situation_id")

            if (
                isinstance(situation_id, bool)
                or not isinstance(situation_id, int)
                or situation_id <= 0
            ):
                return {
                    "error": "A valid positive situation ID is required."
                }

            execution = workflow_service.prepare_servicenow_incident(
                db=db,
                situation_id=situation_id,
            )

            if execution is None:
                return {
                    "error": "Unable to prepare the ServiceNow incident."
                }

            return {
                "message": (
                    "ServiceNow incident prepared. "
                    "Explicit user approval is required before execution."
                ),
                "execution_id": execution.id,
                "situation_id": execution.situation_id,
                "status": execution.status,
                "action_type": execution.action_type,
                "incident": jsonable_encoder(
                    execution.action_payload or {}
                ),
            }

        # =====================================================
        # Approve ServiceNow incident
        # =====================================================

        if function_name == "approve_servicenow_incident":
            execution_id = arguments.get("execution_id")

            if (
                isinstance(execution_id, bool)
                or not isinstance(execution_id, int)
                or execution_id <= 0
            ):
                return {
                    "error": "A valid positive execution ID is required."
                }

            execution = (
                db.query(WorkflowExecution)
                .filter(
                    WorkflowExecution.id == execution_id
                )
                .first()
            )

            if execution is None:
                return {
                    "error": (
                        f"Workflow execution {execution_id} was not found."
                    )
                }

            if execution.action_type != "servicenow":
                return {
                    "error": (
                        "This execution is not a ServiceNow incident action."
                    ),
                    "execution_id": execution_id,
                    "status": execution.status,
                }

            if execution.status not in (
                "Pending",
                "Pending Approval",
            ):
                return {
                    "message": (
                        "This execution is not awaiting approval. "
                        "No action was executed."
                    ),
                    "execution_id": execution.id,
                    "status": execution.status,
                    "result": execution.result,
                }

            approved_execution = workflow_service.approve_execution(
                db=db,
                execution_id=execution_id,
            )

            if approved_execution is None:
                return {
                    "error": "Unable to approve the execution."
                }

            return {
                "message": (
                    "ServiceNow approval request processed."
                ),
                "execution_id": approved_execution.id,
                "situation_id": approved_execution.situation_id,
                "status": approved_execution.status,
                "result": approved_execution.result,
            }

        # =====================================================
        # Reject ServiceNow incident
        # =====================================================

        if function_name == "reject_servicenow_incident":
            execution_id = arguments.get("execution_id")

            if (
                isinstance(execution_id, bool)
                or not isinstance(execution_id, int)
                or execution_id <= 0
            ):
                return {
                    "error": "A valid positive execution ID is required."
                }

            execution = (
                db.query(WorkflowExecution)
                .filter(
                    WorkflowExecution.id == execution_id
                )
                .first()
            )

            if execution is None:
                return {
                    "error": (
                        f"Workflow execution {execution_id} was not found."
                    )
                }

            if execution.action_type != "servicenow":
                return {
                    "error": (
                        "This execution is not a ServiceNow incident action."
                    ),
                    "execution_id": execution_id,
                    "status": execution.status,
                }

            if execution.status not in (
                "Pending",
                "Pending Approval",
            ):
                return {
                    "message": (
                        "This execution is no longer awaiting approval."
                    ),
                    "execution_id": execution.id,
                    "status": execution.status,
                }

            rejected_execution = workflow_service.reject_execution(
                db=db,
                execution_id=execution_id,
            )

            if rejected_execution is None:
                return {
                    "error": "Unable to reject the execution."
                }

            return {
                "message": "ServiceNow incident request rejected.",
                "execution_id": rejected_execution.id,
                "situation_id": rejected_execution.situation_id,
                "status": rejected_execution.status,
                "result": rejected_execution.result,
            }

        return {
            "error": f"Unsupported IncidentMind tool: {function_name}"
        }

    except HTTPException as exc:
        return {
            "error": str(exc.detail),
            "status_code": exc.status_code,
        }

    except Exception:
        logger.exception(
            "IncidentMind tool execution failed: {}",
            function_name,
        )
        return {
            "error": "Tool execution failed. Check backend logs."
        }

    finally:
        db.close()




@router.websocket("/voice")
async def incidentmind_voice(websocket: WebSocket):
    await websocket.accept()

    service = None

    try:
        # First message must contain the user's JWT.
        auth_message = await websocket.receive_json()

        if auth_message.get("type") != "auth":
            await websocket.close(
                code=4401,
                reason="Authentication required",
            )
            return

        token = auth_message.get("token")

        if not isinstance(token, str) or not token:
            await websocket.close(
                code=4401,
                reason="Invalid authentication token",
            )
            return

        username = decode_access_token(token)

        if not username:
            await websocket.close(
                code=4401,
                reason="Invalid or expired token",
            )
            return

        # Validate the user against PostgreSQL.
        db = SessionLocal()

        try:
            user = db.query(User).filter(
                User.username == username
            ).first()
        finally:
            db.close()

        if user is None:
            await websocket.close(
                code=4401,
                reason="User not found",
            )
            return

        # Establish Gemini Live session.
        service = GeminiLiveService()

        async with service.connect() as gemini_session:
            await websocket.send_json({
                "type": "connected",
                "message": "IncidentMind voice assistant connected",
            })

            tool_call_pending = asyncio.Event()

            async def send_to_gemini():
                while True:
                    message = await websocket.receive_json()
                    message_type = message.get("type")

                    if message_type == "audio":
                        if tool_call_pending.is_set():
                            logger.debug("Skipping audio while Gemini tool call is pending.")
                            continue
                        encoded_audio = message.get("data", "")

                        if not isinstance(encoded_audio, str):
                            continue

                        try:
                            audio_bytes = base64.b64decode(
                                encoded_audio,
                                validate=True,
                            )
                        except (ValueError, binascii.Error):
                            await websocket.send_json({
                                "type": "error",
                                "message": "Invalid audio data",
                            })
                            continue

                        if not audio_bytes or len(audio_bytes) > 128 * 1024:
                            continue

                        await gemini_session.send_realtime_input(
                            audio=types.Blob(
                                data=audio_bytes,
                                mime_type="audio/pcm;rate=16000",
                            )
                        )

                    elif message_type == "text":
                        if tool_call_pending.is_set():
                            logger.debug("Skipping text while Gemini tool call is pending.")
                            continue
                        text = message.get("text", "")

                        if isinstance(text, str) and text.strip():
                            await gemini_session.send_realtime_input(
                                text=text[:2000]
                            )

                    elif message_type == "end":
                        break




            async def receive_from_gemini():
                async for response in gemini_session.receive():
                    logger.info(
                        "Gemini response received: tool_call={}, server_content={}",
                        bool(response.tool_call),
                        bool(response.server_content),
                    )


                    # Handle Gemini function calls.
                    if response.tool_call:
                        tool_call_pending.set()

                        try:
                            for function_call in (
                                response.tool_call.function_calls or []
                            ):
                                function_name = function_call.name
                                arguments = dict(function_call.args or {})

                                logger.info(
                                    "Gemini requested tool: {} with arguments: {}",
                                    function_name,
                                    arguments,
                                )

                                # Execute the actual IncidentMind tool.
                                result = await asyncio.to_thread(
                                    execute_incidentmind_tool,
                                    function_name,
                                    arguments,
                                    user,
                                )

                                logger.info(
                                    "IncidentMind tool execution completed: {}",
                                    function_name,
                                )

                                # Prepare a compact result for the Live session.
                                if function_name == "get_operational_overview":
                                    stats = result.get("statistics", {})

                                    model_result = {
                                        "operational_status": result.get(
                                            "operational_status"
                                        ),
                                        "statistics": {
                                            "total_alerts": stats.get(
                                                "total_alerts"
                                            ),
                                            "active_alerts": stats.get(
                                                "active_alerts"
                                            ),
                                            "critical_alerts": stats.get(
                                                "critical_alerts"
                                            ),
                                            "open_situations": stats.get(
                                                "open_situations"
                                            ),
                                            "critical_situations": stats.get(
                                                "critical_situations"
                                            ),
                                            "pending_investigations": stats.get(
                                                "pending_investigations"
                                            ),
                                        },
                                    }

                                elif function_name == "investigate_situation":
                                    analysis = result.get("analysis", {})

                                    model_result = {
                                        "situation_id": result.get(
                                            "situation_id"
                                        ),
                                        "investigation_status": result.get(
                                            "investigation_status"
                                        ),
                                        "incident": result.get("incident"),
                                        "analysis": {
                                            "summary": analysis.get("summary"),
                                            "root_cause": analysis.get(
                                                "root_cause"
                                            ),
                                            "recommendations": analysis.get(
                                                "recommendations"
                                            ),
                                        },
                                    }

                                else:
                                    model_result = result

                                # Acknowledge the Live function call.
                                function_response = types.FunctionResponse(
                                    id=function_call.id,
                                    name=function_name,
                                    response={"result": model_result},
                                )

                                await gemini_session.send_tool_response(
                                    function_responses=[function_response]
                                )

                                logger.info(
                                    "Gemini function response acknowledged: {}",
                                    function_name,
                                )


                                # Generate a spoken response directly from backend results.
                                # No additional Gemini API call is required.

                                if model_result.get("error"):
                                    assistant_answer = (
                                        f"I could not complete the requested action. "
                                        f"{model_result.get('error')}"
                                    )

                                elif function_name == "get_operational_overview":
                                    stats = model_result.get("statistics", {})

                                    assistant_answer = (
                                        f"The current operational status is "
                                        f"{model_result.get('operational_status', 'unknown')}. "
                                        f"There are {stats.get('active_alerts', 'unknown')} active alerts, "
                                        f"including {stats.get('critical_alerts', 'unknown')} critical alerts. "
                                        f"There are {stats.get('open_situations', 'unknown')} open situations, "
                                        f"of which {stats.get('critical_situations', 'unknown')} are critical. "
                                        f"There are {stats.get('pending_investigations', 'unknown')} "
                                        f"pending investigations."
                                    )

                                elif function_name == "investigate_situation":
                                    analysis = model_result.get("analysis") or {}

                                    summary = analysis.get(
                                        "summary",
                                        "Investigation summary is unavailable."
                                    )

                                    root_cause = analysis.get(
                                        "root_cause",
                                        "Root cause could not be determined from available evidence."
                                    )

                                    recommendations = analysis.get("recommendations") or []

                                    if isinstance(root_cause, dict):
                                        root_cause_text = "; ".join(
                                            f"{key.replace('_', ' ')}: {value}"
                                            for key, value in root_cause.items()
                                            if value not in (None, "", [], {})
                                        )
                                    else:
                                        root_cause_text = str(root_cause)

                                    if isinstance(recommendations, list):
                                        recommendation_text = "; ".join(
                                            item if isinstance(item, str) else str(item)
                                            for item in recommendations
                                        )
                                    else:
                                        recommendation_text = str(recommendations)

                                    assistant_answer = (
                                        f"Investigation of Situation "
                                        f"{model_result.get('situation_id')} is completed. "
                                        f"{summary} "
                                        f"Root cause: {root_cause_text}. "
                                        f"Recommended actions: {recommendation_text}"
                                    )

                                elif function_name == "prepare_servicenow_incident":
                                    execution_id = model_result.get("execution_id")
                                    situation_id = model_result.get("situation_id")
                                    status = model_result.get("status", "Unknown")
                                    payload = (
                                        model_result.get("incident")
                                        or model_result.get("action_payload")
                                        or {}
                                    )

                                    assistant_answer = (
                                        f"The ServiceNow incident request for Situation {situation_id} "
                                        f"has been prepared. "
                                        f"The workflow execution ID is {execution_id}. "
                                        f"The current status is {status}. "
                                        f"Incident title: {payload.get('title', 'Not available')}. "
                                        f"Severity: {payload.get('severity', 'Not available')}. "
                                        f"Service: {payload.get('service', 'Not available')}. "
                                        f"No incident has been created yet. "
                                        f"Do you approve creating this mock ServiceNow incident? "
                                        f"Please explicitly say yes or no."
                                    )

                                elif function_name == "approve_servicenow_incident":
                                    execution_id = model_result.get("execution_id")
                                    status = model_result.get("status", "Unknown")
                                    action_result = model_result.get("result") or ""

                                    if status == "Success":
                                        assistant_answer = (
                                            f"Your approval was successful. "
                                            f"The mock ServiceNow incident has been created. "
                                            f"Workflow execution ID: {execution_id}. "
                                            f"{action_result}"
                                        )
                                    else:
                                        assistant_answer = (
                                            f"The approval request was processed, but the incident "
                                            f"was not confirmed as successfully created. "
                                            f"Workflow execution ID: {execution_id}. "
                                            f"Current status: {status}. "
                                            f"{action_result}"
                                        )

                                elif function_name == "reject_servicenow_incident":
                                    execution_id = model_result.get("execution_id")
                                    status = model_result.get("status", "Unknown")

                                    assistant_answer = (
                                        f"The ServiceNow incident request has been rejected. "
                                        f"Workflow execution ID: {execution_id}. "
                                        f"Current status: {status}. "
                                        f"No incident was created."
                                    )

                                else:
                                    assistant_answer = (
                                        f"The requested operation, {function_name}, "
                                        f"returned the following result: {model_result}"
                                    )

                                logger.info(
                                    "IncidentMind generated answer: {}",
                                    assistant_answer,
                                )

                                if assistant_answer:
                                    await websocket.send_json({
                                        "type": "transcript",
                                        "text": assistant_answer,
                                        "role": "assistant",
                                        "speak": True,
                                    })

                                    await websocket.send_json({
                                        "type": "turn_complete",
                                    })


                        finally:
                            tool_call_pending.clear()

                        continue


                    content = response.server_content

                    if not content:
                        continue

                    logger.info(
                        "Gemini content details: model_turn={}, "
                        "output_transcription={}, turn_complete={}, interrupted={}",
                        bool(content.model_turn),
                        bool(content.output_transcription),
                        bool(content.turn_complete),
                        bool(content.interrupted),
                    )

                    # Forward generated audio.
                    if content.model_turn:
                        for part in content.model_turn.parts:
                            if part.inline_data and part.inline_data.data:
                                audio_data = part.inline_data.data

                                await websocket.send_json({
                                    "type": "audio",
                                    "data": base64.b64encode(
                                        audio_data
                                    ).decode("utf-8"),
                                    "mime_type": "audio/pcm;rate=24000",
                                })

                    # Forward assistant transcript.
                    if content.output_transcription:
                        transcript = content.output_transcription.text

                        logger.info(
                            "Gemini assistant transcript: {!r}",
                            transcript,
                        )

                        if transcript:
                            await websocket.send_json({
                                "type": "transcript",
                                "text": transcript,
                                "role": "assistant",
                            })

                    # Forward user transcript.
                    if content.input_transcription:
                        transcript = content.input_transcription.text

                        if transcript:
                            await websocket.send_json({
                                "type": "transcript",
                                "text": transcript,
                                "role": "user",
                            })

                    if content.turn_complete:
                        await websocket.send_json({
                            "type": "turn_complete",
                        })




            send_task = asyncio.create_task(send_to_gemini())
            receive_task = asyncio.create_task(receive_from_gemini())

            tasks = {send_task, receive_task}

            try:
                done, _ = await asyncio.wait(
                    tasks,
                    return_when=asyncio.FIRST_COMPLETED,
                )

                for task in done:
                    exception = task.exception()

                    if exception:
                        raise exception

            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()

                await asyncio.gather(
                    *tasks,
                    return_exceptions=True,
                )

    except WebSocketDisconnect:
        pass

    except Exception as exc:
        logger.exception(
            "IncidentMind voice session failed: {}",
            type(exc).__name__,
        )

        try:
            await websocket.send_json({
                "type": "error",
                "message": (
                    "Voice session failed. "
                    "Check backend logs for details."
                ),
            })
            await websocket.close(code=1011)

        except Exception as cleanup_error:
            logger.warning(
                "WebSocket cleanup failed: {}",
                cleanup_error,
            )

    finally:
        if service:
            await service.close()
