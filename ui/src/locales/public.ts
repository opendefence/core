import * as en from "./en.json";
import * as fi from "./fi.json";
import * as sv from "./sv.json";

// The sections that the public pages use. Each is named, so the bundler drops the rest.
export const resources = {
  en: {
    translation: {
      browserGuard: en.browserGuard,
      callsignSetup: en.callsignSetup,
      common: en.common,
      error: en.error,
      guides: en.guides,
      login: en.login,
      loginGuide: en.loginGuide,
      mtlsGuide: en.mtlsGuide,
      mtlsInstall: en.mtlsInstall,
      waitingRoom: en.waitingRoom,
    },
  },
  fi: {
    translation: {
      browserGuard: fi.browserGuard,
      callsignSetup: fi.callsignSetup,
      common: fi.common,
      error: fi.error,
      guides: fi.guides,
      login: fi.login,
      loginGuide: fi.loginGuide,
      mtlsGuide: fi.mtlsGuide,
      mtlsInstall: fi.mtlsInstall,
      waitingRoom: fi.waitingRoom,
    },
  },
  sv: {
    translation: {
      browserGuard: sv.browserGuard,
      callsignSetup: sv.callsignSetup,
      common: sv.common,
      error: sv.error,
      guides: sv.guides,
      login: sv.login,
      loginGuide: sv.loginGuide,
      mtlsGuide: sv.mtlsGuide,
      mtlsInstall: sv.mtlsInstall,
      waitingRoom: sv.waitingRoom,
    },
  },
};
