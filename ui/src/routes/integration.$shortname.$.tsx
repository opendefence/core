"use client";

import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState, useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useIntegrations } from "@/api/integrations";
import { useTranslation } from "react-i18next";
import { useLanguage } from "@/hooks/useLanguage";
import {
  IntegrationLoading,
  IntegrationError,
} from "@/components/integration/IntegrationLoadingStates";
import { ArrowLeft } from "lucide-react";
import { MarkdownRenderer } from "@/components/integration/MarkdownRenderer";
import { useInstance } from "@/api/health";
import { isInternal } from "@/lib/origins";
import { useUserType } from "@/hooks/auth/useUserType";
import { loadRemoteComponent } from "@/components/integration/remoteComponentLoader";
import type { Host } from "@/components/integration/remoteContract";
import { RemoteBoundary } from "@/components/integration/RemoteBoundary";
import { RemoteComponentFallback } from "@/components/integration/RemoteComponentFallback";
import { RemoteGuides } from "@/components/integration/RemoteGuides";

export const Route = createFileRoute("/integration/$shortname/$")({
  component: IntegrationPage,
  // Each integration starts with its own state
  remountDeps: ({ params }) => params.shortname,
});

function IntegrationPage() {
  const { t } = useTranslation();
  const { shortname } = Route.useParams();
  const navigate = useNavigate();
  const [markdownContent, setMarkdownContent] = useState("");
  const [markdownLoading, setMarkdownLoading] = useState(false);
  const { currentLanguage } = useLanguage();
  const [openGuide, setOpenGuide] = useState<string | null>(null);
  const { domain } = useInstance();
  const { callsign, roles } = useUserType();
  const host = useMemo<Host>(
    () => ({
      locale: currentLanguage,
      domain,
      basePath: `/integration/${shortname}`,
      user: { callsign: callsign ?? "", roles },
      guides: { open: setOpenGuide },
    }),
    [currentLanguage, domain, shortname, callsign, roles],
  );

  const {
    data: integrations = [],
    isLoading: integrationsLoading,
    error: integrationsError,
  } = useIntegrations(currentLanguage);

  const integration = integrations.find((p) => p.name === shortname);
  const entry =
    integration?.component?.type === "component"
      ? integration.component.ref
      : null;

  // A retry is a new attempt, so a failed load is never served again
  const [attempt, setAttempt] = useState(0);
  const remote = useQuery({
    // The guides have texts, so each language is its own load
    queryKey: ["remote", shortname, entry, attempt, host.locale],
    queryFn: () =>
      loadRemoteComponent(shortname, entry ?? "", host, attempt > 0),
    // The host is constant for the remote, so the domain and the user must be known first
    enabled: entry !== null && domain !== "" && callsign !== null,
    retry: false,
    staleTime: Infinity,
    gcTime: Infinity,
  });

  useEffect(() => {
    if (integrationsLoading) {
      return;
    }

    if (!integrationsLoading && !integration) {
      navigate({ to: "/" });
      return;
    }

    // An external document is not loaded, so the page shows the description
    if (
      integration?.component?.type === "markdown" &&
      isInternal(integration.component.ref)
    ) {
      setMarkdownLoading(true);
      fetch(integration.component.ref)
        .then((res) => res.text())
        .then((text) => {
          setMarkdownContent(text);
          setMarkdownLoading(false);
        })
        .catch((err) => {
          console.error("Failed to load markdown:", err);
          setMarkdownLoading(false);
        });
    }
  }, [integration, navigate, integrationsLoading, integrations]);

  if (integrationsLoading) {
    return <IntegrationLoading message={t("product.loadingProducts")} />;
  }

  if (integrationsError) {
    return <IntegrationError onGoHome={() => navigate({ to: "/" })} />;
  }

  if (!integration) {
    return <IntegrationLoading message={t("product.notFoundRedirect")} />;
  }

  const Remote = remote.data?.Page;
  const fallback = (
    <RemoteComponentFallback
      shortname={shortname}
      onRetry={() => setAttempt((current) => current + 1)}
    />
  );

  return (
    <div
      data-testid="integration-page"
      data-integration-shortname={shortname}
      data-integration-component-type={integration.component?.type ?? ""}
    >
      {remote.isError ? (
        fallback
      ) : Remote ? (
        <RemoteBoundary key={attempt} fallback={fallback}>
          <div data-integration={shortname}>
            <Remote key={host.locale} host={host} />
          </div>
          <RemoteGuides
            shortname={shortname}
            host={host}
            guides={remote.data?.guides ?? []}
            open={openGuide}
            onOpenChange={setOpenGuide}
          />
        </RemoteBoundary>
      ) : entry !== null ? (
        <div
          data-testid="integration-remote-loading"
          className="text-center space-y-4 py-12 text-2xl font-bold text-foreground"
        >
          {t("product.loadingRemote")}
        </div>
      ) : integration.component?.type === "markdown" ? (
        <div>
          <button
            onClick={() => navigate({ to: "/" })}
            className="inline-flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground transition-colors mb-4"
          >
            <ArrowLeft className="w-4 h-4" />
            {t("common.home")}
          </button>
          <h1 className="text-2xl font-bold mb-6">{integration.title}</h1>
          <div className="max-w-4xl">
            <MarkdownRenderer
              content={markdownContent}
              isLoading={markdownLoading}
              fallbackTitle={integration.title}
              fallbackDescription={integration.description}
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
