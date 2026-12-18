"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Award,
  BookOpen,
  Calendar,
  Cpu,
  Dumbbell,
  Globe,
  Menu,
  MessageSquare,
  Mic,
  Radio,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  TrendingUp,
  User,
  X,
} from "lucide-react";
import { clsx } from "clsx";
import {
  NAV_GROUPS,
  NAV_ITEMS,
  type NavIconKey,
  type NavItem,
} from "@/lib/nav-items";

const ICONS: Record<NavIconKey, React.ComponentType<{ className?: string }>> = {
  calendar: Calendar,
  message: MessageSquare,
  book: BookOpen,
  dumbbell: Dumbbell,
  trending: TrendingUp,
  globe: Globe,
  award: Award,
  mic: Mic,
  radio: Radio,
  "shield-alert": ShieldAlert,
  cpu: Cpu,
  user: User,
  sliders: SlidersHorizontal,
  "shield-check": ShieldCheck,
};

export function Nav(): React.JSX.Element {
  const pathname = usePathname();
  const [drawerOpen, setDrawerOpen] = useState(false);

  const isCurrent = (href: string): boolean => {
    if (href === "/") return pathname === "/";
    return pathname === href || (pathname?.startsWith(`${href}/`) ?? false);
  };

  const primaryMobileItems = NAV_ITEMS.filter((i) => i.primaryMobile);
  const secondaryMobileItems = NAV_ITEMS.filter((i) => !i.primaryMobile);

  const renderDesktopItem = (item: NavItem) => {
    const active = isCurrent(item.href);
    const Icon = ICONS[item.icon];
    return (
      <Link
        key={item.href}
        href={item.href}
        className={clsx(
          "group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
          active
            ? "border border-emerald-500/40 bg-[#121215] text-zinc-100"
            : "border border-transparent text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100"
        )}
      >
        <Icon
          className={clsx(
            "h-4 w-4 shrink-0",
            active ? "text-emerald-400" : "text-zinc-400 group-hover:text-zinc-200"
          )}
        />
        <span className="truncate flex-1">{item.name}</span>
        {active && <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />}
      </Link>
    );
  };

  return (
    <>
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex md:w-60 lg:w-64 shrink-0 flex-col border-r border-white/10 bg-[#09090b] p-4 min-h-screen">
        <Link
          href="/"
          className="mb-6 flex items-center gap-3 rounded-lg px-2 py-1.5 transition-colors hover:bg-white/[0.03]"
        >
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-[#121215] text-emerald-400">
            <Cpu className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold uppercase tracking-wide text-zinc-100">
              TechRadar
            </div>
            <div className="truncate font-mono text-[11px] text-zinc-400">
              Local Knowledge OS
            </div>
          </div>
        </Link>

        <nav
          aria-label="Primary Navigation"
          className="flex-1 space-y-5 overflow-y-auto pr-1"
        >
          {NAV_GROUPS.map((group) => (
            <div key={group.key}>
              <div className="mb-1.5 px-3 font-mono text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                {group.label}
              </div>
              <div className="space-y-0.5">
                {NAV_ITEMS.filter((i) => i.group === group.key).map(
                  renderDesktopItem
                )}
              </div>
            </div>
          ))}
        </nav>
      </aside>

      {/* Mobile More Drawer (keeps 375px dock uncluttered with zero overflow) */}
      {drawerOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="All Workspaces"
          className="fixed inset-0 z-50 flex flex-col justify-end md:hidden"
        >
          <div
            className="fixed inset-0 bg-black/75 backdrop-blur-sm"
            onClick={() => setDrawerOpen(false)}
            aria-hidden="true"
          />
          <div className="relative z-10 max-h-[80vh] overflow-y-auto rounded-t-2xl border-t border-white/10 bg-[#0d0d10] p-4 pb-6">
            <div className="mb-4 flex items-center justify-between">
              <span className="font-mono text-xs uppercase tracking-wider text-zinc-400">
                More Workspaces
              </span>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="Close navigation menu"
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {secondaryMobileItems.map((item) => {
                const active = isCurrent(item.href);
                const Icon = ICONS[item.icon];
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setDrawerOpen(false)}
                    className={clsx(
                      "flex items-center gap-2.5 rounded-xl border p-3 text-sm font-medium",
                      active
                        ? "border-emerald-500/40 bg-emerald-950/30 text-emerald-300"
                        : "border-zinc-800 bg-zinc-900/70 text-zinc-200 hover:border-zinc-700"
                    )}
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span className="truncate">{item.name}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* Mobile Bottom Dock (5 items + More button -> fits 375px cleanly) */}
      <nav
        aria-label="Mobile Navigation"
        className="fixed inset-x-2 bottom-2 z-40 flex items-center justify-between rounded-2xl border border-white/10 bg-[#121215]/95 px-1.5 py-1.5 backdrop-blur-md md:hidden"
      >
        {primaryMobileItems.map((item) => {
          const active = isCurrent(item.href);
          const Icon = ICONS[item.icon];
          return (
            <Link
              key={item.href}
              href={item.href}
              className={clsx(
                "flex min-w-0 flex-1 flex-col items-center justify-center rounded-xl py-1.5 text-center transition-colors",
                active
                  ? "bg-white/10 text-emerald-400"
                  : "text-zinc-400 hover:text-zinc-200"
              )}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="mt-0.5 max-w-full truncate px-0.5 text-[10px] font-medium">
                {item.name}
              </span>
            </Link>
          );
        })}
        <button
          type="button"
          onClick={() => setDrawerOpen((v) => !v)}
          aria-expanded={drawerOpen}
          aria-label="More workspaces"
          className={clsx(
            "flex min-w-0 flex-1 flex-col items-center justify-center rounded-xl py-1.5 text-center transition-colors",
            drawerOpen
              ? "bg-white/10 text-emerald-400"
              : "text-zinc-400 hover:text-zinc-200"
          )}
        >
          <Menu className="h-4 w-4 shrink-0" />
          <span className="mt-0.5 text-[10px] font-medium">More</span>
        </button>
      </nav>
    </>
  );
}

export default Nav;
