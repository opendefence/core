import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import {
  useUserCertificates,
  useWithdrawCertificate,
  type UserCertificate,
} from "@/api/userCertificates";
import { TypeConfirmationModal } from "@/components/ConfirmationModals";
import { RemovableList } from "@/components/manage-groups/RemovableList";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";

const DATE = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  year: "numeric",
});

/** The API also refuses the certificate that the caller is logged in with. */
function canWithdraw({ current, state }: UserCertificate): boolean {
  return !current && (state === "Issued" || state === "PendingApproval");
}

/** Whether the certificate is only history. */
function isOld({ state }: UserCertificate): boolean {
  return state === "Withdrawn" || state === "Expired";
}

/** How many certificates of the user are valid. */
export function CertificateCount({ userId }: { userId: string }) {
  const { t } = useTranslation();
  const { data } = useUserCertificates(userId);
  return (
    data &&
    t("certificates.valid", {
      count: data.filter(({ state }) => state === "Issued").length,
    })
  );
}

/** The certificates of one user, or of the caller when no user is given. */
export function CertificateList({ userId }: { userId?: string }) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<UserCertificate | null>(null);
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

  const note = ({ name, current, state, notAfter }: UserCertificate) =>
    [
      `(${name}),`,
      t(`certificates.states.${state}`),
      state === "Issued" &&
        notAfter &&
        t("certificates.until", { date: DATE.format(new Date(notAfter)) }),
      current && `(${t("certificates.current")})`,
    ]
      .filter(Boolean)
      .join(" ");

  const old = certificates.filter(isOld);
  const list = (shown: UserCertificate[], testid: string) => (
    <RemovableList
      entries={shown.map((certificate) => ({
        id: certificate.name,
        label: certificate.label,
        note: note(certificate),
        fixed: !canWithdraw(certificate),
      }))}
      empty={t("certificates.none")}
      removeLabel={t("certificates.remove")}
      onRemove={(name) =>
        setChosen(shown.find((entry) => entry.name === name) ?? null)
      }
      disabled={withdraw.isPending}
      testid={testid}
    />
  );

  return (
    <>
      {list(
        certificates.filter((certificate) => !isOld(certificate)),
        "certificates",
      )}
      {old.length > 0 && (
        <Collapsible>
          <CollapsibleTrigger
            className="flex items-center gap-2 py-2 text-sm text-muted-foreground [&[data-state=open]>svg]:rotate-180"
            data-testid="certificates-old-toggle"
          >
            <ChevronDown className="w-4 h-4" />
            {t("certificates.old")} ({old.length})
          </CollapsibleTrigger>
          <CollapsibleContent>
            {list(old, "certificates-old")}
          </CollapsibleContent>
        </Collapsible>
      )}
      <TypeConfirmationModal
        open={chosen !== null}
        onOpenChange={(open) => !open && setChosen(null)}
        title={t("certificates.remove")}
        description={t("certificates.removeDescription", {
          name: chosen && `${chosen.label} (${chosen.name})`,
        })}
        onConfirm={() => chosen && withdraw.mutate(chosen.name)}
        isLoading={withdraw.isPending}
        testId="certificate-remove"
      />
    </>
  );
}
