import { CloudOff } from "lucide-react";
import { useLocation } from "react-router";

import { useOnline } from "@/data/use-data";

/**
 * One quiet line where the freshness line lives, only while the network is away: the screens read the visitor's copy,
 * which the browser keeps. Explore and Charts already say it in their own clock; nothing shows once the network is back.
 */
export function OfflineNote() {
  const online = useOnline();
  const { pathname } = useLocation();
  if (online || pathname.startsWith("/explore") || pathname.startsWith("/charts")) return null;
  return (
    <span data-offline-note role="status" className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) px-2 type-copy-12 whitespace-nowrap text-text-2">
      <CloudOff aria-hidden className="size-(--icon-sm)" />
      Offline: reading your copy
    </span>
  );
}
