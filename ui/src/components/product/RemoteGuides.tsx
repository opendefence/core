import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Guide } from "@/components/guides/Guide";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useUserType } from "@/hooks/auth/useUserType";
import { useGuidePreferences } from "@/hooks/useGuidePreferences";
import { getOperatingSystem } from "@/lib/platformUtils";
import { PlatformIcon } from "./PlatformIcon";
import type { Host, Platform, RemoteGuide } from "./remoteComponentLoader";

// The text key of each platform, in the order of the list
const PLATFORMS: Record<Platform, string> = {
  windows: "Windows",
  macos: "MacOS",
  linux: "Linux",
  android: "Android",
  ios: "iOS",
};
const PLATFORM_KEY = "od.guide.platform";

interface OpenGuideProps {
  guide: RemoteGuide;
  storageKey: string;
  shortname: string;
  host: Host;
  onClose: () => void;
}

/** One open guide. It starts at the step where the user left it. */
function OpenGuide({
  guide,
  storageKey,
  shortname,
  host,
  onClose,
}: OpenGuideProps) {
  const { t } = useTranslation();
  // No step names a platform: no list
  const offered = (Object.keys(PLATFORMS) as Platform[]).filter((item) =>
    guide.steps.some((step) => step.platforms?.includes(item)),
  );
  const [platform, setPlatform] = useState(() => {
    const wanted =
      localStorage.getItem(PLATFORM_KEY) ?? getOperatingSystem().toLowerCase();
    return offered.find((item) => item === wanted) ?? offered[0];
  });
  const steps = guide.steps.filter(
    (step) =>
      !step.platforms || (platform && step.platforms.includes(platform)),
  );

  const last = steps.length - 1;
  const [index, setIndex] = useState(() =>
    Math.min(Number(localStorage.getItem(storageKey)) || 0, last),
  );
  const move = (next: number) => {
    localStorage.setItem(storageKey, String(next));
    setIndex(next);
  };

  return (
    <Guide
      title={guide.title}
      steps={steps.map(({ content: Content, ...step }) => ({
        ...step,
        // The CSS of the remote is below this attribute
        content: Content && (
          <div data-integration={shortname}>
            <Content host={host} />
          </div>
        ),
      }))}
      autoOpens={guide.kind === "onboarding"}
      action={
        platform && (
          <Select
            value={platform}
            onValueChange={(next: Platform) => {
              localStorage.setItem(PLATFORM_KEY, next);
              setPlatform(next);
              move(0);
            }}
          >
            <SelectTrigger
              className="w-full"
              data-testid="guide-platform"
              data-vaul-no-drag
              aria-label={t("mtlsInstall.choosePlatform")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {offered.map((item) => (
                <SelectItem key={item} value={item}>
                  <PlatformIcon platform={item} />
                  {t(`mtlsInstall.os.${PLATFORMS[item]}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )
      }
      index={index}
      onBack={() => move(index - 1)}
      onNext={() => {
        if (index < last) {
          move(index + 1);
        } else {
          move(0);
          onClose();
        }
      }}
      open
      onOpenChange={(open) => !open && onClose()}
    />
  );
}

interface RemoteGuidesProps {
  shortname: string;
  host: Host;
  guides: RemoteGuide[];
  /** The id of the open guide. */
  open: string | null;
  onOpenChange: (id: string | null) => void;
}

/** Shows the guides of a remote, and opens its onboarding guide one time. */
export function RemoteGuides({
  shortname,
  host,
  guides,
  open,
  onOpenChange,
}: RemoteGuidesProps) {
  const { callsign } = useUserType();
  const { autoOpen } = useGuidePreferences();
  const prefix = `od.guide.${shortname}.${callsign}.`;

  useEffect(() => {
    const onboarding = guides.find((guide) => guide.kind === "onboarding");
    if (!onboarding || !autoOpen || !callsign) return;
    // A stored step means that the guide opened before
    if (localStorage.getItem(prefix + onboarding.id) !== null) return;
    localStorage.setItem(prefix + onboarding.id, "0");
    onOpenChange(onboarding.id);
  }, [guides, autoOpen, callsign, prefix, onOpenChange]);

  const guide = guides.find((item) => item.id === open);
  if (!guide || !callsign) return null;
  return (
    <OpenGuide
      key={guide.id}
      guide={guide}
      storageKey={prefix + guide.id}
      shortname={shortname}
      host={host}
      onClose={() => onOpenChange(null)}
    />
  );
}
