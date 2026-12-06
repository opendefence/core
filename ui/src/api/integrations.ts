import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import type { components } from "./schema";

export type Integration = components["schemas"]["IntegrationResponse"];

export const INTEGRATION_POLL_MS = 30000;

const INTEGRATION_TIMEOUT_MS = 10000;

/** Past two missed reads the states are unknown, not what they last were. */
export const INTEGRATION_STALE_AFTER_MS =
  INTEGRATION_POLL_MS * 2 + INTEGRATION_TIMEOUT_MS;

async function read(language: string) {
  const { data, error } = await api.GET("/api/v3/integrations", {
    params: { query: { language } },
    signal: AbortSignal.timeout(INTEGRATION_TIMEOUT_MS),
  });
  if (error) throw new Error("Failed to load the integrations");
  return data;
}

const withUi = (integrations: Integration[]) =>
  integrations.filter((integration) => integration.component);

/** Integrations that have a UI to open, in the closest language they offer. */
export function useIntegrations(language: string) {
  return useQuery({
    queryKey: ["integrations", language],
    queryFn: () => read(language),
    select: withUi,
  });
}

/** Every installed integration, kept fresh. Its own entry, so polling never redraws the grid. */
export function useIntegrationStatus(language: string) {
  return useQuery({
    queryKey: ["integrations", "status", language],
    queryFn: () => read(language),
    refetchInterval: INTEGRATION_POLL_MS,
    retry: 1,
  });
}
