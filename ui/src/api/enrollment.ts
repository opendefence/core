import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "./client";
import { writeToken } from "./token";

// 404 means the invite is no longer redeemable: used up, expired or changed since it was
// checked. 409 means someone else holds the callsign. 401 means the token names no user.
export class EnrollError extends Error {
  status: number;

  constructor(status: number) {
    super(`Enrollment failed with ${status}`);
    this.status = status;
    this.name = "EnrollError";
  }
}

/** Whether an invite code can still be redeemed. */
export function useCheckCode() {
  return useMutation({
    mutationFn: async (code: string) => {
      const { data, error } = await api.POST("/api/v3/enrollment/check", {
        body: { code },
      });
      if (error) throw new Error("Code check failed");
      return data.valid;
    },
  });
}

/** Redeem an invite code, keeping the token it returns. */
export function useEnroll() {
  return useMutation({
    mutationFn: async (body: { code: string; callsign: string }) => {
      const { data, error, response } = await api.POST("/api/v3/enrollment", {
        body,
      });
      if (error) throw new EnrollError(response.status);
      writeToken(data.token.accessToken);
      return data.status;
    },
  });
}

// A 4xx is a verdict, not a blip: retrying one only stalls the page.
function retryUnlessRefused(count: number, error: Error): boolean {
  const refused =
    error instanceof EnrollError && error.status >= 400 && error.status < 500;
  return !refused && count < 3;
}

/** The token names no user any more: the user is rejected or the token ran out. */
export function isEnded(error: unknown): boolean {
  return error instanceof EnrollError && error.status === 401;
}

/** The caller's own enrollment. Given an interval, polls until they are approved. */
export function useEnrollmentStatus(pollMs?: number, enabled = true) {
  return useQuery({
    queryKey: ["enrollment"],
    queryFn: async () => {
      const { data, response } = await api.GET("/api/v3/enrollment");
      if (!data) throw new EnrollError(response.status);
      return data;
    },
    enabled,
    retry: retryUnlessRefused,
    refetchInterval: ({ state }) =>
      pollMs !== undefined && !state.data?.approved && !isEnded(state.error)
        ? pollMs
        : false,
  });
}
