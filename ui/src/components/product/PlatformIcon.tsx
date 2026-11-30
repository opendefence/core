import android from "@/assets/platforms/android.svg";
import apple from "@/assets/platforms/apple.svg";
import linux from "@/assets/platforms/linux.svg";
import windows from "@/assets/platforms/windows.svg";
import type { Platform } from "./remoteComponentLoader";

const FILES: Record<Platform, string> = {
  windows,
  macos: apple,
  linux,
  android,
  ios: apple,
};

/** The mark of a platform, in the colour of the text. */
export function PlatformIcon({ platform }: { platform: Platform }) {
  return (
    // A file has one fixed colour, so it is a mask on the text colour
    <span
      aria-hidden="true"
      className="size-4 shrink-0 bg-current"
      style={{ mask: `url("${FILES[platform]}") center / contain no-repeat` }}
    />
  );
}
