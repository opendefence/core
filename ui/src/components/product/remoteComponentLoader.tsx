import type { ComponentType } from "react";
import {
  loadRemote,
  registerRemotes,
} from "@module-federation/enhanced/runtime";

/** What the host gives a remote. Constant while the remote is mounted. */
export interface Host {
  locale: string;
}

type RemoteUi = ComponentType<{ host: Host }>;

/** Rejects when the entry does not load or has no page. */
export async function loadRemoteComponent(
  shortname: string,
  entry: string,
  retry: boolean,
): Promise<RemoteUi> {
  const remoteName = `${shortname}-integration`;
  // A retry replaces the registration that failed
  registerRemotes([{ name: remoteName, type: "module", entry }], {
    force: retry,
  });
  const module = await loadRemote<{ default?: RemoteUi }>(
    `${remoteName}/remote-ui`,
  );
  if (!module?.default) {
    throw new Error(`Remote ${remoteName} has no page`);
  }
  return module.default;
}
