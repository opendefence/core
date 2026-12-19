import type React from "react";
import { Zap } from "lucide-react";

export function getIntegrationIcon(shortname: string): React.ReactNode {
  const iconMap: Record<string, React.ReactNode> = {
    tak: <Zap className="w-6 h-6" />,
    taktak: <Zap className="w-6 h-6" />,
    default: <Zap className="w-6 h-6" />,
  };
  return iconMap[shortname.toLowerCase()] || iconMap.default;
}

/**
 * Integrations are inconsistent about prefixing their title with their own name
 * (e.g. "TAK: Team Awareness Kit" vs plain "MediaMTX"). Strip the prefix when
 * it matches the shortname so every card shows a bare integration name.
 */
export function getCleanIntegrationTitle(
  title: string,
  shortname: string,
): string {
  const prefix = `${shortname.toLowerCase()}:`;
  if (title.toLowerCase().startsWith(prefix)) {
    return title.slice(prefix.length).trimStart();
  }
  return title;
}
