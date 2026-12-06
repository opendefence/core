import { useTranslation } from "react-i18next";
import { RotateCw, Unplug } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
} from "@/components/ui/empty";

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
    <Empty
      data-testid="remote-component-fallback"
      data-remote-shortname={shortname}
      className="mt-4 border"
    >
      <EmptyHeader>
        <EmptyMedia
          variant="icon"
          className="bg-destructive/10 text-destructive"
        >
          <Unplug />
        </EmptyMedia>
        <EmptyDescription>
          {t("product.remoteUnavailable", { shortname })}
        </EmptyDescription>
      </EmptyHeader>
      <Button
        data-testid="remote-component-retry"
        variant="outline"
        size="sm"
        onClick={onRetry}
      >
        <RotateCw />
        {t("product.retry")}
      </Button>
    </Empty>
  );
}
