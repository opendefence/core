import type { ComponentType } from "react";
import {
  loadRemote,
  registerRemotes,
} from "@module-federation/enhanced/runtime";

/** What the host gives a remote. Constant while the remote is mounted. */
export interface Host {
  locale: string;
  guides: { open: (id: string) => void };
}

export type Platform = "windows" | "macos" | "linux" | "android" | "ios";

export interface RemoteGuideStep {
  id: string;
  title: string;
  text: string;
  image?: string;
  /** The step shows only on these platforms. With no value it shows on each platform. */
  platforms?: Platform[];
  content?: ComponentType<{ host: Host }>;
}

/** The host opens the first onboarding guide one time. The remote opens each other guide. */
export interface RemoteGuide {
  id: string;
  kind: "onboarding" | "feature";
  title: string;
  steps: RemoteGuideStep[];
}

type RemoteUi = ComponentType<{ host: Host }>;

interface RemoteModule {
  default?: RemoteUi;
  guides?: (host: Host) => RemoteGuide[] | Promise<RemoteGuide[]>;
}

/** Rejects when the entry does not load or has no page. */
export async function loadRemoteComponent(
  shortname: string,
  entry: string,
  host: Host,
  retry: boolean,
): Promise<{ Page: RemoteUi; guides: RemoteGuide[] }> {
  const remoteName = `${shortname}-integration`;
  // A retry replaces the registration that failed
  registerRemotes([{ name: remoteName, type: "module", entry }], {
    force: retry,
  });
  const module = await loadRemote<RemoteModule>(`${remoteName}/remote-ui`);
  if (!module?.default) {
    throw new Error(`Remote ${remoteName} has no page`);
  }
  return {
    Page: module.default,
    guides: (await module.guides?.(host)) ?? [],
  };
}
