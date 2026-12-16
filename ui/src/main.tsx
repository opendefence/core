import React from "react";
import ReactDOM from "react-dom/client";
import App from "./app";
import "./index.css";
import { Toaster } from "sonner";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@/config/i18n";
import { I18nextProvider } from "react-i18next";
import i18n from "@/config/i18n";
import {
  loadCompleteTheme,
  applyThemeVariables,
  getActiveThemeName,
} from "@/config/asset-loader";
import { setRuntimeLocalization } from "@/config/localization";
import { BrowserGuard } from "@/components/BrowserGuard";
import { applyGuidePreferenceFromUrl } from "@/hooks/useGuidePreferences";

const initializeApp = async () => {
  // Before anything renders, and on every origin: the invite link carries the
  // choice from the base domain to the mtls host, which is a separate origin with its own localStorage.
  applyGuidePreferenceFromUrl();

  const themeName = getActiveThemeName();
  const theme = await loadCompleteTheme(themeName);

  applyThemeVariables(theme.variables);

  // Apply theme localization overrides
  const currentLang = localStorage.getItem("language") || "en";
  const themeLocalization = theme.localization?.[currentLang];
  if (themeLocalization) {
    setRuntimeLocalization(themeLocalization);
  }

  const favicon = document.querySelector('link[rel="icon"]') as HTMLLinkElement;
  const faviconUrl =
    theme.assets?.faviconUrl || `${theme.metadata.favicon_url || "/icon.svg"}`;
  if (favicon) {
    favicon.href = faviconUrl;
  }

  // Manifest is now served statically via Vite plugin
  const manifestLink = document.createElement("link");
  manifestLink.rel = "manifest";
  manifestLink.href = "/manifest.json";
  document.head.appendChild(manifestLink);

  const queryClient = new QueryClient();

  ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
    <React.StrictMode>
      <I18nextProvider i18n={i18n}>
        <QueryClientProvider client={queryClient}>
          <BrowserGuard>
            <App />
            <Toaster position="top-center" richColors />
          </BrowserGuard>
        </QueryClientProvider>
      </I18nextProvider>
    </React.StrictMode>,
  );
};

// A start failure shows its message, not a blank page
const showStartError = (error: unknown) => {
  console.error("Failed to initialize app:", error);
  ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
    <div role="alert" className="mx-auto max-w-md space-y-2 p-8 text-center">
      <h1 className="text-2xl font-bold">{i18n.t("error.default.title")}</h1>
      <p>{i18n.t("error.default.description")}</p>
      <p className="font-mono text-sm text-muted-foreground">{String(error)}</p>
    </div>,
  );
};

// Ensure DOM is ready before initializing
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => {
    initializeApp().catch(showStartError);
  });
} else {
  initializeApp().catch(showStartError);
}
