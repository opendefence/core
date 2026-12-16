import { routeTree } from "./routeTree.gen";
import { createRouter, RouterProvider } from "@tanstack/react-router";
import { routeTree as publicRouteTree } from "./publicRouteTree.gen";
import { isAppOrigin } from "@/lib/origins";

// The public domain serves enrollment, and nothing of the app
const router = isAppOrigin()
  ? createRouter({ routeTree })
  : createRouter({ routeTree: publicRouteTree });

export default function App() {
  return <RouterProvider router={router} />;
}
