import { Link, useLocation } from "@tanstack/react-router";
import { Menu } from "lucide-react";
import { useTranslation } from "react-i18next";
import { getTheme } from "@/config/themes";
import { useInstance } from "@/api/health";
import { useIsMobile } from "@/hooks/use-mobile";
import { SystemStatusPopover } from "@/components/SystemStatusPopover";

interface HeaderProps {
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
}

const ADMIN_PAGES = [
  { path: "/approve-users", label: "common.approveUsers" },
  { path: "/manage-users", label: "common.manageUsers" },
  { path: "/add-users", label: "common.addUsers" },
  { path: "/manage-roles", label: "common.manageRoles" },
  { path: "/manage-groups", label: "common.manageGroups" },
];

function BreadcrumbNav({ appName }: { appName: string }) {
  const location = useLocation();
  const { t } = useTranslation();
  const isMobile = useIsMobile();

  const getBreadcrumbs = () => {
    const path = location.pathname;
    const breadcrumbs: Array<{ label: string; href: string }> = [
      { label: appName, href: "/" },
    ];

    const page = ADMIN_PAGES.find((admin) => path.includes(admin.path));
    if (page) {
      breadcrumbs.push({ label: t(page.label), href: page.path });
    }

    return breadcrumbs;
  };

  const breadcrumbs = getBreadcrumbs();

  if (isMobile) {
    return null;
  }

  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      {breadcrumbs.map((crumb, index) => (
        <div key={crumb.href} className="flex items-center gap-2">
          <Link
            to={crumb.href}
            className="hover:text-foreground transition-colors"
          >
            {crumb.label}
          </Link>
          {index < breadcrumbs.length - 1 && <span>/</span>}
        </div>
      ))}
    </div>
  );
}

export function Header({ sidebarOpen, onToggleSidebar }: HeaderProps) {
  const themeConfig = getTheme();
  const { instance } = useInstance();
  // The instance name, once the API has reported it
  const appName = instance || themeConfig.subName || "Deploy App";

  return (
    <header
      data-testid="app-header"
      data-sidebar-open={sidebarOpen ? "true" : "false"}
      className="bg-card border-b border-border px-4 md:px-6 h-16 flex items-center justify-between sticky top-0 z-50"
    >
      <div className="flex items-center gap-4 min-w-0">
        <button
          data-testid="sidebar-toggle-button"
          onClick={onToggleSidebar}
          className="text-foreground hover:text-foreground/80 shrink-0 p-1.5 rounded-md hover:bg-accent transition-all duration-200"
          aria-label={sidebarOpen ? "Close menu" : "Open menu"}
        >
          <div className="relative w-6 h-6">
            <Menu
              className={`w-6 h-6 absolute inset-0 transition-all duration-300`}
            />
          </div>
        </button>

        <div className="flex items-center gap-3">
          {themeConfig.assets?.logoUrl ? (
            <img
              src={themeConfig.assets.logoUrl}
              alt="Logo"
              className="h-8 w-auto shrink-0"
            />
          ) : (
            <div className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0">
              <span>
                {themeConfig.name
                  ? themeConfig.name.charAt(0).toUpperCase()
                  : "P"}
              </span>
            </div>
          )}
          <div className="flex flex-col text-xs leading-tight min-w-0">
            <span className="font-semibold text-foreground truncate">
              {themeConfig.name || "OpenDefence"}
            </span>
            <div className="hidden md:block">
              <BreadcrumbNav appName={appName} />
            </div>
            <div className="md:hidden">
              <span className="text-muted-foreground truncate">{appName}</span>
            </div>
          </div>
        </div>
      </div>
      <div className="flex items-center gap-2 md:gap-4 shrink-0">
        <SystemStatusPopover />
      </div>
    </header>
  );
}
