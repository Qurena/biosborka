const paths = {
  more: "M5 12h.01 M12 12h.01 M19 12h.01",
  document: "M6 3h8l4 4v14H6z M14 3v5h5 M9 12h6 M9 16h6",
  home: "M3 11l9-8 9 8 M5 10v11h14V10 M9 21v-7h6v7",
  bookmark: "M6 3h12v18l-6-4-6 4z",
  bookmarkFilled: "M6 3h12v18l-6-4-6 4z M9 9l2 2 4-4",
  bell: "M5 17h14l-2-3V9a5 5 0 0 0-10 0v5z M10 21h4 M12 2v2",
  thumbUp: "M8 21H3V10h5 M8 19l4 2h6l3-10-1-2h-7l1-5-2-2-4 8z",
  thumbDown: "M8 3H3v11h5 M8 5l4-2h6l3 10-1 2h-7l1 5-2 2-4-8z",
  eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  eyeOff:
    "M3 3l18 18 M10.6 5.1A12 12 0 0 1 12 5c6.5 0 10 7 10 7a18 18 0 0 1-3.2 4.2 M6.2 6.2A19 19 0 0 0 2 12s3.5 7 10 7a13 13 0 0 0 5.8-1.7 M10 10a2.8 2.8 0 0 0 4 4",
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
