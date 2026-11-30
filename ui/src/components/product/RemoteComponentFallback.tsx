import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";

interface RemoteComponentFallbackProps {
  shortname: string;
  onRetry: () => void;
}

export function RemoteComponentFallback({
  shortname,
  onRetry,
}: RemoteComponentFallbackProps) {
  const { t } = useTranslation();
  return (
    <div
      data-testid="remote-component-fallback"
      data-remote-shortname={shortname}
      className="mt-4 space-y-4 rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-destructive"
    >
      <p>{t("product.remoteUnavailable", { shortname })}</p>
      <Button
        data-testid="remote-component-retry"
        variant="outline"
        onClick={onRetry}
      >
        {t("product.retry")}
      </Button>
    </div>
  );
}
