/** Ícones desenhados para esta interface: traço de 1,6 px, cantos redondos, 20×20. */

const PATHS = {
  envelope: "M3 5.5h14v9H3z M3.5 6l6.5 5 6.5-5",
  satellite:
    "M8.2 8.2l3.6 3.6 M10 10l2.4-2.4 M7.6 12.4L10 10 M12.4 7.6l2.2-2.2 2.2 2.2-2.2 2.2z M3.2 12.8l2.2-2.2 2.2 2.2-2.2 2.2z M5.5 17.5a3.5 3.5 0 0 0-3-3",
  earth:
    "M10 2.8a7.2 7.2 0 1 0 0 14.4 7.2 7.2 0 0 0 0-14.4z M4 7.5c2 .3 3 1.6 2.6 3.2-.3 1.2.8 2 1.9 2.3 M13.5 4.2c-1 1.4-.6 2.8.9 3.3 1.2.4 1.6 1.6 1 3",
  moon: "M15.8 12.6A7 7 0 0 1 7.4 4.2a7 7 0 1 0 8.4 8.4z",
  resend: "M15.5 8.5A6 6 0 1 0 16 12 M16 4v4.5h-4.5",
  plus: "M10 4v12 M4 10h12",
  download: "M10 3.5v9 M6.5 9l3.5 3.5L13.5 9 M4 16.5h12",
  check: "M4.5 10.5l3.5 3.5 7.5-8",
  clock: "M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14z M10 6.5V10l2.5 1.5",
  link: "M8.5 11.5l3-3 M7 9.5L5.5 11a2.5 2.5 0 0 0 3.5 3.5l1.5-1.5 M13 10.5l1.5-1.5a2.5 2.5 0 0 0-3.5-3.5L9.5 7",
  unlink: "M7 9.5L5.5 11a2.5 2.5 0 0 0 3.5 3.5l1.5-1.5 M13 10.5l1.5-1.5a2.5 2.5 0 0 0-3.5-3.5L9.5 7 M4 4l12 12",
  alert: "M10 3.5l7 12.5H3z M10 8.5v3.5 M10 14.2v.1",
  arrow: "M3.5 10h12 M11.5 6l4 4-4 4",
} as const;

export type IconName = keyof typeof PATHS;

interface IconProps {
  name: IconName;
  size?: number;
  className?: string;
  title?: string;
}

const DEFAULT_SIZE = 18;

export function Icon({ name, size = DEFAULT_SIZE, className, title }: IconProps) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
