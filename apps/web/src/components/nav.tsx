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
  Sparkles,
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
          "group relative flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-all duration-150",
          active
            ? "border border-cyan-400/35 bg-gradient-to-r from-cyan-500/15 via-indigo-500/15 to-transparent text-slate-50 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]"
            : "border border-transparent text-slate-300 hover:bg-slate-800/50 hover:text-slate-50"
        )}
      >
        <Icon
          className={clsx(
            "h-4 w-4 shrink-0 transition-colors",
            active ? "text-cyan-300" : "text-slate-400 group-hover:text-cyan-200"
          )}
        />
        <span className="flex-1 truncate">{item.name}</span>
        {active && (
          <span className="h-1.5 w-1.5 rounded-full bg-cyan-300 shadow-[0_0_8px_rgba(34,211,238,0.9)]" />
        )}
      </Link>
    );
  };

  return (
    <>
      {/* Desktop Midnight Glass Sidebar */}
      <aside className="hidden min-h-screen shrink-0 flex-col border-r border-slate-800/75 bg-[#070c18]/85 p-4 backdrop-blur-xl md:flex md:w-64">
        <Link
          href="/"
          className="mb-6 flex items-center gap-3 rounded-2xl border border-slate-800/80 bg-slate-900/55 px-3 py-2.5 transition-all hover:border-cyan-400/35 hover:bg-slate-900/80"
        >
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400/25 via-indigo-500/25 to-emerald-400/20 text-cyan-300 ring-1 ring-cyan-400/35">
            <Sparkles className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-bold tracking-tight text-slate-50">
              TechRadar
            </div>
            <div className="truncate text-[11px] font-medium text-cyan-300/80">
              Personal AI Studio
            </div>
          </div>
        </Link>

        <nav
          aria-label="Primary Navigation"
          className="flex-1 space-y-5 overflow-y-auto pr-1"
        >
          {NAV_GROUPS.map((group) => (
            <div key={group.key}>
              <div className="mb-1.5 px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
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

      {/* Mobile More Drawer */}
      {drawerOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="All Workspaces"
          className="fixed inset-0 z-50 flex flex-col justify-end md:hidden"
        >
          <div
            className="fixed inset-0 bg-slate-950/80 backdrop-blur-sm"
            onClick={() => setDrawerOpen(false)}
            aria-hidden="true"
          />
          <div className="relative z-10 max-h-[80vh] overflow-y-auto rounded-t-3xl border-t border-slate-700/70 bg-[#0b1222]/95 p-5 pb-7 backdrop-blur-xl">
            <div className="mb-4 flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                All Workspaces
              </span>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="Close navigation menu"
                className="rounded-lg p-1.5 text-slate-300 hover:bg-slate-800 hover:text-slate-50"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              {secondaryMobileItems.map((item) => {
                const active = isCurrent(item.href);
                const Icon = ICONS[item.icon];
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setDrawerOpen(false)}
                    className={clsx(
                      "flex items-center gap-2.5 rounded-xl border p-3 text-sm font-medium transition-colors",
                      active
                        ? "border-cyan-400/45 bg-cyan-500/15 text-cyan-200"
                        : "border-slate-800 bg-slate-900/70 text-slate-200 hover:border-slate-700"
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

      {/* Mobile Floating Glass Dock */}
      <nav
        aria-label="Mobile Navigation"
        className="glass-dock fixed inset-x-2.5 bottom-2.5 z-40 flex items-center justify-between rounded-2xl px-1.5 py-1.5 md:hidden"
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
                  ? "bg-cyan-500/15 text-cyan-300"
                  : "text-slate-300 hover:text-slate-100"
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
              ? "bg-cyan-500/15 text-cyan-300"
              : "text-slate-300 hover:text-slate-100"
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
