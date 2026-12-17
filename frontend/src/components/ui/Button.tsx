"use client";
import clsx from "clsx";
import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "default" | "primary" | "ghost" | "danger";

export function Btn({ variant = "default", className, children, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type="button"
      {...p}
      className={clsx(
        "inline-flex items-center justify-center gap-1.5 rounded px-2.5 h-7 text-xs font-medium whitespace-nowrap transition-colors disabled:opacity-50 disabled:cursor-not-allowed",
        variant === "default" && "border border-line bg-panel-2 hover:bg-hover text-fg",
        variant === "primary" && "bg-accent text-accent-fg hover:opacity-90",
        variant === "ghost" && "hover:bg-hover text-fg",
        variant === "danger" && "border border-danger/50 text-danger hover:bg-danger/10",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function IconBtn({ title, active, className, children, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { title: string; active?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      {...p}
      className={clsx(
        "inline-flex items-center justify-center rounded h-6 w-6 text-muted hover:text-fg hover:bg-hover disabled:opacity-40 disabled:cursor-not-allowed",
        active && "text-accent bg-hover",
        className,
      )}
    >
      {children}
    </button>
  );
}
