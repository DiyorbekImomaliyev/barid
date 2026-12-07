import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@/styles/index.css";

import { lazy, StrictMode, type ComponentType } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter, Navigate } from "react-router";
import { RouterProvider } from "react-router/dom";

import { Placeholder } from "@/app/placeholder";
import { Shell } from "@/app/shell";
import { TooltipProvider } from "@/components/ui/tooltip";
import { DataProvider } from "@/data/provider";
import { registerOffline } from "@/offline/register";
import { Today } from "@/views/today";

/** A view loaded with its route, so three.js and the charts stay out of the first screen's code. */
function view(load: () => Promise<ComponentType>) {
  const View = lazy(async () => ({ default: await load() }));
  return <View />;
}

const router = createHashRouter([
  {
    path: "/",
    element: (
      <DataProvider>
        <Shell />
      </DataProvider>
    ),
    children: [
      { index: true, element: <Navigate to="/today" replace /> },
      { path: "today", element: <Today /> },
      { path: "explore", element: view(async () => (await import("@/views/explore")).Explore) },
      { path: "tonight", element: view(async () => (await import("@/views/tonight")).Tonight) },
      { path: "inbox", element: <Navigate to="/today" replace /> },
      { path: "help", element: view(async () => (await import("@/views/help")).Help) },
      { path: "savings", element: view(async () => (await import("@/views/savings")).Savings) },
      { path: "audit", element: view(async () => (await import("@/views/audit")).Audit) },
      { path: "settings", element: view(async () => (await import("@/views/settings")).Settings) },
      { path: "findings", element: <Navigate to="/today?list=all" replace /> },
      { path: "charts", element: view(async () => (await import("@/views/charts")).Charts) },
      { path: "findings/:id/review", element: view(async () => (await import("@/views/review")).Review) },
      { path: "portfolio", element: view(async () => (await import("@/views/portfolio")).Portfolio) },
      { path: "live", element: view(async () => (await import("@/views/live")).Live) },
      { path: "*", element: <Placeholder /> },
    ],
  },
]);

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element.");

// The visitor's copy of the route's site starts now, beside the page's own code; its first view answers the screen.
void import("@/data/commands").then(({ startForRoute }) => {
  startForRoute(window.location.hash);
});

// Errors caught by a boundary are shown on screen as an error state; keep them out of the console.
createRoot(root, { onCaughtError: () => undefined }).render(
  <StrictMode>
    <TooltipProvider>
      <RouterProvider router={router} />
    </TooltipProvider>
  </StrictMode>,
);

registerOffline();
