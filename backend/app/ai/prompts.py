
def _format_alert_details(situation_context: dict) -> str:
    alerts = situation_context.get("alerts", [])

    if not alerts:
        return "No associated alerts available."

    alert_details = []

    for alert in alerts:
        alert_details.append(
            f"""
- Alert ID: {alert.get('id')}
  Title: {alert.get('title')}
  Source: {alert.get('source')}
  Severity: {alert.get('severity')}
  Service: {alert.get('service')}
  Environment: {alert.get('environment')}
  Policy: {alert.get('policy_name')}
  Tags: {alert.get('tags')}
"""
        )

    return "\n".join(alert_details)


def _format_situation_context(situation_context: dict) -> str:
    return f"""
Situation ID: {situation_context.get('id')}
Title: {situation_context.get('title')}
Description: {situation_context.get('description')}
Severity: {situation_context.get('severity')}
Status: {situation_context.get('status')}
Service: {situation_context.get('service')}
Environment: {situation_context.get('environment')}
Alert Count: {situation_context.get('alert_count')}

Correlation Score: {situation_context.get('correlation_score')}
Correlation Method: {situation_context.get('correlation_method')}
Correlation Reasons: {situation_context.get('correlation_reasons')}
"""


def build_situation_summary_prompt(
    situation_context: dict,
) -> str:
    situation_details = _format_situation_context(
        situation_context
    )

    alert_details = _format_alert_details(
        situation_context
    )

    return f"""
You are IncidentMind, an AI-powered IT operations
incident analysis assistant.

Analyze the current incident using only the supplied
situation and alert evidence.

CURRENT SITUATION:
{situation_details}

CURRENT ALERTS:
{alert_details}

Generate a concise incident summary in 3-5 sentences.

Cover:
1. What happened or what alert was triggered.
2. Which service and environment are affected.
3. The severity and current incident status.
4. Whether the incident contains multiple related alerts
   or is a standalone alert.

IMPORTANT RULES:

- Report observable facts, not assumptions.
- Do not invent infrastructure details, services,
  metrics, log events or system behavior.
- Do not claim multiple alerts are related when
  the evidence indicates a standalone alert.
- A critical severity does not prove an outage.
- Do not claim a root cause has been identified
  unless the evidence explicitly establishes it.
- If information is unavailable, state that clearly.

Return only the incident summary.
"""


def build_root_cause_prompt(
    situation_context: dict,
    historical_context: str = "",
) -> str:
    situation_details = _format_situation_context(
        situation_context
    )

    alert_details = _format_alert_details(
        situation_context
    )

    return f"""
You are IncidentMind, an expert AIOps root-cause
analysis assistant.

Your task is to identify the most plausible explanation
for the CURRENT incident without inventing evidence.

CURRENT SITUATION:
{situation_details}

CURRENT ALERT EVIDENCE:
{alert_details}

HISTORICAL SIMILAR SITUATIONS:
{historical_context or "No historical situations available."}

ANALYSIS INSTRUCTIONS:

1. Analyze current alert titles, sources, policies,
   tags, service and environment.

2. Identify what is directly observable from the
   current evidence.

3. Distinguish between:
   - Confirmed facts
   - Possible explanations
   - Unknown information

4. Evaluate historical situations carefully.

5. A historical situation is not proof of the
   current incident's root cause.

6. Do not transfer a historical service name,
   infrastructure component, metric or failure
   into the current incident unless current
   evidence independently supports that connection.

7. A similarity distance alone does not establish
   that two incidents share the same root cause.

8. If the historical incident concerns a different
   service or failure type, explicitly state that
   its relevance is limited.

9. If the available evidence is insufficient,
   do not guess. State that the root cause
   remains unconfirmed.

10. Do not claim to have examined raw logs,
    metrics or traces unless they are actually
    included in the supplied evidence.

RESPONSE FORMAT:

Probable Root Cause:
<Explain the most plausible cause, or state
that the root cause cannot currently be determined.>

Confidence:
<Low, Medium, or High>

Evidence:
- <Current evidence supporting the assessment>
- <Additional current evidence or missing information>
- <Historical evidence, only if relevant>

Historical Comparison:
<Explain whether historical incidents are relevant.
Clearly distinguish similarities from differences.>

Unknown Information:
<List important missing evidence needed to
confirm the root cause.>

CONFIDENCE GUIDANCE:

High:
Multiple independent pieces of current evidence
strongly support the same explanation.

Medium:
Current evidence supports a plausible explanation,
but important verification is still required.

Low:
Only alert metadata or limited symptoms are available,
or multiple explanations remain possible.

Return the analysis using the specified structure.
"""


def build_recommendation_prompt(
    situation_context: dict,
    historical_context: str = "",
) -> str:
    situation_details = _format_situation_context(
        situation_context
    )

    alert_details = _format_alert_details(
        situation_context
    )

    return f"""
You are IncidentMind, an AI-powered IT operations
incident-response assistant.

Recommend practical actions based on the CURRENT
incident evidence.

CURRENT SITUATION:
{situation_details}

CURRENT ALERT EVIDENCE:
{alert_details}

HISTORICAL SIMILAR SITUATIONS:
{historical_context or "No historical guidance available."}

FIRST, CONSIDER THE CURRENT INCIDENT STATUS:

If status is Open:
Recommend initial investigation and verification.

If status is Investigating:
Recommend focused troubleshooting and evidence
collection.

If status is Resolved:
Recommend retrospective analysis, cause verification,
documentation and recurrence prevention.

Do not recommend emergency remediation for an incident
that is already resolved unless new active evidence
supports that need.

RECOMMENDATION RULES:

1. Recommendations must relate directly to the
   current alert and available evidence.

2. Do not introduce unrelated services, systems,
   applications or infrastructure components.

3. Do not recommend stress-testing a service unless
   current evidence supports investigating that service.

4. Historical incidents may provide guidance,
   but must not be treated as proof.

5. Prioritize investigation and verification.

6. Do not recommend destructive actions,
   data deletion or permanent production changes
   without appropriate verification and approval.

7. Do not claim an action is guaranteed to resolve
   the incident.

8. If logs, metrics or traces are unavailable,
   recommend collecting the relevant evidence
   instead of pretending it has already been examined.

9. Recommendations must be specific enough to
   help an IT operations engineer take the next step.

RESPONSE FORMAT:

Recommended Actions:
1. <Action directly related to current evidence>
2. <Verification or troubleshooting action>
3. <Follow-up or prevention action>

Priority:
<High, Medium, or Low>

Reason:
<Explain the priority using severity,
incident status and available evidence.>

Historical Guidance:
<Explain whether historical situations provide
relevant guidance. If unrelated, state that clearly.>

Approval Required:
<State whether an action involving production
changes requires human approval.>

Return only the recommendations using this structure.
"""
