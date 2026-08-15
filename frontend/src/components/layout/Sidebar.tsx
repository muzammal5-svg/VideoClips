"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/store/auth";
import {
  Scissors,
  LayoutDashboard,
  FolderOpen,
  LogOut,
  Zap,
} from "lucide-react";

const navItems = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/projects", label: "Projects", icon: FolderOpen },
];

export function Sidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const { user, logout } = useAuthStore();

  function handleLogout() {
    logout();
    router.push("/login");
  }

  return (
    <aside className="flex flex-col w-64 shrink-0 h-screen border-r border-zinc-800 bg-zinc-950 px-3 py-5">
      {/* Logo */}
      <div className="flex items-center gap-2.5 px-3 mb-8">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600">
          <Scissors className="h-4 w-4 text-white" />
        </div>
        <span className="font-bold text-lg text-zinc-100 tracking-tight">VideoClips</span>
      </div>

      {/* Nav */}
      <nav className="flex-1 flex flex-col gap-0.5" aria-label="Main navigation">
        {navItems.map(({ href, label, icon: Icon }) => {
          const isActive = pathname === href || pathname.startsWith(href + "/");
          return (
            <Link
              key={href}
              href={href}
              aria-current={isActive ? "page" : undefined}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                isActive
                  ? "bg-brand-600/20 text-brand-400"
                  : "text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              )}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              {label}
            </Link>
          );
        })}
      </nav>

      {/* User footer */}
      {user && (
        <div className="mt-auto pt-4 border-t border-zinc-800">
          <div className="flex items-center gap-3 px-3 py-2" aria-label="Signed in as">
            <div
              className="h-8 w-8 rounded-full bg-gradient-to-br from-brand-500 to-violet-600 flex items-center justify-center text-xs font-bold text-white shrink-0"
              aria-hidden="true"
            >
              {(user.full_name ?? user.email)[0].toUpperCase()}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-zinc-100 truncate">
                {user.full_name ?? user.email}
              </p>
              <p className="text-xs text-zinc-500 flex items-center gap-1">
                <Zap className="h-3 w-3" aria-hidden="true" />
                {user.plan} plan
              </p>
            </div>
          </div>
          <button
            onClick={handleLogout}
            className="flex items-center gap-2 w-full rounded-lg px-3 py-2 text-sm text-zinc-500 hover:text-zinc-100 hover:bg-zinc-800 transition-colors mt-1"
            aria-label="Sign out"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            Sign out
          </button>
        </div>
      )}
    </aside>
  );
}
