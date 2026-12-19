interface IconProps {
  className?: string;
}

const base = (className = "h-4 w-4") => ({
  className,
  fill: "none",
  viewBox: "0 0 24 24",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const
});

export const PlusIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

export const SendIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M12 19V5M5 12l7-7 7 7" />
  </svg>
);

export const ShieldIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M12 3l7 3v6c0 5-3.5 8-7 9-3.5-1-7-4-7-9V6l7-3z" />
  </svg>
);

export const SparkIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" />
  </svg>
);

export const BrainIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M9.5 4a3 3 0 0 0-3 3v.5A2.5 2.5 0 0 0 4 10a2.5 2.5 0 0 0 1 2 2.5 2.5 0 0 0 1.5 4.5A3 3 0 0 0 9.5 20h1V4h-1zM14.5 4a3 3 0 0 1 3 3v.5A2.5 2.5 0 0 1 20 10a2.5 2.5 0 0 1-1 2 2.5 2.5 0 0 1-1.5 4.5A3 3 0 0 1 14.5 20h-1V4h1z" />
  </svg>
);

export const ClockIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </svg>
);

export const PanelIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <rect x="3" y="4" width="18" height="16" rx="2" />
    <path d="M15 4v16" />
  </svg>
);

export const SidebarIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <rect x="3" y="4" width="18" height="16" rx="2" />
    <path d="M9 4v16" />
  </svg>
);

export const ChevronIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M9 6l6 6-6 6" />
  </svg>
);

export const XIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M18 6L6 18M6 6l12 12" />
  </svg>
);

export const ChartIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M4 19h16M7 16V10M12 16V6M17 16v-4" />
  </svg>
);

export const FileCodeIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5z" />
    <path d="M14 3v5h5M9.5 14l-2 2 2 2M14.5 14l2 2-2 2" />
  </svg>
);

export const CopyIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" />
  </svg>
);

export const TerminalIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M4 17l6-5-6-5M12 19h8" />
  </svg>
);

export const TrashIcon = ({ className }: IconProps) => (
  <svg {...base(className)}>
    <path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6" />
  </svg>
);
