import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./client";

/** Instance name and base domain, as the API reports them. */
export function useInstance() {
  const { data } = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v3/health");
      if (error) throw new Error("Health check failed");
      return data;
    },
    staleTime: Infinity,
  });

  const instance = data?.instance ?? "";
  useEffect(() => {
    if (instance) document.title = instance;
  }, [instance]);

  return { instance, domain: data?.domain ?? "" };
}
