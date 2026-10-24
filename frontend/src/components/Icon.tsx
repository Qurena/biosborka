const paths = {
  news: "M4 4h16v16H4z M8 8h8 M8 12h8 M8 16h5",
  chat: "M4 4h16v12H9l-5 4z M8 8h8 M8 12h5",
  history: "M4 5h16v15H4z M8 2v6 M16 2v6 M4 10h16",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  back: "M19 12H5 M11 6l-6 6 6 6",
  external: "M14 4h6v6 M20 4l-9 9 M10 4H4v16h16v-6",
  pin: "M9 3h6l-1 6 4 4H6l4-4z M12 13v8",
  hide: "M3 3l18 18 M9 5a9 9 0 0 1 12 7 13 13 0 0 1-4 5 M6 6a13 13 0 0 0-3 6s3 7 9 7a9 9 0 0 0 3-1 M10 10a3 3 0 0 0 4 4",
  feedback: "M4 4h16v13H9l-5 4z M8 9h8 M8 13h5",
  logout: "M10 3H4v18h6 M10 12h11 M16 7l5 5-5 5",
  lock: "M6 10h12v11H6z M8 10V7a4 4 0 0 1 8 0v3",
  info: "M12 8v.1 M12 11v6 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0",
  check: "M4 12l5 5L20 6",
  send: "M12 20V4 M5 11l7-7 7 7",
  close: "M5 5l14 14 M5 19L19 5",
  spark: "M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z",
};
export function Icon({
  name,
  size = 20,
}: {
  name: keyof typeof paths;
  size?: number;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
