"use client";

import { useState, useEffect } from "react";
import { BookOpen } from "lucide-react";
import { useUserType } from "@/hooks/auth/useUserType";
import { useGuidePreferences } from "@/hooks/useGuidePreferences";
import { Guide } from "@/components/guides/Guide";
import { useIsMobile } from "@/hooks/use-mobile";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import { useDeployment } from "@/api/health";
import { getActiveThemeName } from "@/config/asset-loader";

const hashString = (str: string): string => {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    const char = str.charCodeAt(i);
    hash = (hash << 5) - hash + char;
    hash = hash & hash;
  }
  return Math.abs(hash).toString(36).padStart(8, "0").slice(0, 8);
};

interface OnboardingStep {
  id: string;
  title: string;
  description: string;
  image: string;
  mobileImage?: string;
  roles: ("user" | "superadmin")[];
}

const ONBOARDING_STEPS: OnboardingStep[] = [
  {
    id: "welcome",
    title: "onboarding.steps.welcome.title",
    description: "onboarding.steps.welcome.description",
    image: "/Onboarding/ON_BOARDING_WELCOME.png",
    mobileImage: "/Onboarding/mobile/ON_BOARDING_WELCOME.png",
    roles: ["user", "superadmin"],
  },
  {
    id: "products",
    title: "onboarding.steps.products.title",
    description: "onboarding.steps.products.description",
    image: "/Onboarding/ON_BOARDING_LAUNCH.png",
    mobileImage: "/Onboarding/mobile/ON_BOARDING_LAUNCH.png",
    roles: ["user", "superadmin"],
  },
  {
    id: "users",
    title: "onboarding.steps.users.title",
    description: "onboarding.steps.users.description",
    image: "/Onboarding/ON_BOARDING_USER_MANAGEMENT.png",
    mobileImage: "/Onboarding/mobile/ON_BOARDING_USER_MANAGEMENT.png",
    roles: ["superadmin"],
  },
  {
    id: "invite",
    title: "onboarding.steps.invite.title",
    description: "onboarding.steps.invite.description",
    image: "/Onboarding/ON_BOARDING_INVITE_OTHERS.png",
    mobileImage: "/Onboarding/mobile/ON_BOARDING_INVITE_OTHERS.png",
    roles: ["superadmin"],
  },
  {
    id: "health",
    title: "onboarding.steps.health.title",
    description: "onboarding.steps.health.description",
    image: "/Onboarding/ON_BOARDING_SYSTEM_STATUS.png",
    mobileImage: "/Onboarding/mobile/ON_BOARDING_SYSTEM_STATUS.png",
    roles: ["user", "superadmin"],
  },
  {
    id: "instructions",
    title: "onboarding.steps.instructions.title",
    description: "onboarding.steps.instructions.description",
    image: "/Onboarding/ON_BOARDING_DOCS.png",
    mobileImage: "/Onboarding/mobile/ON_BOARDING_DOCS.png",
    roles: ["user", "superadmin"],
  },
];

const getOnboardingImage = (
  step: OnboardingStep,
  isMobile: boolean,
): string => {
  const themeName = getActiveThemeName();
  const imagePath =
    isMobile && step.mobileImage ? step.mobileImage : step.image;

  if (themeName) {
    const themeImagePath = `/themes/${themeName}/assets${imagePath}`;
    return themeImagePath;
  }

  return imagePath;
};

export function OnboardingGuide() {
  const [open, setOpen] = useState(false);
  const [currentStep, setCurrentStep] = useState(0);
  const [completed, setCompleted] = useState<string[]>([]);
  const [showCompletion, setShowCompletion] = useState(false);
  const [canReview, setCanReview] = useState(false);
  const [reviewMode, setReviewMode] = useState(false);
  const isMobile = useIsMobile();
  const { userType, callsign } = useUserType();
  const { autoOpen } = useGuidePreferences();
  const { t } = useTranslation();
  const { deployment } = useDeployment();

  const relevantSteps = ONBOARDING_STEPS.filter((step) =>
    step.roles.includes(userType as "user" | "superadmin"),
  );

  useEffect(() => {
    if (!callsign || !userType || !deployment) return;

    const deploymentHash = hashString(deployment);
    const storageKey = `${deploymentHash}-onboarding-${callsign}-${userType}`;
    const roleChangeKey = `${deploymentHash}-onboarding-role-${callsign}`;
    const seenOnboarding = localStorage.getItem(storageKey);
    const lastRole = localStorage.getItem(roleChangeKey);

    const completedSteps = localStorage.getItem(
      `${deploymentHash}-onboarding-steps-${callsign}-${userType}`,
    );

    const adminOnboardingSeen = localStorage.getItem(
      `${deploymentHash}-onboarding-${callsign}-admin`,
    );

    if (
      lastRole &&
      lastRole !== userType &&
      userType === "superadmin" &&
      !adminOnboardingSeen
    ) {
      const adminSteps = ONBOARDING_STEPS.filter((step) =>
        step.roles.includes("superadmin"),
      );
      const newAdminSteps = adminSteps.map((step) => step.id);
      setCompleted(
        newAdminSteps.filter((id) => !["users", "invite"].includes(id)),
      );
      setCurrentStep(adminSteps.findIndex((step) => step.id === "users"));
      // The help button still opens this; only the uninvited appearance stops.
      if (autoOpen) {
        setOpen(true);
        localStorage.setItem(roleChangeKey, userType);
      }
      return;
    }

    if (!seenOnboarding && lastRole !== userType && autoOpen) {
      setOpen(true);
      localStorage.setItem(roleChangeKey, userType);
    }

    if (completedSteps) {
      const parsedCompleted = JSON.parse(completedSteps) as string[];
      setCompleted(parsedCompleted);

      // Restore progress: find the first incomplete step
      if (parsedCompleted.length > 0 && !seenOnboarding) {
        const stepsForRole = ONBOARDING_STEPS.filter((step) =>
          step.roles.includes(userType as "user" | "superadmin"),
        );
        const firstIncompleteIndex = stepsForRole.findIndex(
          (step) => !parsedCompleted.includes(step.id),
        );
        if (firstIncompleteIndex !== -1) {
          setCurrentStep(firstIncompleteIndex);
        } else {
          // All steps completed, go to last step
          setCurrentStep(stepsForRole.length - 1);
        }
        setCanReview(true);
      }
    }
  }, [callsign, userType, deployment, autoOpen]);

  const handleNext = () => {
    if (currentStep < relevantSteps.length - 1) {
      setCurrentStep(currentStep + 1);
    }
  };

  const handlePrev = () => {
    if (currentStep > 0) {
      setCurrentStep(currentStep - 1);
    }
  };

  const handleReviewClick = () => {
    setReviewMode(true);
    setCurrentStep(0);
    setOpen(true);
  };

  const handleOpenChange = (newOpen: boolean) => {
    setOpen(newOpen);
    if (!newOpen && reviewMode) {
      setReviewMode(false);
    } else if (!newOpen && !reviewMode && !showCompletion) {
      if (callsign && userType && deployment) {
        const deploymentHash = hashString(deployment);
        const newCompleted = [...completed];
        const step = relevantSteps[currentStep];
        if (!newCompleted.includes(step.id)) {
          newCompleted.push(step.id);
        }
        localStorage.setItem(
          `${deploymentHash}-onboarding-steps-${callsign}-${userType}`,
          JSON.stringify(newCompleted),
        );
        setCompleted(newCompleted);
      }
      setCanReview(true);
      toast.success(t("onboarding.progressSaved") || "Progress saved", {
        duration: 2000,
      });
    }
  };

  const handleComplete = () => {
    const step = relevantSteps[currentStep];
    if (!completed.includes(step.id)) {
      const newCompleted = [...completed, step.id];
      setCompleted(newCompleted);
      if (callsign && userType && deployment) {
        const deploymentHash = hashString(deployment);
        localStorage.setItem(
          `${deploymentHash}-onboarding-steps-${callsign}-${userType}`,
          JSON.stringify(newCompleted),
        );
      }
    }

    if (currentStep === relevantSteps.length - 1) {
      if (callsign && userType && deployment) {
        const deploymentHash = hashString(deployment);
        localStorage.setItem(
          `${deploymentHash}-onboarding-${callsign}-${userType}`,
          "true",
        );
      }
      setOpen(false);
      setShowCompletion(false);
      setCanReview(true);
      setReviewMode(false);
      toast.success(t("onboarding.completion"), { duration: 3000 });
    } else {
      handleNext();
    }
  };

  if (relevantSteps.length === 0) return null;

  const deploymentHash = hashString(deployment);
  const hasSeenOnboarding =
    localStorage.getItem(`${deploymentHash}-onboarding-${callsign}-user`) ||
    localStorage.getItem(`${deploymentHash}-onboarding-${callsign}-admin`);

  // With auto-opening off this button is the only way in, so it always shows.
  if ((canReview || hasSeenOnboarding || !autoOpen) && !open && !reviewMode) {
    return (
      <button
        onClick={handleReviewClick}
        className="fixed bottom-6 right-6 p-3 rounded-full bg-primary-light hover:bg-primary-light/90 shadow-lg transition-all z-40 hover:scale-110 focus:outline-none focus:ring-0"
        title={t("onboarding.review") || "Review onboarding"}
        aria-label={t("onboarding.review")}
      >
        <BookOpen className="w-5 h-5" />
      </button>
    );
  }

  return (
    <Guide
      title={t("onboarding.title") || "Onboarding Guide"}
      steps={relevantSteps.map((step) => ({
        id: step.id,
        title: t(step.title),
        text: t(step.description),
        image: getOnboardingImage(step, isMobile),
      }))}
      autoOpens
      index={currentStep}
      onBack={handlePrev}
      onNext={handleComplete}
      open={open}
      onOpenChange={handleOpenChange}
    />
  );
}
