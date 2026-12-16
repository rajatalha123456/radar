"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Bell,
  BookOpen,
  Bot,
  Building2,
  CalendarDays,
  CheckSquare,
  Contact,
  Kanban,
  LineChart,
  Landmark,
  Mail,
  Megaphone,
  PenLine,
  Tags,
  Columns3,
  FileSearch,
  FileSignature,
  Gauge,
  Home,
  Inbox,
  LogOut,
  Menu,
  MessageSquareWarning,
  Moon,
  Radar,
  ScrollText,
  Search,
  Settings,
  Sun,
  UserCog,
  Users,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { FeedbackButton } from "@/components/feedback-button";
import { Loading } from "@/components/ui/feedback";
import { api, ApiError } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { type Area, can } from "@/lib/permissions";
import { cn } from "@/lib/utils";

type NavItem = { href: string; label: string; icon: React.ElementType; area?: Area };

const MAIN_NAV: NavItem[] = [
  { href: "/", label: "Today", icon: Home },
  { href: "/tenders", label: "Tenders", icon: FileSearch, area: "tenders" },
  { href: "/tenders/board", label: "Tender board", icon: Columns3, area: "tenders" },
  { href: "/regulatory", label: "Regulatory", icon: Landmark, area: "regulatory" },
  { href: "/regulatory/calendar", label: "Compliance calendar", icon: CalendarDays, area: "regulatory" },
  { href: "/inquiries", label: "Inquiries", icon: Inbox, area: "architect_assist" },
  { href: "/signals", label: "Signals", icon: Zap, area: "accounts" },
  { href: "/accounts", label: "Accounts", icon: Building2, area: "accounts" },
  { href: "/contacts", label: "Contacts", icon: Contact, area: "accounts" },
  { href: "/pipeline", label: "Pipeline", icon: Kanban, area: "accounts" },
  { href: "/product-lane", label: "Product Lane", icon: Megaphone, area: "product_lane" },
  { href: "/content", label: "Content Studio", icon: PenLine, area: "content" },
  { href: "/tasks", label: "Tasks", icon: CheckSquare },
  { href: "/analytics", label: "Analytics", icon: BarChart3, area: "analytics" },
  { href: "/kb", label: "Knowledge base", icon: BookOpen, area: "knowledge_base" },
  { href: "/notifications", label: "Notifications", icon: Bell },
];

const ADMIN_NAV: NavItem[] = [
  { href: "/admin/users", label: "Users", icon: Users, area: "settings" },
  { href: "/admin/sources", label: "Sources", icon: Radar, area: "settings" },
  { href: "/admin/sectors", label: "Sectors & account types", icon: Tags, area: "settings" },
  { href: "/admin/mailboxes", label: "Mailboxes", icon: Mail, area: "settings" },
  { href: "/admin/architect-assist", label: "Architect Assist", icon: FileSignature, area: "settings" },
  { href: "/admin/tender-quality", label: "Tender AI quality", icon: Gauge, area: "settings" },
  { href: "/admin/usage", label: "Pilot usage", icon: LineChart, area: "settings" },
  { href: "/admin/feedback", label: "Feedback", icon: MessageSquareWarning, area: "settings" },
  { href: "/admin/jobs", label: "Job monitor", icon: Activity, area: "settings" },
  { href: "/admin/ai", label: "AI usage", icon: Bot, area: "settings" },
  { href: "/admin/settings", label: "Settings", icon: Settings, area: "settings" },
  { href: "/admin/audit", label: "Audit log", icon: ScrollText, area: "audit" },
];

function NavLink({ item, active, onClick }: { item: NavItem; active: boolean; onClick?: () => void }) {
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      onClick={onClick}
      className={cn(
        "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
        active ? "bg-white/10 font-medium text-white" : "text-sidebar-foreground/80 hover:bg-white/5",
      )}
    >
      <Icon className="size-4" />
      {item.label}
    </Link>
  );
}

function ThemeToggle() {
  // The shell renders only in the browser (after the session check), so reading the DOM here
  // is safe and avoids a state update inside an effect.
  const [dark, setDark] = useState(
    () => typeof document !== "undefined" && document.documentElement.classList.contains("dark"),
  );
  const toggle = () => {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem("theme", next ? "dark" : "light");
    setDark(next);
  };
  return (
    <button type="button" onClick={toggle} aria-label="Toggle theme" className="rounded-md p-2 hover:bg-muted">
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const qc = useQueryClient();
  const { data: me, error, isLoading } = useMe();
  const [mobileOpen, setMobileOpen] = useState(false);

  const unread = useQuery({
    queryKey: ["notifications", "unread"],
    queryFn: () => api<{ count: number }>("/notifications/unread-count"),
    enabled: !!me && !me.must_change_password,
    refetchInterval: 60_000,
  });

  const logout = useMutation({
    mutationFn: () => api("/auth/logout", { method: "POST" }),
    onSettled: () => {
      qc.clear();
      router.replace("/login");
    },
  });

  useEffect(() => {
    if (error instanceof ApiError && error.status === 401) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    }
  }, [error, pathname, router]);

  // The API refuses everything else until the password an Admin set has been replaced.
  useEffect(() => {
    if (me?.must_change_password) router.replace(`/change-password?next=${encodeURIComponent(pathname)}`);
  }, [me, pathname, router]);

  // ENG-04: tell the server which screen was opened (record ids are removed there).
  const ready = !!me && !me.must_change_password;
  useEffect(() => {
    if (!ready) return;
    api("/usage/views", { method: "POST", body: { path: pathname } }).catch(() => undefined);
  }, [ready, pathname]);

  // Ctrl+K / Cmd+K: keyboard search (opens knowledge-base search).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        router.push("/kb?focus=search");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [router]);

  if (isLoading || !me || me.must_change_password) return <Loading label="Checking your session…" />;

  const visible = (items: NavItem[]) => items.filter((i) => !i.area || can(me, i.area, "R"));
  // The longest matching nav entry wins, so /tenders/board does not also highlight /tenders.
  const hrefs = [...MAIN_NAV, ...ADMIN_NAV].map((i) => i.href);
  const matches = (href: string) => (href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`));
  const best = hrefs.filter(matches).sort((a, b) => b.length - a.length)[0];
  const isActive = (href: string) => (href === "/profile" ? matches(href) : href === best);
  const admin = visible(ADMIN_NAV);

  const sidebar = (
    <nav className="flex h-full flex-col gap-1 bg-sidebar p-3 text-sidebar-foreground">
      <div className="mb-4 flex items-center gap-2 px-3 py-2">
        <div className="grid size-8 place-items-center rounded-md bg-primary text-sm font-bold text-primary-foreground">
          N
        </div>
        <div>
          <p className="text-sm font-semibold text-white">Novu Deal Radar</p>
          <p className="text-xs text-sidebar-foreground/60">NovuLabs</p>
        </div>
      </div>
      {visible(MAIN_NAV).map((item) => (
        <NavLink key={item.href} item={item} active={isActive(item.href)} onClick={() => setMobileOpen(false)} />
      ))}
      {admin.length > 0 ? (
        <>
          <p className="mt-6 px-3 pb-1 text-xs uppercase tracking-wide text-sidebar-foreground/50">Admin</p>
          {admin.map((item) => (
            <NavLink key={item.href} item={item} active={isActive(item.href)} onClick={() => setMobileOpen(false)} />
          ))}
        </>
      ) : null}
      <div className="mt-auto">
        <NavLink
          item={{ href: "/profile", label: "My profile", icon: UserCog }}
          active={isActive("/profile")}
          onClick={() => setMobileOpen(false)}
        />
      </div>
    </nav>
  );

  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-60 shrink-0 md:block">{sidebar}</aside>
      {mobileOpen ? (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-black/50" onClick={() => setMobileOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64">{sidebar}</aside>
        </div>
      ) : null}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center gap-3 border-b border-border bg-card px-4">
          <button className="rounded-md p-2 hover:bg-muted md:hidden" onClick={() => setMobileOpen(true)} aria-label="Menu">
            <Menu className="size-4" />
          </button>
          <button
            onClick={() => router.push("/kb?focus=search")}
            className="flex h-9 w-full max-w-sm items-center gap-2 rounded-md border border-border px-3 text-sm text-muted-foreground hover:bg-muted"
          >
            <Search className="size-4" /> Search knowledge base…
            <kbd className="ml-auto rounded border border-border px-1.5 text-xs">Ctrl K</kbd>
          </button>
          <div className="ml-auto flex items-center gap-1">
            <FeedbackButton />
            <ThemeToggle />
            <Link href="/notifications" className="relative rounded-md p-2 hover:bg-muted" aria-label="Notifications">
              <Bell className="size-4" />
              {unread.data && unread.data.count > 0 ? (
                <span className="absolute -right-0.5 -top-0.5 grid min-w-4 place-items-center rounded-full bg-destructive px-1 text-[10px] text-white">
                  {unread.data.count}
                </span>
              ) : null}
            </Link>
            <span className="hidden px-2 text-sm text-muted-foreground sm:inline">{me.name}</span>
            <button onClick={() => logout.mutate()} className="rounded-md p-2 hover:bg-muted" aria-label="Log out">
              <LogOut className="size-4" />
            </button>
          </div>
        </header>
        <main className="flex-1 p-4 md:p-8">{children}</main>
      </div>
    </div>
  );
}
