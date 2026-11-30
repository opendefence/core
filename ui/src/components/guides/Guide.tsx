import { useEffect, useState, type ReactNode } from "react";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerTitle,
} from "@/components/ui/drawer";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { ChevronRight, ChevronLeft, ImageOff } from "lucide-react";
import { DisableGuidesButton } from "@/components/guides/DisableGuidesButton";
import { useIsMobile } from "@/hooks/use-mobile";
import { useTranslation } from "react-i18next";
import { cn } from "cn";

export interface GuideStep {
  id: string;
  title: string;
  text: string;
  image?: string;
  content?: ReactNode;
}

interface GuideProps {
  title: string;
  steps: GuideStep[];
  /** The guide opens by itself, so its first step offers to turn that off. */
  autoOpens?: boolean;
  /** Shown next to the step count. */
  action?: ReactNode;
  index: number;
  onBack: () => void;
  /** Also called on the last step, where the button reads "finish". */
  onNext: () => void;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

// Images that loaded one time. A failed load is not kept, so the next mount tries again.
const loaded = new Set<string>();
const preloaded = new Set<string>();

const preloadImage = (src: string) => {
  if (preloaded.has(src)) return;
  preloaded.add(src);
  const img = new Image();
  img.onload = () => loaded.add(src);
  img.src = src;
};

const IMAGE_RETRIES = 2;
const IMAGE_RETRY_MS = 1000;

interface StepImageProps {
  src: string;
  alt: string;
  onEnlarge: () => void;
}

/** The image of one step. Give it the address as key, so each step starts in its own state. */
function StepImage({ src, alt, onEnlarge }: StepImageProps) {
  const { t } = useTranslation();
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<"loading" | "ready" | "error">(() =>
    loaded.has(src) ? "ready" : "loading",
  );
  const ready = status === "ready";

  return (
    <div
      className={cn(
        "relative rounded-lg overflow-hidden border border-border aspect-video w-full shadow-md outline-none focus:outline-none",
        ready && "cursor-pointer group",
      )}
      onClick={() => ready && onEnlarge()}
      tabIndex={-1}
    >
      {status === "error" ? (
        <div className="w-full h-full flex flex-col items-center justify-center bg-muted/50 text-muted-foreground gap-3">
          <ImageOff className="w-12 h-12" />
          <span className="text-sm font-medium">
            {t("onboarding.imageMissing") || "Image not available"}
          </span>
        </div>
      ) : (
        <>
          {/* A new key is a new request */}
          <img
            key={attempt}
            src={src}
            alt={alt}
            className="w-full h-full object-contain [image-rendering:-webkit-optimize-contrast]"
            onLoad={() => {
              loaded.add(src);
              setStatus("ready");
            }}
            onError={() => {
              if (attempt < IMAGE_RETRIES) {
                setTimeout(() => setAttempt(attempt + 1), IMAGE_RETRY_MS);
              } else {
                setStatus("error");
              }
            }}
          />
          {ready ? (
            <div className="absolute inset-0 bg-black/0 flex items-center justify-center group-hover:bg-black/10">
              <span className="text-white text-sm font-medium opacity-0 bg-black/50 px-3 py-1 rounded-full group-hover:opacity-100">
                {t("onboarding.clickToEnlarge") || "Click to enlarge"}
              </span>
            </div>
          ) : (
            <div className="absolute inset-0 flex items-center justify-center bg-muted">
              <div className="w-8 h-8 border-2 border-primary-light border-t-transparent rounded-full animate-spin" />
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** The frame of a guide: a dialog, or a drawer on a narrow screen. The caller keeps the progress. */
export function Guide({
  title,
  steps,
  autoOpens,
  action,
  index,
  onBack,
  onNext,
  open,
  onOpenChange,
}: GuideProps) {
  const isMobile = useIsMobile();
  const { t } = useTranslation();
  const [enlarged, setEnlarged] = useState(false);

  useEffect(() => {
    for (const step of steps) {
      if (step.image) preloadImage(step.image);
    }
  }, [steps]);

  const step = steps[index];
  if (!step) return null;

  const change = (next: boolean) => {
    onOpenChange(next);
    // Prevent any click events from propagating when closing
    if (!next) {
      setTimeout(() => {
        document.body.style.pointerEvents = "";
      }, 100);
    }
  };

  const content = (
    <>
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="flex flex-col gap-4">
          <div className="space-y-1 md:pr-8">
            <h2 className="text-xl font-bold">{step.title}</h2>
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs text-muted-foreground">
                {t("onboarding.step")} {index + 1} {t("onboarding.of")}{" "}
                {steps.length}
              </p>
              {action}
            </div>
          </div>

          {step.image && (
            <StepImage
              key={step.image}
              src={step.image}
              alt={step.title}
              onEnlarge={() => setEnlarged(true)}
            />
          )}
          <p className="text-xs text-muted-foreground leading-relaxed">
            {step.text}
          </p>
          {step.content}
        </div>
      </div>

      <div className="h-1 shrink-0 bg-primary-light/20">
        <div
          className="h-full bg-primary-light"
          style={{ width: `${((index + 1) / steps.length) * 100}%` }}
        />
      </div>

      <div className="flex shrink-0 flex-col gap-2 p-4">
        <div className="flex gap-3">
          <Button
            variant="outline"
            onClick={onBack}
            disabled={index === 0}
            className="flex-1 h-12 bg-transparent focus:outline-none focus:ring-0 focus-visible:ring-0"
            tabIndex={-1}
            onPointerDown={(e) => e.stopPropagation()}
          >
            <ChevronLeft className="w-4 h-4 mr-2" />
            {t("onboarding.back") || "Back"}
          </Button>

          <Button
            onClick={onNext}
            variant={"outline"}
            className="flex-1 h-12 bg-primary-light hover:bg-primary-light/90 text-primary-light-foreground focus:outline-none focus:ring-0 focus-visible:ring-0"
            tabIndex={-1}
            onPointerDown={(e) => e.stopPropagation()}
          >
            {index === steps.length - 1
              ? t("onboarding.finish")
              : t("onboarding.next")}
            <ChevronRight className="w-4 h-4 ml-2" />
          </Button>
        </div>
        {autoOpens && index === 0 && (
          <DisableGuidesButton onDismiss={() => change(false)} />
        )}
      </div>
    </>
  );

  const enlargedImage = step.image && (
    <Dialog open={enlarged} onOpenChange={setEnlarged}>
      <DialogContent
        className="max-w-none! w-[95vw]! h-[95vh]! p-0 bg-black/95 border-none shadow-none flex items-center justify-center"
        onClick={() => setEnlarged(false)}
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <DialogTitle className="sr-only">{step.title}</DialogTitle>
        <DialogDescription className="sr-only" />
        <img
          src={step.image}
          alt={step.title}
          className="w-auto h-auto max-w-[90vw] max-h-[90vh] object-contain rounded-lg shadow-2xl"
        />
      </DialogContent>
    </Dialog>
  );

  if (isMobile) {
    return (
      <>
        {enlargedImage}
        <Drawer open={open} onOpenChange={change}>
          <DrawerContent className="flex flex-col max-h-[95vh] bg-background border-t focus:outline-none focus-visible:outline-none">
            <DrawerTitle className="sr-only">{title}</DrawerTitle>
            <DrawerDescription className="sr-only" />
            {content}
          </DrawerContent>
        </Drawer>
      </>
    );
  }

  return (
    <>
      {enlargedImage}
      <Dialog open={open} onOpenChange={change}>
        <DialogContent className="flex flex-col gap-0 overflow-hidden p-0 max-h-[90vh] sm:max-w-2xl bg-background focus:outline-none focus-visible:outline-none">
          <DialogTitle className="sr-only">{title}</DialogTitle>
          <DialogDescription className="sr-only" />
          {content}
        </DialogContent>
      </Dialog>
    </>
  );
}
