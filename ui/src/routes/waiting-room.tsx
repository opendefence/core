"use client";

import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import { ensureRequest } from "@/api/certificates";
import { useEnrollmentStatus } from "@/api/enrollment";
import { readToken } from "@/api/token";
import { useInstance } from "@/api/health";
import { appUrl } from "@/lib/origins";
import { CompactHeader } from "@/components/CompactHeader";
import { ApprovalHandoff } from "@/components/waiting-room/ApprovalHandoff";
import { ApprovalStatus } from "@/components/waiting-room/ApprovalStatus";

export const Route = createFileRoute("/waiting-room")({
  component: WaitingRoomPage,
});

function WaitingRoomPage() {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const { instance, domain } = useInstance();

  const {
    data: status,
    dataUpdatedAt,
    isError,
    failureCount,
  } = useEnrollmentStatus(5000);

  const callsign = status?.callsign ?? "";
  const approveCode = status?.approvalCode ?? "";

  // The id names the user to the API, the callsign only names them to the admin.
  const approvalUrl = `${appUrl(domain)}approve-user?user=${status?.id ?? ""}&callsign=${callsign}&approvalcode=${approveCode}`;

  useEffect(() => {
    if (!readToken()) navigate({ to: "/login" });
  }, [navigate]);

  // The signing request goes out now, so that the admin approves a request that exists.
  const userId = status?.id;
  const commonName = status?.certificateCommonName;
  const uri = status?.certificateUri;
  useEffect(() => {
    if (!userId || !commonName || !uri) return;
    // The install page sends it again and reports a failure.
    ensureRequest(userId, commonName, uri, true).catch(() => undefined);
  }, [userId, commonName, uri]);

  useEffect(() => {
    if (!status?.approved) return;
    toast.success(t("waitingRoom.approvedToast"));
    window.location.replace("/mtls-install");
  }, [status?.approved, t]);

  return (
    <div
      data-testid="waiting-room-page"
      className="flex min-h-dvh flex-col bg-background p-4 md:p-8"
    >
      <div className="mx-auto flex w-full max-w-md flex-1 flex-col gap-6 md:max-w-4xl md:gap-8">
        <CompactHeader instance={instance} />

        <div className="flex flex-col gap-4 md:my-auto md:gap-6">
          <div className="space-y-1 text-center">
            <h1 className="text-3xl font-bold leading-tight tracking-tight text-balance md:text-4xl">
              {t("waitingRoom.title")}
            </h1>
            <p className="text-base leading-snug text-muted-foreground text-balance md:text-lg">
              {t("waitingRoom.description")}
            </p>
          </div>

          <ApprovalHandoff approvalUrl={approvalUrl} callsign={callsign} />

          {/* isError only flips after react-query's retries run out. */}
          <ApprovalStatus
            callsign={callsign}
            approveCode={approveCode}
            approvalUrl={approvalUrl}
            lastCheckedAt={dataUpdatedAt}
            failing={isError || failureCount > 0}
            className="mx-auto w-full max-w-md"
          />
        </div>
      </div>
    </div>
  );
}

export default WaitingRoomPage;
