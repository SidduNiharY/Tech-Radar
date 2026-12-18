export type NavGroup = "study" | "domains" | "system";

export type NavIconKey =
  | "calendar"
  | "message"
  | "book"
  | "dumbbell"
  | "trending"
  | "globe"
  | "award"
  | "mic"
  | "radio"
  | "shield-alert"
  | "cpu"
  | "user"
  | "sliders"
  | "shield-check";

export interface NavItem {
  name: string;
  href: string;
  icon: NavIconKey;
  description: string;
  group: NavGroup;
  primaryMobile?: boolean;
}

export const NAV_ITEMS: readonly NavItem[] = [
  {
    name: "Today",
    href: "/today",
    icon: "calendar",
    description: "Daily briefing, four questions, and plan",
    group: "study",
    primaryMobile: true,
  },
  {
    name: "Ask",
    href: "/ask",
    icon: "message",
    description: "Grounded Q&A over your knowledge vault",
    group: "study",
    primaryMobile: true,
  },
  {
    name: "Library",
    href: "/library",
    icon: "book",
    description: "Documents, chapters, and secure uploads",
    group: "study",
    primaryMobile: true,
  },
  {
    name: "Practice",
    href: "/practice",
    icon: "dumbbell",
    description: "Due flashcards and today's MCQ quiz",
    group: "study",
    primaryMobile: true,
  },
  {
    name: "Progress",
    href: "/progress",
    icon: "trending",
    description: "Weekly goals, streak, check-ins, and sessions",
    group: "study",
  },
  {
    name: "World",
    href: "/world",
    icon: "globe",
    description: "Official economy series and trends",
    group: "domains",
  },
  {
    name: "Exams",
    href: "/exams",
    icon: "award",
    description: "GATE, SSC CGL & Bank syllabus, PYQs, drills, mocks",
    group: "domains",
  },
  {
    name: "Voice",
    href: "/voice",
    icon: "mic",
    description: "Speech coaching reports, fixes, and audio",
    group: "domains",
  },
  {
    name: "Jarvis",
    href: "/jarvis",
    icon: "radio",
    description: "Voice assistant turns, wake word, and tap queue",
    group: "domains",
    primaryMobile: true,
  },
  {
    name: "Quarantine",
    href: "/quarantine",
    icon: "shield-alert",
    description: "Held intake items requiring ticket confirmation",
    group: "system",
  },
  {
    name: "Models",
    href: "/models",
    icon: "cpu",
    description: "Ollama VRAM, roles, and typed-confirm switches",
    group: "system",
  },
  {
    name: "Profile",
    href: "/profile",
    icon: "user",
    description: "Learned style rules, mastery, weights, reports",
    group: "system",
  },
  {
    name: "Settings",
    href: "/settings",
    icon: "sliders",
    description: "Briefing time, sections, exam dates, and targets",
    group: "system",
  },
  {
    name: "Security",
    href: "/security",
    icon: "shield-check",
    description: "Host alerts, heartbeat status, and quarantine",
    group: "system",
  },
] as const;

export const NAV_GROUPS: readonly { key: NavGroup; label: string }[] = [
  { key: "study", label: "Study" },
  { key: "domains", label: "Domains" },
  { key: "system", label: "System" },
] as const;
