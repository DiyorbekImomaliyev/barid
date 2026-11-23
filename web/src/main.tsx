import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@/styles/index.css";

import { lazy, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter } from "react-router";
import { RouterProvider } from "react-router/dom";

import { NotFound, RouteError } from "@/app/route-error";
import { Shell } from "@/app/shell";
import { DatasetProvider } from "@/data/dataset";

// Each view is its own chunk; Topology and Savings also pull Cytoscape and Plot on demand.
const Overview = lazy(() => import("@/views/overview"));
const Topology = lazy(() => import("@/views/topology"));
const Faults = lazy(() => import("@/views/faults"));
const Savings = lazy(() => import("@/views/savings"));
const Console = lazy(() => import("@/views/console"));

const router = createHashRouter([
  {
    path: "/",
    element: <Shell />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <Overview /> },
      { path: "topology", element: <Topology /> },
      { path: "faults", element: <Faults /> },
      { path: "savings", element: <Savings /> },
      { path: "console", element: <Console /> },
      { path: "*", element: <NotFound /> },
    ],
  },
]);

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element.");

createRoot(root).render(
  <StrictMode>
    <DatasetProvider>
      <RouterProvider router={router} />
    </DatasetProvider>
  </StrictMode>,
);
