import { useEffect, useState, useMemo } from "react";
import {
  getBrowserInfo,
  getBrowserDownloadLinks,
} from "@/lib/browserDetection";
import { getOperatingSystem } from "@/lib/platformUtils";
import { useInstance } from "@/api/health";
import { getTheme } from "@/config/themes";
import { useIsMobile } from "@/hooks/use-mobile";
import { MobileGuard } from "./browser-guard/MobileGuard";
import { DesktopGuard } from "./browser-guard/DesktopGuard";

export function BrowserGuard({ children }: { children: React.ReactNode }) {
  const { instance } = useInstance();
  const theme = getTheme();
  const isMobile = useIsMobile();

  const [browserInfo, setBrowserInfo] = useState(getBrowserInfo());
  const [os, setOs] = useState(getOperatingSystem());
  const [showConfirmationDrawer, setShowConfirmationDrawer] = useState(false);

  // Initialize state immediately from session storage to avoid blinking
  const [userAcceptedRisk, setUserAcceptedRisk] = useState(() => {
    try {
      for (let i = 0; i < sessionStorage.length; i++) {
        const key = sessionStorage.key(i);
        if (
          key?.startsWith("browser-risk-accepted-") &&
          sessionStorage.getItem(key) === "true"
        ) {
          return true;
        }
      }
    } catch (e) {
      console.error("Failed to access sessionStorage", e);
    }
    return false;
  });

  useEffect(() => {
    const info = getBrowserInfo();
    setBrowserInfo(info);

    const detectedOs = getOperatingSystem();
    setOs(detectedOs);

    // Re-check specifically for this instance once it's loaded
    if (instance) {
      const sessionKey = `browser-risk-accepted-${instance}`;
      if (sessionStorage.getItem(sessionKey) === "true") {
        setUserAcceptedRisk(true);
      }
    }
  }, [instance]);

  const downloadLinks = useMemo(() => getBrowserDownloadLinks(os), [os]);

  if (browserInfo.isSupported || userAcceptedRisk) {
    return <>{children}</>;
  }

  const handleContinueClick = () => {
    setShowConfirmationDrawer(true);
  };

  const handleConfirmRisk = () => {
    const sessionKey = `browser-risk-accepted-${instance}`;
    sessionStorage.setItem(sessionKey, "true");
    setUserAcceptedRisk(true);
    setShowConfirmationDrawer(false);
  };

  const handleCancelRisk = () => {
    setShowConfirmationDrawer(false);
  };

  if (isMobile) {
    return (
      <MobileGuard
        instance={instance}
        logoUrl={theme.assets?.logoUrl}
        browserInfo={browserInfo}
        os={os}
        downloadLinks={downloadLinks}
        showConfirmationDrawer={showConfirmationDrawer}
        setShowConfirmationDrawer={setShowConfirmationDrawer}
        handleContinueClick={handleContinueClick}
        handleConfirmRisk={handleConfirmRisk}
        handleCancelRisk={handleCancelRisk}
      />
    );
  }

  return (
    <DesktopGuard
      instance={instance}
      logoUrl={theme.assets?.logoUrl}
      browserInfo={browserInfo}
      os={os}
      downloadLinks={downloadLinks}
    />
  );
}
