import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useInstance } from "@/api/health";
import { CompactHeader } from "@/components/CompactHeader";
import { WizardAction } from "@/components/mtls/WizardParts";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

// The API refuses other labels, and then the key is lost
const MAX_LENGTH = 64;
const MIN_LENGTH = 3; // Only so that people can tell the names apart
const PRINTABLE = /^(?: |[^\p{C}\p{Z}])*$/u;

interface Props {
  suggestion: string;
  onSubmit: (name: string) => void;
}

/** Asks for the name that the certificate gets in the lists. */
export function NameCertificateStep({ suggestion, onSubmit }: Props) {
  const { t } = useTranslation();
  const { instance } = useInstance();
  const [value, setValue] = useState(suggestion.slice(0, MAX_LENGTH));
  const name = value.trim();
  const error = !PRINTABLE.test(name)
    ? t("certificates.naming.invalid")
    : name.length < MIN_LENGTH
      ? t("certificates.naming.short", { min: MIN_LENGTH })
      : null;

  return (
    <div
      data-testid="name-certificate"
      className="flex min-h-dvh flex-col bg-background p-4 md:p-6"
    >
      <div className="mx-auto flex w-full max-w-md flex-1 flex-col gap-8 md:max-w-4xl">
        <CompactHeader instance={instance} />
        <form
          className="flex flex-1 flex-col gap-8 md:my-auto md:flex-none md:pb-10"
          onSubmit={(event) => {
            event.preventDefault();
            onSubmit(name);
          }}
        >
          <div className="flex flex-col gap-3">
            <h1 className="text-4xl font-bold leading-tight text-balance">
              {t("certificates.naming.title")}
            </h1>
            <p className="text-lg text-muted-foreground">
              {t("certificates.naming.description")}
            </p>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="certificate-name">
              {t("certificates.naming.label")}
            </Label>
            <Input
              id="certificate-name"
              data-testid="certificate-name-input"
              className="h-14 text-lg md:text-lg"
              placeholder={suggestion}
              value={value}
              onChange={(event) => setValue(event.target.value)}
              maxLength={MAX_LENGTH}
              autoComplete="off"
              data-1p-ignore // 1Password ignores autoComplete
              aria-invalid={error !== null}
              aria-describedby="certificate-name-error"
              autoFocus
            />
            <p
              id="certificate-name-error"
              role="alert"
              className="min-h-6 text-base text-destructive"
            >
              {error}
            </p>
          </div>
          <WizardAction
            type="submit"
            data-testid="certificate-name-submit"
            className="mt-auto md:mt-0 md:h-16 md:text-lg"
            disabled={error !== null}
          >
            {t("certificates.naming.continue")}
          </WizardAction>
        </form>
      </div>
    </div>
  );
}
