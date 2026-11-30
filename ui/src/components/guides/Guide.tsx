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
  index: number;
  onBack: () => void;
  /** Also called on the last step, where the button reads "finish". */
  onNext: () => void;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

// Whether an image failed, for each image that has finished loading
const imageCache = new Map<string, { error: boolean }>();
const preloaded = new Set<string>();

const preloadImage = (src: string) => {
  if (preloaded.has(src)) return;
  preloaded.add(src);
  const img = new Image();
  img.onload = () => imageCache.set(src, { error: false });
  img.onerror = () => imageCache.set(src, { error: true });
  img.src = src;
};

interface StepImageProps {
  src: string;
  alt: string;
  onEnlarge: () => void;
}

/** The image of one step. Give it the address as key, so each step starts in its own state. */
function StepImage({ src, alt, onEnlarge }: StepImageProps) {
  const { t } = useTranslation();
  const [state, setState] = useState(() => imageCache.get(src));
  const loading = state === undefined;
  const error = state?.error ?? false;

  const finish = (failed: boolean) => {
    imageCache.set(src, { error: failed });
    setState({ error: failed });
  };

  return (
    <div
      className={cn(
        "relative rounded-lg overflow-hidden border border-border aspect-video w-full shadow-md outline-none focus:outline-none",
        !error && !loading && "cursor-pointer group",
      )}
      onClick={() => !error && !loading && onEnlarge()}
      tabIndex={-1}
    >
      {loading && (
        <div className="w-full h-full flex flex-col items-center justify-center bg-muted/30 text-muted-foreground">
          <div className="w-8 h-8 border-2 border-primary-light border-t-transparent rounded-full animate-spin" />
        </div>
      )}
      {error ? (
        <div className="w-full h-full flex flex-col items-center justify-center bg-muted/50 text-muted-foreground gap-3">
          <ImageOff className="w-12 h-12" />
          <span className="text-sm font-medium">
            {t("onboarding.imageMissing") || "Image not available"}
          </span>
        </div>
      ) : (
        <>
          <img
            src={src}
            alt={alt}
            loading="lazy"
            className={cn(
              "w-full h-full object-contain [image-rendering:-webkit-optimize-contrast]",
              loading && "hidden",
            )}
            onLoad={() => finish(false)}
            onError={() => finish(true)}
          />
          {!loading && (
            <div className="absolute inset-0 bg-black/0 flex items-center justify-center group-hover:bg-black/10">
              <span className="text-white text-sm font-medium opacity-0 bg-black/50 px-3 py-1 rounded-full group-hover:opacity-100">
                {t("onboarding.clickToEnlarge") || "Click to enlarge"}
              </span>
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
      <div className="flex-1 overflow-y-auto p-4 md:p-6 flex flex-col">
        <div className="flex flex-col gap-6">
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <h2 className="text-xl font-bold">{step.title}</h2>
            </div>
            <p className="text-xs text-muted-foreground">
              {t("onboarding.step")} {index + 1} {t("onboarding.of")}{" "}
              {steps.length}
            </p>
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

      <div className="border-t px-4 pt-4 pb-4 flex gap-3 bg-background">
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

      <div className="bg-primary-light/20 relative h-2 w-full overflow-hidden rounded-full mt-6 md:mt-0 ">
        <div
          className="bg-primary-light h-2"
          style={{ width: `${((index + 1) / steps.length) * 100}%` }}
        />
      </div>

      {index === 0 && (
        <DisableGuidesButton
          className="px-4 pt-3"
          onDismiss={() => change(false)}
        />
      )}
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
        <DialogTitle className="sr-only">{title}</DialogTitle>
        <DialogContent className="flex flex-col max-h-[90vh] w-full max-w-2xl bg-background focus:outline-none focus-visible:outline-none">
          <DialogTitle className="sr-only">{title}</DialogTitle>
          <DialogDescription className="sr-only" />
          {content}
        </DialogContent>
      </Dialog>
    </>
  );
}
