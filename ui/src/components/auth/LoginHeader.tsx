"use client";
import { getTheme } from "@/config/themes";

interface LoginHeaderProps {
  instance?: string;
}

export function LoginHeader({ instance }: LoginHeaderProps) {
  const theme = getTheme();

  return (
    <div className="text-center space-y-4 ">
      <div className="flex items-center justify-center gap-2 mb-2">
        {theme.assets?.logoUrl && (
          <img src={theme.assets.logoUrl} alt="Logo" className="h-8 w-auto" />
        )}
        <h1 className="text-2xl font-bold">{instance}</h1>
      </div>
      <p className="text-muted-foreground text-sm">{theme.name}</p>
    </div>
  );
}
