import {
  loadRemote,
  registerRemotes,
} from "@module-federation/enhanced/runtime";
import type {
  Host,
  RemoteGuide,
  RemoteModule,
  RemoteUi,
} from "./remoteContract";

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
