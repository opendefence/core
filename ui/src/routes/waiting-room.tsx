"use client";

import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import { isEnded, useEnrollmentStatus } from "@/api/enrollment";
import { clearEnrollment, readToken } from "@/api/token";
import { useInstance } from "@/api/health";
import { appUrl } from "@/lib/origins";
import { Button } from "@/components/ui/button";
import { CompactHeader } from "@/components/CompactHeader";
import { SimpleConfirmationModal } from "@/components/ConfirmationModals";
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
    error,
  } = useEnrollmentStatus(5000);
  // Rejected or expired: this request cannot be approved any more
  const ended = isEnded(error);

  const callsign = status?.callsign ?? "";
  const approveCode = status?.approvalCode ?? "";

  // The id names the user to the API, the callsign only names them to the admin.
  const approvalUrl = `${appUrl(domain)}approve-user?user=${status?.id ?? ""}&callsign=${callsign}&approvalcode=${approveCode}`;

  useEffect(() => {
    if (!readToken()) navigate({ to: "/login" });
  }, [navigate]);

  useEffect(() => {
    if (!status?.approved) return;
    toast.success(t("waitingRoom.approvedToast"));
    window.location.replace("/mtls-install");
  }, [status?.approved, t]);

  const [leaveOpen, setLeaveOpen] = useState(false);
  const startOver = () => {
    clearEnrollment();
    window.location.replace("/login");
  };

  return (
    <div
      data-testid="waiting-room-page"
      className="flex min-h-dvh flex-col bg-background p-4 md:p-8"
    >
      <div className="mx-auto flex w-full max-w-md flex-1 flex-col gap-6 md:max-w-4xl md:gap-8">
        {/* A live request asks first. An ended one has nothing to lose. */}
        <CompactHeader
          instance={instance}
          onBack={ended ? startOver : () => setLeaveOpen(true)}
        />

        <div className="flex flex-col gap-4 md:my-auto md:gap-6">
          <div className="space-y-1 text-center">
            <h1 className="text-3xl font-bold leading-tight tracking-tight text-balance md:text-4xl">
              {t(ended ? "waitingRoom.ended.title" : "waitingRoom.title")}
            </h1>
            <p className="text-base leading-snug text-muted-foreground text-balance md:text-lg">
              {t(
                ended
                  ? "waitingRoom.ended.description"
                  : "waitingRoom.description",
              )}
            </p>
          </div>

          {ended ? (
            <Button
              size="lg"
              onClick={startOver}
              data-testid="waiting-room-start-over"
              className="mx-auto"
            >
              {t("waitingRoom.startOver")}
            </Button>
          ) : (
            <>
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
            </>
          )}
        </div>
      </div>

      <SimpleConfirmationModal
        open={leaveOpen}
        onOpenChange={setLeaveOpen}
        title={t("waitingRoom.startOver")}
        description={t("waitingRoom.startOverConfirm")}
        actionText={t("waitingRoom.startOver")}
        onConfirm={startOver}
        isDangerous
        testId="waiting-room-leave"
      />
    </div>
  );
}

export default WaitingRoomPage;
