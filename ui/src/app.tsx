import { createRouter, RouterProvider } from "@tanstack/react-router";
import { isAppOrigin } from "@/lib/origins";

// The public domain gets the public pages. Its build holds no others.
const { routeTree } = await (import.meta.env.MODE !== "public" && isAppOrigin()
  ? import("./routeTree.gen")
  : import("./publicRouteTree.gen"));

const router = createRouter({ routeTree });

export default function App() {
  return <RouterProvider router={router} />;
}
