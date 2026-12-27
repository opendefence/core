import { useMutation, useQuery } from "@tanstack/react-query";
import { api, reason, type Options } from "./client";
import type { components } from "./schema";

export type UserCertificate = components["schemas"]["UserCertificateResponse"];

// The controller needs a moment to update the list after a change
const POLL_MS = 2000;

/** The certificates of the user, or of the caller when no user is given. */
export function useUserCertificates(user?: string) {
  return useQuery({
    queryKey: ["certificates", user ?? "me"],
    queryFn: async () => {
      const { data, error } = user
        ? await api.GET("/api/v3/certificates", { params: { query: { user } } })
        : await api.GET("/api/v3/users/me/certificates");
      if (error) throw new Error("Failed to load the certificates");
      return data;
    },
    refetchInterval: POLL_MS,
  });
}

/** Withdraw one certificate for good. */
export function useWithdrawCertificate(options?: Options<void, string>) {
  return useMutation({
    mutationFn: async (name: string) => {
      const { error } = await api.POST("/api/v3/certificates/{name}/withdraw", {
        params: { path: { name } },
      });
      if (error)
        throw new Error(reason(error, "Failed to remove the certificate"));
    },
    ...options,
  });
}
