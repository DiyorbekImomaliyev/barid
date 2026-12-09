import { Check, ChevronDown, CloudOff, FlaskConical, History, Menu, Sparkles } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { Suspense, useEffect, useLayoutEffect, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router";

import { useFlags } from "@/app/flags";
import { HOME_CAMPUS, HOME_HOTEL, LIVE_SITES, NAV, NAV_BOTTOM, type NavItem } from "@/app/nav";
import { setAsk, useAsk } from "@/components/ask-store";
import { ErrorBoundary } from "@/components/error-boundary";
import { CountBadge } from "@/components/status";
import { Tour } from "@/components/tour";
import { Hint } from "@/components/hint";
import { hintDone, initTour, offerTour } from "@/components/tour-store";
import { Button } from "@/components/ui/button";
import { Pop } from "@/components/ui/popover";
import { EmptyState } from "@/components/ui/states";
import { SearchBox } from "@/components/trace-search";
import { Toaster } from "@/components/ui/toast";
import { useBundleLastHour } from "@/data/fields/about";
import { useHotelLastHour } from "@/data/fields/hotel";
import { DEMO_STATEMENT } from "@/data/demo";
import { useNeedsYouCount, useStoreHorizon } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import { roleOf, ROLES, setRole, setSite, useRole, useSite } from "@/data/prefs";
import { toast } from "@/components/ui/toast-store";
import { setViewTime, useNow } from "@/data/time";
import { ScreenContext, setReady, useData, useDataHealth } from "@/data/use-data";
import { cn } from "@/lib/cn";
import { AskDock } from "@/views/ask-dock";
import { OfflineNote } from "@/offline/note";
import { day, dayYear, time } from "@/lib/format";
import { tokenNumber } from "@/lib/tokens";

function Mark() {
  // Three stacked floors, the middle one marked: the tower as a chart.
  return (
    <svg viewBox="0 0 20 20" aria-hidden className="size-(--icon-lg)">
      <rect x="3" y="3" width="14" height="3.5" rx="1" className="fill-text-3" />
      <rect x="3" y="8.25" width="14" height="3.5" rx="1" className="fill-accent" />
      <rect x="3" y="13.5" width="14" height="3.5" rx="1" className="fill-text-3" />
    </svg>
  );
}

/** Tonight's one "now": the hotel's own last hour of data. */
function HotelFreshness() {
  const last = useHotelLastHour();
  return (
    <span className="inline-flex h-(--control-sm) items-center gap-2 rounded-(--radius-md) px-2 type-copy-12 text-text-2">
      <DemoNote hotel />
      {last ? (
        <span data-clock className="whitespace-nowrap tabular">
          Data to {dayYear(last)}, {time(last)}
        </span>
      ) : null}
    </span>
  );
}

/** One "now": the as-of time, "Replay" when a page shows a later, recorded moment, or the age of a late copy. */
function Freshness() {
  const { pathname } = useLocation();
  if (pathname.startsWith("/tonight")) return <HotelFreshness />;
  // Today and Review read the visitor's copy of the store, so their one "now" is the copy's last day of data.
  if (pathname === "/" || pathname === "/today") return <StoreFreshness />;
  if (pathname.startsWith("/findings/")) return <CopyFreshness />;
  // Explore's clock is the store's last hour of data; on the hotel, the hotel's own.
  if (pathname.startsWith("/explore")) return <ChartsFreshness />;
  if (pathname === "/audit" || pathname === "/savings") return <CopyFreshness />;
  if (pathname === "/settings" || pathname === "/help") return <BundleFreshness />;
  if (pathname === "/charts") return <ChartsFreshness />;
  // Portfolio and Live belong to no one site: no site's data line, only the demo note.
  if (pathname === "/portfolio" || pathname === "/live") return <DayFreshness day={null} />;
  // Any other route (the not-found page) shows its site's own clock too, without opening the visitor's copy.
  return <BundleFreshness />;
}

/** Review, Audit and Savings read the visitor's copy of the site's store; the hotel keeps its own clock. */
function CopyFreshness() {
  return useSite() === "hotel" ? <HotelFreshness /> : <StoreFreshness />;
}

/** Settings and Help read the site's bundle and open no copy of its store, so their clock is the bundle's last day. */
function BundleFreshness() {
  return useSite() === "hotel" ? <HotelFreshness /> : <CampusBundleFreshness />;
}

function CampusBundleFreshness() {
  return <DayFreshness day={useBundleLastHour()} />;
}

/** Explore and Charts move the app time, so they show the store's last hour; the hotel keeps its own clock. */
function ChartsFreshness() {
  return useSite() === "hotel" ? <HotelFreshness /> : <ExploreFreshness />;
}

const CLOCK_FIELDS = ["meta"] as const;

function ExploreFreshness() {
  return <ClockFreshness data={useData(CLOCK_FIELDS)} />;
}

function StoreFreshness() {
  return <DayFreshness day={useStoreHorizon()} />;
}

/** The campus's "now": the last day its data reaches. */
function DayFreshness({ day }: { day: Date | null }) {
  return (
    <span className="inline-flex h-(--control-sm) items-center gap-2 rounded-(--radius-md) px-2 type-copy-12 text-text-2">
      <DemoNote />
      {day ? (
        <span data-clock className="whitespace-nowrap tabular">
          Data to {dayYear(day)}
        </span>
      ) : null}
    </span>
  );
}

function ClockFreshness({ data }: { data: { meta: { as_of: string } } }) {
  const health = useDataHealth();
  const asOf = new Date(data.meta.as_of);
  const now = useNow(data);
  if (health !== "fresh") {
    return (
      <span className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) px-2 type-copy-12 text-text-2">
        <CloudOff aria-hidden className="size-(--icon-sm)" />
        {health === "offline" ? "Offline" : "Out of date"}: showing {time(asOf)} data
      </span>
    );
  }
  if (!now.latest) {
    // The scrubber moved the one app time; say so where the time is always read, and offer the way back.
    return (
      <span className="inline-flex h-(--control-sm) items-center gap-2 rounded-(--radius-md) pl-2 type-copy-12 text-text-2">
        <DemoNote />
        <span className="inline-flex h-5 items-center gap-1 rounded-(--radius-full) bg-accent-subtle px-2 type-label-12 text-accent">
          <History aria-hidden className="size-(--icon-sm)" />
          Replay
        </span>
        <span className="whitespace-nowrap tabular max-desktop:hidden">
          {dayYear(now.t)}, {time(now.t)}
        </span>
        <span className="whitespace-nowrap tabular desktop:hidden">
          {day(now.t)}, {time(now.t)}
        </span>
        <button
          type="button"
          onClick={() => {
            setViewTime(null);
          }}
          className="inline-flex h-(--control-sm) items-center rounded-(--radius-md) px-2 type-label-12 text-accent hover:bg-hover"
        >
          Back to latest
        </button>
      </span>
    );
  }
  return (
    <span className="inline-flex h-(--control-sm) items-center gap-2 rounded-(--radius-md) px-2 type-copy-12 text-text-2">
      <DemoNote />
      <span data-clock className="whitespace-nowrap tabular">
        {dayYear(asOf)}, {time(asOf)}
      </span>
    </span>
  );
}

/**
 * What is real, said once, in the one place every screen shows: the top bar. Visible words, not
 * a riddle pill; the popover holds the plain statement and Help holds the full version ("About the data"). No other
 * screen repeats it: the words "Simulated", "Sample" and "Replay" no longer mark figures.
 */
function DemoNote({ hotel = false }: { hotel?: boolean }) {
  return (
    <Pop
      label="What is real here"
      align="end"
      trigger={
        <button
          type="button"
          className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) px-2 type-label-12 whitespace-nowrap text-text-2 hover:bg-hover hover:text-text data-[state=open]:bg-overlay data-[state=open]:text-text"
        >
          <FlaskConical aria-hidden className="size-(--icon-sm)" />
          <span>
            Demo data<span className="max-desktop:hidden">, not a real {hotel ? "hotel" : "campus"}</span>
          </span>
        </button>
      }
    >
      <p className="type-copy-13 text-text">{DEMO_STATEMENT}</p>
      <p>
        <Link to="/help#data" className="type-label-13 text-accent hover:underline">
          About the data
        </Link>
      </p>
    </Pop>
  );
}

/** The home item with its count: what needs the person on this site, less what they decided this session. */
function HomeItem({ home, active }: { home: NavItem; active: boolean }) {
  const plain = <RailItem item={home} active={active} />;
  return (
    <ErrorBoundary fallback={() => plain}>
      <Suspense fallback={plain}>{useSite() === "hotel" ? <HotelHome home={home} active={active} /> : <CampusHome home={home} active={active} />}</Suspense>
    </ErrorBoundary>
  );
}

/** The cards on the visitor's copy that need them, once Today or Review has read the copy. */
function CampusHome({ home, active }: { home: NavItem; active: boolean }) {
  return <CountedItem home={home} active={active} count={useNeedsYouCount() ?? 0} />;
}

/** The hotel's cards that are open and undecided on the visitor's copy, once Tonight has read it. */
function HotelHome({ home, active }: { home: NavItem; active: boolean }) {
  return <CountedItem home={home} active={active} count={useNeedsYouCount(HOTEL_SITE) ?? 0} />;
}

function CountedItem({ home, active, count }: { home: NavItem; active: boolean; count: number }) {
  return (
    <RailItem
      item={home}
      active={active}
      label={count ? `${home.label}, ${String(count)} need you` : home.label}
      badge={count ? <CountBadge decorative count={count} className="absolute -top-1.5 -right-2.5" /> : undefined}
    />
  );
}

/** The screens both sites have: switching site keeps them (a finding or a range chosen on one site is left behind). */
const BOTH_SITES = /^\/(savings|charts|audit|explore|settings|help)$/;

/** Below the tablet width the bar wraps to two rows and the rail opens from the menu button. */
function TopBar({ menuOpen, onMenu }: { menuOpen: boolean; onMenu: () => void }) {
  const { pathname } = useLocation();
  const hotel = useSite() === "hotel";
  const site = hotel ? "Hotel tower" : "QA-DOH Campus";
  const navigate = useNavigate();
  return (
    <header className="flex h-(--topbar-h) shrink-0 items-center gap-3 border-b border-border-subtle bg-bg pr-3 pl-4 max-tablet:h-auto max-tablet:flex-wrap max-tablet:gap-y-1 max-tablet:py-1.5 max-tablet:pl-2">
      <button
        type="button"
        aria-label="Menu"
        aria-expanded={menuOpen}
        aria-controls="rail"
        onClick={onMenu}
        className="inline-flex size-(--control) items-center justify-center rounded-(--radius-md) text-text-2 hover:bg-hover hover:text-text tablet:hidden"
      >
        <Menu aria-hidden className="size-(--icon-lg)" />
      </button>
      <div className="flex items-center gap-2.5 max-tablet:hidden">
        <Mark />
        <span className="type-heading-16 text-text">Barid</span>
      </div>
      <span className="mx-1 h-5 w-px bg-border max-tablet:hidden" aria-hidden />
      {/* The site menu is how you move between the campus and the hotel; each has its own home. */}
      <span className="relative inline-flex">
        <DropdownMenu.Root
          modal={false}
          onOpenChange={(o) => {
            if (o) hintDone("sites");
          }}
        >
          <DropdownMenu.Trigger
            className="inline-flex h-(--control) items-center gap-2 rounded-(--radius-md) px-2.5 type-label-14 whitespace-nowrap text-text hover:bg-hover data-[state=open]:bg-overlay"
            aria-label={`${site}. Change site`}
          >
            {site}
            <ChevronDown aria-hidden className="size-(--icon) text-text-3" />
          </DropdownMenu.Trigger>
          <DropdownMenu.Content
            align="start"
            sideOffset={tokenNumber("space-unit")}
            className="z-(--z-popover) min-w-56 rounded-(--radius-md) border border-border bg-raised p-1 shadow-e2"
          >
            {[
              { name: "QA-DOH Campus", sub: "Home: Today", to: "/today", on: !hotel, site: "campus" as const },
              { name: "Hotel tower", sub: "Home: Tonight", to: "/tonight", on: hotel, site: "hotel" as const },
            ].map((x) => (
              <DropdownMenu.Item
                key={x.name}
                onSelect={() => {
                  // The home changes name with the site, so the switch says so once.
                  if (x.on) return;
                  setSite(x.site);
                  // A screen both sites have stays, on the other site's data; any other lands on the site's home.
                  if (BOTH_SITES.test(pathname)) {
                    void navigate(`${pathname}?site=${x.site}`);
                    toast(`${x.name}.`);
                    return;
                  }
                  void navigate(x.to);
                  toast(x.site === "hotel" ? "Hotel tower. Its home is Tonight: the night ahead, room by room." : "QA-DOH Campus. Its home is Today.");
                }}
                className="flex h-(--control) cursor-default items-center gap-2 rounded-(--radius-sm) px-2 type-copy-13 text-text outline-none select-none data-[highlighted]:bg-hover"
              >
                <span className="flex w-4 justify-center">{x.on ? <Check aria-hidden className="size-(--icon-sm) text-accent" /> : null}</span>
                {x.name}
                <span className="ml-auto pl-4 type-copy-12 text-text-2">{x.sub}</span>
              </DropdownMenu.Item>
            ))}
            {/* Views of the sites, not a third site: they keep the site chosen. */}
            <DropdownMenu.Separator className="my-1 h-px bg-border-subtle" />
            {[
              { name: "Portfolio", sub: "Both sites", to: "/portfolio" },
              // Only a site with a recorded run has a live twin to show.
              ...(LIVE_SITES.includes(hotel ? "hotel" : "campus") ? [{ name: "Live twin", sub: "As readings arrive", to: "/live" }] : []),
            ].map((x) => (
              <DropdownMenu.Item
                key={x.to}
                onSelect={() => void navigate(x.to)}
                className="flex h-(--control) cursor-default items-center gap-2 rounded-(--radius-sm) px-2 type-copy-13 text-text outline-none select-none data-[highlighted]:bg-hover"
              >
                <span className="flex w-4 justify-center">{pathname === x.to ? <Check aria-hidden className="size-(--icon-sm) text-accent" /> : null}</span>
                {x.name}
                <span className="ml-auto pl-4 type-copy-12 text-text-2">{x.sub}</span>
              </DropdownMenu.Item>
            ))}
          </DropdownMenu.Content>
        </DropdownMenu.Root>
        {/* The hotel is a hero screen; one hint on Today says where it is. */}
        {pathname === "/today" ? (
          <Hint id="sites" className="top-full left-0 mt-2">
            Switch to the hotel tower here
          </Hint>
        ) : null}
      </span>
      <div className="flex flex-1 items-center justify-center gap-2 max-tablet:justify-end">
        <SearchBox />
        <AskButton />
      </div>
      <div className="flex items-center gap-3 max-tablet:order-last max-tablet:w-full max-tablet:flex-wrap">
      <ErrorBoundary
        fallback={() => (
          <span className="inline-flex h-(--control-sm) items-center gap-1.5 rounded-(--radius-md) px-2 type-copy-12 text-text-2">
            <CloudOff aria-hidden className="size-(--icon-sm)" />
            Offline: building data not reachable
          </span>
        )}
      >
        <Suspense fallback={null}>
          <Freshness />
        </Suspense>
      </ErrorBoundary>
      <OfflineNote />
      </div>
      <RoleMenu />
    </header>
  );
}

/**
 * The role menu is a view, not a sign-in. Choosing a role opens that role's home; the role is written
 * beside any decision made while viewing as it (Audit). Nothing else changes, and it says so.
 */
function RoleMenu() {
  const role = roleOf(useRole());
  const navigate = useNavigate();
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger
        className="inline-flex h-(--control) items-center gap-2 rounded-(--radius-md) pr-2 pl-1 hover:bg-hover data-[state=open]:bg-overlay"
        aria-label={`${role.name}, current view. Change view`}
      >
        {/* The initials are drawn from CSS so the button's visible text is the role's name alone, as its accessible name starts. */}
        <span
          aria-hidden
          data-short={role.short}
          className="inline-flex size-6 items-center justify-center rounded-(--radius-full) bg-accent-subtle type-label-12 text-accent after:content-[attr(data-short)]"
        />
        <span className="type-label-14 whitespace-nowrap text-text max-desktop:hidden">{role.name}</span>
        <ChevronDown aria-hidden className="size-(--icon) text-text-3" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Content
        align="end"
        sideOffset={tokenNumber("space-unit")}
        className="z-(--z-popover) w-72 rounded-(--radius-md) border border-border bg-raised p-1 shadow-e2"
      >
        <DropdownMenu.Label className="px-2 pt-1.5 pb-1 type-label-12 text-text-2">View as</DropdownMenu.Label>
        {ROLES.map((r) => (
          <DropdownMenu.Item
            key={r.id}
            onSelect={() => {
              setRole(r.id);
              void navigate(r.home);
            }}
            className="flex cursor-default items-center gap-2 rounded-(--radius-sm) px-2 py-1.5 outline-none select-none data-[highlighted]:bg-hover"
          >
            <span className="flex w-4 justify-center">{r.id === role.id ? <Check aria-hidden className="size-(--icon-sm) text-accent" /> : null}</span>
            <span className="flex flex-col">
              <span className="type-copy-13 text-text">{r.name}</span>
              <span className="type-copy-12 text-text-2">Opens {r.homeName}</span>
            </span>
          </DropdownMenu.Item>
        ))}
        <DropdownMenu.Separator className="my-1 h-px bg-border-subtle" />
        <p className="px-2 pt-1 pb-1.5 type-copy-12 text-text-2">A view, not a sign-in. Audit writes the role beside each decision you make.</p>
      </DropdownMenu.Content>
    </DropdownMenu.Root>
  );
}

/** One control opens the agent on any page; it reads as pressed while the agent shows. */
function AskButton() {
  const open = useAsk();
  return (
    <button
      type="button"
      aria-pressed={open}
      onClick={() => {
        setAsk(!open);
      }}
      className={cn(
        "inline-flex h-(--control) items-center gap-1.5 rounded-(--radius-md) border px-2.5 type-label-13 whitespace-nowrap",
        open ? "border-border-strong bg-overlay text-text" : "border-border text-text-2 hover:bg-hover hover:text-text",
      )}
    >
      <Sparkles aria-hidden className="size-(--icon-sm) text-accent" />
      <span className="max-tablet:sr-only">Ask Barid</span>
    </button>
  );
}

function RailItem({ item, badge, label, active }: { item: NavItem; badge?: ReactNode; label?: string; active: boolean }) {
  return (
    <NavLink
      to={item.href ?? item.to}
      aria-label={label}
      aria-current={active ? "page" : undefined}
      className={cn(
        "group relative flex h-(--rail-item-h) w-full flex-col items-center justify-center gap-1 focus-visible:-outline-offset-2",
        active ? "text-text" : "text-text-2 hover:text-text",
      )}
    >
      {() => (
        <>
          <span
            className={cn(
              "absolute inset-x-2 inset-y-1 -z-10 rounded-(--radius-md) transition-colors duration-(--dur-1)",
              active ? "bg-overlay" : "group-hover:bg-hover",
            )}
          />
          <span className="relative">
            <item.icon aria-hidden className="size-(--icon-lg)" />
            {badge}
          </span>
          <span className="type-label-12">{item.label}</span>
        </>
      )}
    </NavLink>
  );
}

/** Which item a path lights: a finding's Review lights Today, the one list of findings. */
function activeItem(pathname: string): string {
  if (pathname.startsWith("/findings")) return "/today";
  if (pathname === "/inbox") return "/today";
  return "/" + (pathname.split("/")[1] ?? "");
}

/**
 * Seven items, one rhythm. The five destinations sit together at the top; one hairline divider sets
 * Settings and Help apart at the foot, with no headings.
 */
function Rail({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { pathname } = useLocation();
  const home = useSite() === "hotel" ? HOME_HOTEL : HOME_CAMPUS;
  const on = activeItem(pathname);
  return (
    <nav
      id="rail"
      aria-label="Main"
      // Below the tablet width the rail is a drawer: choosing a place or pressing Escape closes it.
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a")) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
      className={cn(
        "flex w-(--rail-w) shrink-0 flex-col items-stretch justify-between border-r border-border-subtle bg-bg py-1",
        "max-tablet:absolute max-tablet:inset-y-0 max-tablet:left-0 max-tablet:z-(--z-popover) max-tablet:shadow-e2",
        !open && "max-tablet:hidden",
      )}
    >
      <div className="isolate flex flex-col">
        <HomeItem home={home} active={on === home.to} />
        {NAV.map((item) => (
          // Records (Savings, Audit) sit 16 px apart from the daily work: grouped by space, not by a heading.
          <div key={item.to} className={item.to === "/savings" ? "mt-4" : undefined}>
            <RailItem item={item} active={on === item.to} />
          </div>
        ))}
      </div>
      <div className="isolate flex flex-col">
        <span aria-hidden className="mx-4 mb-1 h-px bg-border-subtle" />
        {NAV_BOTTOM.map((item) => (
          <RailItem key={item.to} item={item} active={on === item.to} />
        ))}
      </div>
    </nav>
  );
}

/** The first-run tour reads `?tour=` once, on the first load, and offers its start the first time a home opens. */
let tourRead = false;
function TourFromUrl() {
  const [p] = useSearchParams();
  const { pathname } = useLocation();
  useEffect(() => {
    if (!tourRead) {
      tourRead = true;
      initTour(p.get("tour"));
    }
    offerTour(pathname === "/today" || pathname === "/tonight");
  }, [p, pathname]);
  return null;
}

/** `?at=` (for photographs) sets the one app time once, on load. */
function TimeFromUrl() {
  const { at } = useFlags();
  useEffect(() => {
    if (!at) return;
    const t = new Date(`${at}:00+03:00`).getTime();
    if (!Number.isNaN(t)) setViewTime(t);
  }, [at]);
  return null;
}

/**
 * The site follows the page that belongs to one site: Today and its findings, Tonight. `?site=` sets it for any page.
 * Every other page keeps the site it is opened on, so the hotel's rail stays on the hotel.
 */
function SiteFromPath() {
  const { pathname } = useLocation();
  const [p] = useSearchParams();
  const param = p.get("site");
  useEffect(() => {
    if (param === "hotel" || param === "campus") setSite(param);
    else if (pathname.startsWith("/tonight")) setSite("hotel");
    else if (/^\/(today|findings)/.test(pathname)) setSite("campus");
  }, [pathname, param]);
  return null;
}

/** Help, "Shortcuts": "/" search, "?" Help, "G" then a letter for a place. Typing in a field is left alone. */
function Shortcuts() {
  const navigate = useNavigate();
  const hotel = useSite() === "hotel";
  useEffect(() => {
    let g = 0;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.metaKey || e.ctrlKey || e.altKey || (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)))) return;
      const go: Record<string, string> = { h: hotel ? "/tonight" : "/today", e: "/explore", c: "/charts", s: "/savings", a: "/audit" };
      if (g && Date.now() - g < 1200 && go[e.key]) {
        e.preventDefault();
        g = 0;
        void navigate(go[e.key] ?? "/today");
      } else if (e.key === "g") g = Date.now();
      else if (e.key === "/") {
        e.preventDefault();
        document.getElementById("global-search")?.focus();
      } else if (e.key === "?") void navigate("/help#keys");
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [navigate, hotel]);
  return null;
}

/** While a screen's code or data is on its way, the screen is not ready. */
function ScreenLoading() {
  useLayoutEffect(() => {
    setReady(false);
  }, []);
  return null;
}

/** A screen that failed outside its own error state: say what failed, offer one action. */
function ScreenError({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <EmptyState
      className="flex-1"
      level={1}
      icon={CloudOff}
      title="This screen could not load"
      body={error.message}
      action={
        <Button variant="secondary" onClick={retry}>
          Try again
        </Button>
      }
    />
  );
}

export function Shell() {
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = () => {
    setMenuOpen(false);
  };
  return (
    <div className="flex h-full flex-col">
      <Shortcuts />
      <SiteFromPath />
      <TimeFromUrl />
      <TourFromUrl />
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-(--z-tooltip) focus:rounded-(--radius-md) focus:bg-raised focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <TopBar
        menuOpen={menuOpen}
        onMenu={() => {
          setMenuOpen(!menuOpen);
        }}
      />
      <div className="relative flex min-h-0 flex-1">
        {menuOpen ? (
          <button type="button" tabIndex={-1} aria-label="Close the menu" onClick={closeMenu} className="absolute inset-0 z-(--z-popover) bg-(--scrim) tablet:hidden" />
        ) : null}
        <Rail open={menuOpen} onClose={closeMenu} />
        <main id="main" className="flex min-h-0 min-w-0 flex-1 flex-col">
          <ScreenContext value>
            <ErrorBoundary fallback={(error, retry) => <ScreenError error={error} retry={retry} />}>
              <Suspense fallback={<ScreenLoading />}>
                <Outlet />
              </Suspense>
            </ErrorBoundary>
          </ScreenContext>
        </main>
        <AskDock />
      </div>
      <Toaster />
      <Tour />
    </div>
  );
}
