"use client";

import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useProducts } from "@/api/integrations";
import { useTranslation } from "react-i18next";
import { useLanguage } from "@/hooks/useLanguage";
import {
  ProductLoading,
  ProductError,
} from "@/components/product/ProductLoadingStates";
import { ArrowLeft } from "lucide-react";
import { MarkdownRenderer } from "@/components/product/MarkdownRenderer";
import { loadRemoteComponent } from "@/components/product/remoteComponentLoader";
import { RemoteBoundary } from "@/components/product/RemoteBoundary";
import { RemoteComponentFallback } from "@/components/product/RemoteComponentFallback";
import { useUserType } from "@/hooks/auth/useUserType";
import { useGuidePreferences } from "@/hooks/useGuidePreferences";

export const Route = createFileRoute("/product/$shortname/$")({
  component: ProductPage,
  // Each product starts with its own state
  remountDeps: ({ params }) => params.shortname,
});

function ProductPage() {
  const { t } = useTranslation();
  const { shortname } = Route.useParams();
  const navigate = useNavigate();
  const [markdownContent, setMarkdownContent] = useState("");
  const [markdownLoading, setMarkdownLoading] = useState(false);
  const { currentLanguage } = useLanguage();
  const { callsign } = useUserType();
  const { autoOpen, disableAutoOpen } = useGuidePreferences();

  const {
    data: products = [],
    isLoading: productsLoading,
    error: productsError,
  } = useProducts(currentLanguage);

  const product = products.find((p) => p.name === shortname);
  const entry =
    product?.component?.type === "component" ? product.component.ref : null;

  // A retry is a new attempt, so a failed load is never served again
  const [attempt, setAttempt] = useState(0);
  const remote = useQuery({
    queryKey: ["remote", shortname, entry, attempt],
    queryFn: () => loadRemoteComponent(shortname, entry ?? "", attempt > 0),
    enabled: entry !== null,
    retry: false,
    staleTime: Infinity,
    gcTime: Infinity,
  });

  useEffect(() => {
    if (productsLoading) {
      return;
    }

    if (!productsLoading && !product) {
      navigate({ to: "/" });
      return;
    }

    if (product?.component?.type === "markdown") {
      setMarkdownLoading(true);
      fetch(product.component.ref)
        .then((res) => res.text())
        .then((text) => {
          setMarkdownContent(text);
          setMarkdownLoading(false);
        })
        .catch((err) => {
          console.error("Failed to load markdown:", err);
          setMarkdownLoading(false);
        });
    }
  }, [product, navigate, productsLoading, products]);

  if (productsLoading) {
    return <ProductLoading message={t("product.loadingProducts")} />;
  }

  if (productsError) {
    return <ProductError onGoHome={() => navigate({ to: "/" })} />;
  }

  if (!product) {
    return <ProductLoading message={t("product.notFoundRedirect")} />;
  }

  const Remote = remote.data;
  const fallback = (
    <RemoteComponentFallback
      shortname={shortname}
      onRetry={() => setAttempt((current) => current + 1)}
    />
  );

  return (
    <div
      data-testid="product-page"
      data-product-shortname={shortname}
      data-product-component-type={product.component?.type ?? ""}
    >
      {remote.isError ? (
        fallback
      ) : Remote ? (
        <RemoteBoundary key={attempt} fallback={fallback}>
          <Remote
            meta={{
              theme: import.meta.env.VITE_THEME,
              callsign: callsign,
              autoOpenGuides: autoOpen,
              onDisableGuides: disableAutoOpen,
            }}
            shortname={shortname}
            onNavigate={navigate}
          />
        </RemoteBoundary>
      ) : entry !== null ? (
        <div
          data-testid="product-remote-loading"
          className="text-center space-y-4 py-12 text-2xl font-bold text-foreground"
        >
          {t("product.loadingRemote")}
        </div>
      ) : product.component?.type === "markdown" ? (
        <div>
          <button
            onClick={() => navigate({ to: "/" })}
            className="inline-flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground transition-colors mb-4"
          >
            <ArrowLeft className="w-4 h-4" />
            {t("common.home")}
          </button>
          <h1 className="text-2xl font-bold mb-6">{product.title}</h1>
          <div className="max-w-4xl">
            <MarkdownRenderer
              content={markdownContent}
              isLoading={markdownLoading}
              fallbackTitle={product.title}
              fallbackDescription={product.description}
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
