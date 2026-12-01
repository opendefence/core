"use client";

import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState, useEffect, useMemo } from "react";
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
import { useDeployment } from "@/api/health";
import { loadRemoteComponent } from "@/components/product/remoteComponentLoader";
import type { Host } from "@/components/product/remoteContract";
import { RemoteBoundary } from "@/components/product/RemoteBoundary";
import { RemoteComponentFallback } from "@/components/product/RemoteComponentFallback";
import { RemoteGuides } from "@/components/product/RemoteGuides";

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
  const [openGuide, setOpenGuide] = useState<string | null>(null);
  const { domain } = useDeployment();
  const host = useMemo<Host>(
    () => ({
      locale: currentLanguage,
      domain,
      basePath: `/product/${shortname}`,
      guides: { open: setOpenGuide },
    }),
    [currentLanguage, domain, shortname],
  );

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
    // The guides have texts, so each language is its own load
    queryKey: ["remote", shortname, entry, attempt, host.locale],
    queryFn: () =>
      loadRemoteComponent(shortname, entry ?? "", host, attempt > 0),
    // The host is constant for the remote, so the domain must be known first
    enabled: entry !== null && domain !== "",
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

  const Remote = remote.data?.Page;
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
          <div data-integration={shortname}>
            <Remote key={host.locale} host={host} />
          </div>
          <RemoteGuides
            shortname={shortname}
            host={host}
            guides={remote.data?.guides ?? []}
            open={openGuide}
            onOpenChange={setOpenGuide}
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
