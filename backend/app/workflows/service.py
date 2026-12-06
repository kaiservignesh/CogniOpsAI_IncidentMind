
from app.actions.dispatcher import ActionDispatcher
from app.models.situation import Situation
from app.workflows.email_formatter import build_situation_email
from app.workflows.execution import WorkflowExecution
from app.workflows.model import WorkflowPolicy
from app.workflows.rules import evaluate_condition

from sqlalchemy.orm import Session
from sqlalchemy import update


class WorkflowPolicyService:

    VOICE_SERVICENOW_POLICY = "IncidentMind Voice ServiceNow"

    def __init__(self):
        self.dispatcher = ActionDispatcher()

    # =========================================================
    # Policy CRUD
    # =========================================================

    def create_policy(self, db: Session, policy_data):
        policy = WorkflowPolicy(**policy_data.model_dump())

        db.add(policy)
        db.commit()
        db.refresh(policy)

        return policy

    def get_all_policies(self, db: Session):
        return (
            db.query(WorkflowPolicy)
            .order_by(WorkflowPolicy.created_at.desc())
            .all()
        )

    def get_policy_by_id(self, db: Session, policy_id: int):
        return (
            db.query(WorkflowPolicy)
            .filter(WorkflowPolicy.id == policy_id)
            .first()
        )

    def update_policy(self, db: Session, policy_id: int, policy_data):
        policy = self.get_policy_by_id(db, policy_id)

        if policy is None:
            return None

        update_data = policy_data.model_dump(exclude_unset=True)

        for field, value in update_data.items():
            setattr(policy, field, value)

        db.commit()
        db.refresh(policy)

        return policy

    # =========================================================
    # Policy evaluation
    # =========================================================


    def evaluate_policies(self, db: Session, situation: Situation):
        policies = (
            db.query(WorkflowPolicy)
            .filter(WorkflowPolicy.enabled.is_(True))
            .all()
        )

        return [
            policy
            for policy in policies
            if policy.name != self.VOICE_SERVICENOW_POLICY
            and evaluate_condition(situation, policy.condition)
        ]


    # =========================================================
    # Execution creation
    # =========================================================

    def create_execution(
        self,
        db: Session,
        situation: Situation,
        policy: WorkflowPolicy,
    ):
        existing_execution = (
            db.query(WorkflowExecution)
            .filter(
                WorkflowExecution.situation_id == situation.id,
                WorkflowExecution.policy_id == policy.id,
            )
            .order_by(WorkflowExecution.created_at.desc())
            .first()
        )

        if existing_execution is not None:
            return existing_execution

        action = policy.action or {}

        execution = WorkflowExecution(
            situation_id=situation.id,
            policy_id=policy.id,
            status="Pending Approval",
            action_type=action.get("type"),
            action_target=action.get("target"),
            action_payload=action,
        )

        db.add(execution)
        db.commit()
        db.refresh(execution)

        return execution

    # =========================================================
    # Voice-driven ServiceNow incident preparation
    # =========================================================

    def get_or_create_voice_servicenow_policy(self, db: Session):
        policy = (
            db.query(WorkflowPolicy)
            .filter(
                WorkflowPolicy.name == self.VOICE_SERVICENOW_POLICY
            )
            .first()
        )

        if policy is not None:
            action = policy.action or {}

            if action.get("type") != "servicenow":
                raise ValueError(
                    "The IncidentMind Voice ServiceNow policy "
                    "has an incompatible action type."
                )

            if not policy.enabled:
                raise ValueError(
                    "The IncidentMind Voice ServiceNow policy is disabled."
                )

            return policy

        policy = WorkflowPolicy(
            name=self.VOICE_SERVICENOW_POLICY,
            description=(
                "Creates a mock ServiceNow incident through "
                "IncidentMind voice commands after explicit approval."
            ),
            enabled=True,
            condition={},
            action={
                "type": "servicenow",
                "target": "servicenow",
            },
        )

        db.add(policy)
        db.commit()
        db.refresh(policy)

        return policy

    def prepare_servicenow_incident(
        self,
        db: Session,
        situation_id: int,
    ):
        situation = (
            db.query(Situation)
            .filter(Situation.id == situation_id)
            .first()
        )

        if situation is None:
            raise ValueError(
                f"Situation {situation_id} was not found."
            )

        policy = self.get_or_create_voice_servicenow_policy(db)

        # Reuse an outstanding execution instead of creating
        # multiple approval requests for the same situation.
        existing_execution = (
            db.query(WorkflowExecution)
            .filter(
                WorkflowExecution.situation_id == situation.id,
                WorkflowExecution.policy_id == policy.id,
                WorkflowExecution.status.in_(
                    ["Pending", "Pending Approval", "Approved", "Running"]
                ),
            )
            .order_by(WorkflowExecution.created_at.desc())
            .first()
        )

        if existing_execution is not None:
            return existing_execution

        description_parts = [
            situation.description or "",
        ]

        if situation.ai_summary:
            description_parts.append(
                f"AI Investigation Summary:\n{situation.ai_summary}"
            )

        if situation.ai_root_cause:
            description_parts.append(
                f"AI Root Cause Analysis:\n{situation.ai_root_cause}"
            )

        if situation.ai_recommendations:
            description_parts.append(
                f"AI Recommendations:\n{situation.ai_recommendations}"
            )

        description = "\n\n".join(
            part.strip()
            for part in description_parts
            if part and part.strip()
        )

        action_payload = {
            "type": "servicenow",
            "target": "servicenow",
            "title": situation.title,
            "description": description,
            "severity": situation.severity,
            "service": situation.service or "Unknown",
            "environment": situation.environment or "Unknown",
        }

        execution = WorkflowExecution(
            situation_id=situation.id,
            policy_id=policy.id,
            status="Pending Approval",
            action_type="servicenow",
            action_target="servicenow",
            action_payload=action_payload,
        )

        db.add(execution)
        db.commit()
        db.refresh(execution)

        return execution

    # =========================================================
    # Workflow execution
    # =========================================================

    def execute_workflow(self, db: Session, execution_id: int):
        # Atomically claim the execution.
        # Only one request can change Approved -> Running.
        claim = (
            db.query(WorkflowExecution)
            .filter(
                WorkflowExecution.id == execution_id,
                WorkflowExecution.status == "Approved",
            )
            .update(
                {
                    WorkflowExecution.status: "Running",
                },
                synchronize_session=False,
            )
        )

        db.commit()

        if claim != 1:
            return (
                db.query(WorkflowExecution)
                .filter(WorkflowExecution.id == execution_id)
                .first()
            )

        execution = (
            db.query(WorkflowExecution)
            .filter(WorkflowExecution.id == execution_id)
            .first()
        )

        try:
            situation = (
                db.query(Situation)
                .filter(
                    Situation.id == execution.situation_id
                )
                .first()
            )

            if situation is None:
                raise ValueError(
                    "Situation not found for workflow execution."
                )

            db.refresh(situation)

            action_payload = dict(
                execution.action_payload or {}
            )

            # Dynamic email body
            if (
                execution.action_type
                and execution.action_type.lower() == "email"
            ):
                custom_message = action_payload.get("body")

                action_payload["body"] = build_situation_email(
                    situation=situation,
                    execution=execution,
                    custom_message=custom_message,
                )

                execution.action_payload = action_payload
                db.commit()
                db.refresh(execution)

            # Dispatch action only after approval.
            result = self.dispatcher.dispatch(
                action_type=execution.action_type,
                payload=action_payload,
            )

            execution.status = "Success"
            execution.result = result

            db.commit()
            db.refresh(execution)

            return execution

        except Exception as exc:
            db.rollback()

            execution = (
                db.query(WorkflowExecution)
                .filter(
                    WorkflowExecution.id == execution_id
                )
                .first()
            )

            if execution is not None:
                execution.status = "Failed"
                execution.result = str(exc)

                db.commit()
                db.refresh(execution)

            print(
                f"Workflow execution {execution_id} failed: "
                f"{type(exc).__name__}: {exc}"
            )

            return execution

    # =========================================================
    # Human approval
    # =========================================================

    def approve_execution(self, db: Session, execution_id: int):
        # Only a pending execution can transition to Approved.
        approved = (
            db.query(WorkflowExecution)
            .filter(
                WorkflowExecution.id == execution_id,
                WorkflowExecution.status.in_(
                    ["Pending", "Pending Approval"]
                ),
            )
            .update(
                {
                    WorkflowExecution.status: "Approved",
                },
                synchronize_session=False,
            )
        )

        db.commit()

        if approved != 1:
            return (
                db.query(WorkflowExecution)
                .filter(WorkflowExecution.id == execution_id)
                .first()
            )

        return self.execute_workflow(db, execution_id)

    def reject_execution(self, db: Session, execution_id: int):
        rejected = (
            db.query(WorkflowExecution)
            .filter(
                WorkflowExecution.id == execution_id,
                WorkflowExecution.status.in_(
                    ["Pending", "Pending Approval"]
                ),
            )
            .update(
                {
                    WorkflowExecution.status: "Rejected",
                    WorkflowExecution.result: "Rejected by user.",
                },
                synchronize_session=False,
            )
        )

        db.commit()

        execution = (
            db.query(WorkflowExecution)
            .filter(WorkflowExecution.id == execution_id)
            .first()
        )

        return execution

    # =========================================================
    # Evaluate + create executions
    # =========================================================

    def evaluate_and_create_executions(
        self,
        db: Session,
        situation: Situation,
    ):
        matched_policies = self.evaluate_policies(db, situation)

        executions = []

        for policy in matched_policies:
            execution = self.create_execution(
                db,
                situation,
                policy,
            )

            executions.append(execution)

        return executions
