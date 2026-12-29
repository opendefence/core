import { createRootRoute, Outlet, redirect } from "@tanstack/react-router";

const ENROLLMENT_PATHS = [
  "/login",
  "/callsign-setup",
  "/waiting-room",
  "/mtls-install",
  "/error",
];

/** The enrollment pages render bare. Any other path goes to login. */
export const Route = createRootRoute({
  component: Outlet,
  // Stored state cannot prove a session, so /login resumes once the API has.
  beforeLoad: ({ location }) => {
    if (ENROLLMENT_PATHS.includes(location.pathname)) return;
    throw redirect({ to: "/login" });
  },
});
