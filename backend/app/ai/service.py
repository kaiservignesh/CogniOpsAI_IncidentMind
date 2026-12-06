from app.ai.client import OllamaClient
from app.ai.vector_store import VectorStore
from app.ai.prompts import (
    build_recommendation_prompt,
    build_root_cause_prompt,
    build_situation_summary_prompt,
)
from datetime import datetime, timezone

from app.models.situation import Situation
from sqlalchemy.orm import Session
import requests



class AIService:
    def __init__(self):
        self.client = OllamaClient()
        self.vector_store = VectorStore()

    def summarize_situation(
        self,
        situation_context: dict,
    ) -> str:
        prompt = build_situation_summary_prompt(
            situation_context
        )

        return self.client.generate(prompt)

    # def analyze_root_cause(
    #     self,
    #     situation_context: dict,
    # ) -> str:
    #     prompt = build_root_cause_prompt(
    #         situation_context
    #     )

    #     return self.client.generate(prompt)



    def analyze_root_cause(self, situation_context: dict) -> str:
        alerts = situation_context.get("alerts", [])
        similar = self.find_similar_situations(
            situation_context,
            limit=3,
        )

        documents = similar.get("documents", [[]])
        has_history = bool(documents and documents[0])

        evidence = []

        for alert in alerts:
            evidence.append(
                f"- Alert ID: {alert.get('id')}\n"
                f"  Title: {alert.get('title')}\n"
                f"  Source: {alert.get('source')}\n"
                f"  Severity: {alert.get('severity')}\n"
                f"  Service: {alert.get('service')}\n"
                f"  Policy: {alert.get('policy_name')}"
            )

        historical_statement = (
            "Relevant historical situations were retrieved. "
            "They are supporting context only and do not prove the root cause."
            if has_history
            else "No relevant historical situations were found for this service."
        )

        return (
            "Root Cause Assessment:\n\n"
            "Root cause cannot be determined from the available evidence.\n\n"
            "Confidence: Low\n\n"
            "Confirmed Evidence:\n"
            + ("\n".join(evidence) if evidence else "No alert evidence available.")
            + "\n\nHistorical Comparison:\n"
            + historical_statement
            + "\n\nUnknown Information:\n"
            "- The actual Windows Event Log entries that triggered the alert.\n"
            "- The specific event ID, error message, or event details.\n"
            "- Whether the alert represents an actual system issue or a monitoring condition.\n"
            "- Any relevant system or configuration changes.\n\n"
            "No specific root cause has been established. "
            "Further investigation requires the underlying Windows Event Log evidence."
        )




    def recommend_actions(self, situation_context: dict) -> str:
        status = str(
            situation_context.get("status", "Unknown")
        ).strip().lower()

        severity = situation_context.get("severity", "Unknown")
        alerts = situation_context.get("alerts", [])

        if status == "resolved":
            actions = [
                "Review the Windows Event Log entries associated with Alert ID "
                f"{alerts[0].get('id')}." if alerts else
                "Review the available alert evidence.",
                "Verify that the Grafana alert rule correctly identifies the "
                "intended Windows Event Log condition.",
                "Document the actual cause and resolution if supporting evidence "
                "is available.",
                "Review alert thresholds and notification rules to reduce "
                "unnecessary repeat alerts.",
            ]

            priority = "Medium"
            reason = (
                "The incident is already resolved. Recommendations focus on "
                "retrospective analysis and recurrence prevention."
            )

        elif status == "investigating":
            actions = [
                "Collect the Windows Event Log entries associated with the alert.",
                "Check the event ID, timestamp, severity, and event message.",
                "Compare the event details with the Grafana alert rule conditions.",
                "Verify the affected host and service before taking corrective action.",
            ]

            priority = "High"
            reason = (
                "The incident is under investigation and requires evidence "
                "collection."
            )

        else:
            actions = [
                "Review the alert details and identify the affected Windows host.",
                "Collect the relevant Windows Event Log entries.",
                "Verify the Grafana alert rule and its triggering conditions.",
                "Determine whether the alert represents an actual system issue.",
            ]

            priority = "High" if severity.lower() == "critical" else "Medium"
            reason = (
                "Investigation is required because the alert has not been "
                "confirmed as resolved."
            )

        recommendations = "\n".join(
            f"{index}. {action}"
            for index, action in enumerate(actions, start=1)
        )

        return (
            "Recommended Actions:\n"
            f"{recommendations}\n\n"
            f"Priority: {priority}\n"
            f"Reason: {reason}\n\n"
            "Historical Guidance: "
            "No relevant historical situations available."
            if not self.find_similar_situations(
                situation_context, limit=3
            ).get("documents", [[]])[0]
            else
            "Historical Guidance: Historical situations are available "
            "for reference only; verify their relevance before applying them."
        ) + "\n\nApproval Required: Yes for production changes or remediation."


    def store_situation(
        self,
        situation_context: dict,
    ):
        alerts = situation_context.get(
            "alerts",
            [],
        )

        alert_text = "\n".join(
            alert["title"]
            for alert in alerts
        )

        document = (
            f"Situation: "
            f"{situation_context.get('title')}\n"
            f"Severity: "
            f"{situation_context.get('severity')}\n"
            f"Service: "
            f"{situation_context.get('service')}\n"
            f"Environment: "
            f"{situation_context.get('environment')}\n"
            f"Description: "
            f"{situation_context.get('description')}\n"
            f"Alerts:\n{alert_text}"
        )

        self.vector_store.add_situation(
            situation_id=situation_context["id"],
            document=document,
            metadata={
                "severity": situation_context.get(
                    "severity"
                ),
                "service": situation_context.get(
                    "service"
                ),
                "environment": situation_context.get(
                    "environment"
                ),
            },
        )

        return {
            "status": "stored",
            "situation_id": situation_context["id"],
        }



    def find_similar_situations(self, situation_context: dict, limit: int = 3):
        query = (
            f"{situation_context.get('title')} "
            f"{situation_context.get('description')} "
            f"{situation_context.get('service')} "
            f"{situation_context.get('environment')}"
        )

        service = situation_context.get("service")

        where = (
            {"service": service.strip().lower()}
            if isinstance(service, str) and service.strip()
            else None
        )

        return self.vector_store.search_similar(
            query=query,
            limit=limit,
            where=where,
        )



    def analyze_situation(
        self,
        db: Session,
        situation_id: int,
        situation_context: dict,
    ):
        situation = (
            db.query(Situation)
            .filter(
                Situation.id == situation_id
            )
            .first()
        )

        if situation is None:
            return None

        try:
            situation.ai_status = "Processing"
            db.commit()

            summary = self.summarize_situation(
                situation_context
            )

            root_cause = self.analyze_root_cause(
                situation_context
            )

            recommendations = self.recommend_actions(
                situation_context
            )

            situation.ai_summary = summary
            situation.ai_root_cause = root_cause
            situation.ai_recommendations = (
                recommendations
            )

            situation.ai_status = "Completed"
            situation.ai_updated_at = (
                datetime.now(timezone.utc)
            )

            db.commit()
            db.refresh(situation)

            return {
                "status": "Completed",
                "situation": situation,
            }

        except requests.exceptions.ConnectionError:
            situation.ai_status = "Failed"
            db.commit()
            db.refresh(situation)

            return {
                "status": "Failed",
                "message": (
                    "AI analysis failed because the "
                    "Ollama service is unavailable."
                ),
                "situation": situation,
            }

        except Exception:
            situation.ai_status = "Failed"
            db.commit()
            db.refresh(situation)

            raise


