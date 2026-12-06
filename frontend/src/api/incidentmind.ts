
import apiClient from "./client";

export interface IncidentMindAlert {
  id: number;
  title: string;
  source: string;
  severity: string;
  service?: string | null;
  environment?: string | null;
  policy_name?: string | null;
  tags?: string | null;
}

export interface IncidentMindInvestigation {
  situation_id: number;
  investigation_status: string;

  incident: {
    title: string;
    description: string;
    severity: string;
    status: string;
    service: string;
    environment: string;
  };

  analysis: {
    summary: string;
    root_cause: string;
    recommendations: string;
    updated_at: string;
  };

  evidence: {
    alert_count: number;
    alerts: IncidentMindAlert[];
    correlation_score: number;
    correlation_method: string;
    correlation_reasons: string[];
  };
}

export async function investigateSituation(
  situationId: number,
): Promise<IncidentMindInvestigation> {
  const response =
    await apiClient.post<IncidentMindInvestigation>(
      `/api/incidentmind/investigate/${situationId}`,
    );

  return response.data;
}
