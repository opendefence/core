"use client";

import type React from "react";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { useUserType } from "@/hooks/auth/useUserType";
import { useIntegrations, type Integration } from "@/api/integrations";
import { MtlsInfoModal } from "@/components/MtlsInfoModal";
import { useTranslation } from "react-i18next";
import { useLanguage } from "@/hooks/useLanguage";
import {
  IntegrationCard,
  ExitConfirmDialog,
  HomeGreeting,
  AdminToolsSection,
} from "@/components/home";

export const Route = createFileRoute("/")({
  component: HomePage,
});

function HomePage() {
  const navigate = useNavigate();
  const [exitDialogOpen, setExitDialogOpen] = useState(false);
  const [exitUrl, setExitUrl] = useState("");
  const [mtlsInfoOpen, setMtlsInfoOpen] = useState(false);
  const { t } = useTranslation();
  const { currentLanguage } = useLanguage();
  const {
    userType,
    isValidUser,
    callsign,
    isLoading: userTypeLoading,
  } = useUserType();

  const { data: integrations = [], isLoading: integrationsLoading } =
    useIntegrations(currentLanguage);

  if (userTypeLoading || integrationsLoading) {
    return (
      <div
        data-testid="home-loading"
        className="min-h-screen flex items-center justify-center bg-background"
      >
        <div className="text-center space-y-4">
          <div className="w-12 h-12 border-4 border-primary border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-muted-foreground">{t("home.loadingServices")}</p>
        </div>
      </div>
    );
  }

  if (!userTypeLoading && !callsign) {
    navigate({ to: "/login" });
    return null;
  }

  const handleIntegrationClick = (integration: Integration) => {
    if (!isValidUser) return;

    if (integration.component?.type === "link") {
      setExitUrl(integration.component.ref);
      setExitDialogOpen(true);
    } else {
      navigate({
        to: "/integration/$shortname",
        params: { shortname: integration.name },
      });
    }
  };

  const handleDocsClick = (docsUrl: string | null, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!isValidUser || !docsUrl) return;

    setExitUrl(docsUrl);
    setExitDialogOpen(true);
  };

  const handleConfirmExit = () => {
    window.open(exitUrl, "_blank", "noopener,noreferrer");
    setExitDialogOpen(false);
    setExitUrl("");
  };

  return (
    <>
      <div data-testid="home-page" className="mb-12 space-y-6">
        <HomeGreeting callsign={callsign} isValidUser={isValidUser} />

        {userType === "admin" && (
          <AdminToolsSection
            onNavigate={() => navigate({ to: "/manage-users" })}
          />
        )}
      </div>

      <div
        data-testid="integration-grid"
        className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6"
      >
        {integrations.map((integration: Integration) => (
          <IntegrationCard
            key={integration.name}
            integration={integration}
            isValidUser={isValidUser}
            onIntegrationClick={handleIntegrationClick}
            onDocsClick={handleDocsClick}
          />
        ))}
      </div>

      <ExitConfirmDialog
        open={exitDialogOpen}
        onOpenChange={setExitDialogOpen}
        exitUrl={exitUrl}
        onConfirm={handleConfirmExit}
      />

      <MtlsInfoModal open={mtlsInfoOpen} onOpenChange={setMtlsInfoOpen} />
    </>
  );
}
