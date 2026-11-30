import type React from "react";
import {
  loadRemote,
  registerRemotes,
} from "@module-federation/enhanced/runtime";

export interface RemoteComponentProps {
  data?: unknown;
  shortname?: string;
  onNavigate?: (options: { to: string }) => void;
  [key: string]: unknown;
}

/** Rejects when the entry does not load or has no page. */
export async function loadRemoteComponent(
  shortname: string,
  entry: string,
  retry: boolean,
): Promise<React.ComponentType<RemoteComponentProps>> {
  const remoteName = `${shortname}-integration`;
  // A retry replaces the registration that failed
  registerRemotes([{ name: remoteName, type: "module", entry }], {
    force: retry,
  });
  const module = await loadRemote<{
    default?: React.ComponentType<RemoteComponentProps>;
  }>(`${remoteName}/remote-ui`);
  if (!module?.default) {
    throw new Error(`Remote ${remoteName} has no page`);
  }
  return module.default;
}
