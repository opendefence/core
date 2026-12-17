import type { ComponentType } from "react";

/** What the host gives a remote. Constant while the remote is mounted. */
export interface Host {
  locale: string;
  /** The base domain of the instance, without the `app.` label. */
  domain: string;
  /** The path of the remote's page, as in `/integration/<name>`. A router in the remote uses it as its base. */
  basePath: string;
  /** The caller, for display only. The backend of the remote decides what a role allows. */
  user: { callsign: string; roles: string[] };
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

export type RemoteUi = ComponentType<{ host: Host }>;

/** What the `./remote-ui` module of a remote exports. */
export interface RemoteModule {
  default?: RemoteUi;
  guides?: (host: Host) => RemoteGuide[] | Promise<RemoteGuide[]>;
}
