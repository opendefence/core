import { Link } from "@tanstack/react-router";
import { ExternalLink } from "lucide-react";
import { cn } from "cn";
import { getCleanIntegrationTitle } from "@/components/home/integrationUtils";
import type { Integration } from "@/api/integrations";

interface SidebarIntegrationLinkProps {
  integration: Integration;
  isActive: boolean;
  isMobile: boolean;
  onClose: () => void;
}

export function SidebarIntegrationLink({
  integration,
  isActive,
  isMobile,
  onClose,
}: SidebarIntegrationLinkProps) {
  const title = getCleanIntegrationTitle(integration.title, integration.name);
  const handleClick = () => {
    if (isMobile) onClose();
  };

  if (integration.component?.type === "link") {
    return (
      <a
        data-testid="sidebar-integration-link"
        data-integration-shortname={integration.name}
        data-integration-external="true"
        href={integration.component.ref}
        target="_blank"
        rel="noopener noreferrer"
        onClick={handleClick}
        className="flex items-center justify-between gap-2 px-3 py-2 text-sm text-sidebar-foreground/80 hover:bg-sidebar-accent/60 rounded-lg transition-colors"
      >
        <span className="truncate">{title}</span>
        <ExternalLink className="w-3.5 h-3.5 shrink-0" />
      </a>
    );
  }

  return (
    <Link
      data-testid="sidebar-integration-link"
      data-integration-shortname={integration.name}
      to="/integration/$shortname"
      params={{ shortname: integration.name }}
      onClick={handleClick}
      className={cn(
        "block px-3 py-2 text-sm text-sidebar-foreground/80 hover:bg-sidebar-accent/60 rounded-lg transition-colors",
        isActive && "bg-sidebar-accent text-sidebar-foreground font-medium",
      )}
    >
      {title}
    </Link>
  );
}
