import { useState } from "react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import {
  useUserCertificates,
  useWithdrawCertificate,
  type UserCertificate,
} from "@/api/userCertificates";
import { TypeConfirmationModal } from "@/components/ConfirmationModals";
import { RemovableList } from "@/components/manage-groups/RemovableList";

const DATE = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  year: "numeric",
});

/** The API also refuses the certificate that the caller is logged in with. */
function canWithdraw({ current, state }: UserCertificate): boolean {
  return !current && (state === "Issued" || state === "PendingApproval");
}

/** The certificates of one user, or of the caller when no user is given. */
export function CertificateList({ userId }: { userId?: string }) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<string | null>(null);
  const { data: certificates, isError } = useUserCertificates(userId);
  const withdraw = useWithdrawCertificate({
    onSuccess: (_, name) => toast.success(t("certificates.removed", { name })),
    onError: (error) => toast.error(error.message),
    onSettled: () => setChosen(null),
  });

  if (!certificates) {
    return isError ? (
      <p className="text-sm text-muted-foreground">
        {t("certificates.failed")}
      </p>
    ) : null;
  }

  const note = ({ current, state, notAfter }: UserCertificate) =>
    [
      t(`certificates.states.${state}`),
      state === "Issued" &&
        notAfter &&
        t("certificates.until", { date: DATE.format(new Date(notAfter)) }),
      current && `(${t("certificates.current")})`,
    ]
      .filter(Boolean)
      .join(" ");

  return (
    <>
      <RemovableList
        entries={certificates.map((certificate) => ({
          id: certificate.name,
          label: certificate.name,
          note: note(certificate),
          fixed: !canWithdraw(certificate),
        }))}
        empty={t("certificates.none")}
        removeLabel={t("certificates.remove")}
        onRemove={setChosen}
        disabled={withdraw.isPending}
        testid="certificates"
      />
      <TypeConfirmationModal
        open={chosen !== null}
        onOpenChange={(open) => !open && setChosen(null)}
        title={t("certificates.remove")}
        description={t("certificates.removeDescription", { name: chosen })}
        onConfirm={() => chosen && withdraw.mutate(chosen)}
        isLoading={withdraw.isPending}
        testId="certificate-remove"
      />
    </>
  );
}
