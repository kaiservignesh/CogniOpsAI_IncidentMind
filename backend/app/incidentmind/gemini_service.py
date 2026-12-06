
import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types


PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

GEMINI_MODEL = os.getenv(
    "GEMINI_LIVE_MODEL",
    "gemini-3.8-live",
)

GEMINI_TEXT_MODEL = os.getenv(
    "GEMINI_TEXT_MODEL",
    "gemini-3.8-flash",
)


class GeminiLiveService:

    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")

        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is missing from the root .env file."
            )

        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                api_version="v1beta"
            ),
        )

    def connect(self):

        tools = [
            types.Tool(
                function_declarations=[

                    # =========================================
                    # Operational overview
                    # =========================================

                    types.FunctionDeclaration(
                        name="get_operational_overview",
                        description=(
                            "Retrieve current IncidentMind operational "
                            "statistics, including total, active and "
                            "critical alerts, open situations, pending "
                            "investigations and recent situations. "
                            "Use this when the user asks about overall "
                            "system health or operational counts."
                        ),
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={},
                        ),
                    ),

                    # =========================================
                    # Situation investigation
                    # =========================================

                    types.FunctionDeclaration(
                        name="investigate_situation",
                        description=(
                            "Run an IncidentMind AI investigation for "
                            "a specific situation ID. Returns incident "
                            "details, alert evidence, summary, root "
                            "cause analysis and recommendations. "
                            "Use only when a valid situation ID is "
                            "known from the conversation or retrieved "
                            "operational overview."
                        ),
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "situation_id": types.Schema(
                                    type=types.Type.INTEGER,
                                    description=(
                                        "The exact IncidentMind "
                                        "situation ID to investigate."
                                    ),
                                ),
                            },
                            required=["situation_id"],
                        ),
                    ),

                    # =========================================
                    # Prepare ServiceNow incident
                    # =========================================

                    types.FunctionDeclaration(
                        name="prepare_servicenow_incident",
                        description=(
                            "Prepare a mock ServiceNow incident for "
                            "a specific IncidentMind situation. This "
                            "only creates a pending approval request. "
                            "It does NOT create the ServiceNow incident. "
                            "Use this when the user asks to prepare or "
                            "create an incident. After preparation, "
                            "tell the user the incident details and "
                            "execution ID, then ask for explicit "
                            "confirmation before approval."
                        ),
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "situation_id": types.Schema(
                                    type=types.Type.INTEGER,
                                    description=(
                                        "The exact situation ID for "
                                        "which the incident should "
                                        "be prepared."
                                    ),
                                ),
                            },
                            required=["situation_id"],
                        ),
                    ),

                    # =========================================
                    # Approve ServiceNow incident
                    # =========================================

                    types.FunctionDeclaration(
                        name="approve_servicenow_incident",
                        description=(
                            "Approve and execute a previously prepared "
                            "ServiceNow incident request. Use ONLY "
                            "after the user has explicitly confirmed "
                            "approval of that specific pending request. "
                            "A request to prepare an incident is NOT "
                            "approval. Do not infer approval from "
                            "silence, unrelated statements, or ambiguous "
                            "responses. Use the exact execution ID "
                            "returned by prepare_servicenow_incident."
                        ),
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "execution_id": types.Schema(
                                    type=types.Type.INTEGER,
                                    description=(
                                        "The exact pending workflow "
                                        "execution ID returned when "
                                        "the incident was prepared."
                                    ),
                                ),
                            },
                            required=["execution_id"],
                        ),
                    ),

                    # =========================================
                    # Reject ServiceNow incident
                    # =========================================

                    types.FunctionDeclaration(
                        name="reject_servicenow_incident",
                        description=(
                            "Reject a previously prepared pending "
                            "ServiceNow incident request when the "
                            "user explicitly declines it. Use the "
                            "exact execution ID returned during "
                            "preparation. Rejection must not execute "
                            "the incident action."
                        ),
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "execution_id": types.Schema(
                                    type=types.Type.INTEGER,
                                    description=(
                                        "The exact pending workflow "
                                        "execution ID to reject."
                                    ),
                                ),
                            },
                            required=["execution_id"],
                        ),
                    ),
                ]
            )
        ]

        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            tools=tools,
            system_instruction=(
                "You are IncidentMind, a voice-based IT operations "
                "assistant. Help engineers investigate alerts and "
                "incidents. Be concise, professional, and evidence-based. "

                "Never invent incident details, root causes, metrics, "
                "execution IDs, or situation IDs. "

                "Use get_operational_overview when asked about current "
                "operational health or counts. "

                "Use investigate_situation when asked to investigate "
                "a known situation ID. If the user asks to investigate "
                "the latest incident, retrieve the operational overview "
                "first and use the ID of the most recent situation. "

                "Use prepare_servicenow_incident when the user asks "
                "to prepare a ServiceNow incident. Preparation does "
                "not create an incident. After preparation, communicate "
                "the execution ID and incident details, then ask the "
                "user for explicit approval. "

                "NEVER call approve_servicenow_incident until the "
                "user explicitly confirms the specific pending "
                "ServiceNow incident request. A request to prepare "
                "an incident is not approval. Do not treat silence, "
                "unrelated conversation, or ambiguous responses as "
                "approval. "

                "Use reject_servicenow_incident when the user explicitly "
                "declines a pending incident request. "

                "Always use the exact execution ID returned by the "
                "preparation tool when approving or rejecting. "
                "Never invent or guess an execution ID. "

                "Never execute production changes or remediation "
                "without explicit human approval."
            ),
        )

        return self.client.aio.live.connect(
            model=GEMINI_MODEL,
            config=config,
        )

    async def generate_text(self, prompt: str) -> str:
        """Generate a text response from IncidentMind tool results."""

        response = await self.client.aio.models.generate_content(
            model=GEMINI_TEXT_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are IncidentMind, an IT operations intelligence "
                    "assistant. Answer using only the supplied tool results. "
                    "Never invent metrics, incident details, root causes, "
                    "or recommendations. Be concise and suitable for "
                    "spoken delivery. Clearly communicate uncertainty."
                ),
                temperature=0.2,
                max_output_tokens=400,
            ),
        )

        return (response.text or "").strip()

    async def close(self):
        await self.client.aio.aclose()
